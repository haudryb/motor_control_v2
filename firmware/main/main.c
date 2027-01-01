/**
 * main.c — Point d'entrée du firmware ESP32-PMSM-FOC (v0.1, spec v3)
 *
 * Séquence de démarrage STRICTE (REQ-SAFE-010) :
 *   1. Chargement de la configuration (config_generated.h, validée REQ-SAFE-005)
 *   2. Init réseau Ethernet (OpenEth pour QEMU)
 *   3. Sélection du backend HAL depuis hal.backend du YAML (REQ-FONC-002 :
 *      backend inconnu → échec propre avec message explicite)
 *   4. Init du HAL
 *   5. Auto-test (Clarke/Park connus, PI bornés) : succès → IDLE,
 *      échec → FAULT verrouillé (REQ-SAFE-010)
 *   6. Création des tâches FreeRTOS
 *
 * Tâches (placement temps réel, spec §3.2 — décision documentée) :
 *   - foc_loop_task       : core 1, priorité 20, période foc_period_ms.
 *                           Exécute foc_controller_step() qui appelle
 *                           SÉQUENTIELLEMENT le safety manager (pas de
 *                           concurrence sur la machine à états).
 *   - watchdog_monitor_task : core 0, priorité 5, période foc_period_ms.
 *                           Surveillance du gel de la boucle FOC
 *                           (REQ-SAFE-009) : détecte 2 périodes consécutives
 *                           sans itération, coupe les tensions et verrouille
 *                           le FAULT. Tâche dédiée car un watchdog dans la
 *                           tâche FOC ne peut pas détectérer son propre gel.
 *   - system_supervisor_task : core 0, priorité 5, 1 Hz. Logs de diagnostic.
 *
 * États partagés inter-cœurs (spec §3.2) : le compteur d'itérations et les
 * compteurs du watchdog sont volatile ; en cas de gel avéré, la tâche FOC
 * étant bloquée, il n'y a pas d'écrivain concurrent sur la machine à états.
 * Limite v0.1 documentée : pas de mutex inter-cœurs (revue pour la cible
 * réelle, évolution §6).
 */

#include <stdio.h>
#include <string.h>
#include "sdkconfig.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_event.h"
#include "esp_eth.h"
#include "esp_eth_mac_openeth.h"

#include "motor_hal.h"
#include "foc_controller.h"
#include "foc_pi.h"
#include "app_config.h"
#include "safety_manager.h"
#include "command_link.h"
#include "config_validate.h"

// Configuration générée depuis config/default.yaml (validée REQ-SAFE-005)
#include "config_generated.h"

static const char *TAG = "main";

// -----------------------------------------------------------------------------
// États globaux (alloués statiquement — pas d'allocation dynamique)
// -----------------------------------------------------------------------------
static foc_state_t s_foc_state;
static app_config_t s_config;
static mc_sm_t s_sm;
static mc_cmd_queue_t s_cmd_queue;

// =============================================================================
// Chargement de la configuration
// =============================================================================

static void load_configuration(void)
{
    memset(&s_config, 0, sizeof(s_config));

    /* Network (froid) */
    s_config.esp_port = CONFIG_ESP_PORT;
    s_config.sim_port = CONFIG_SIM_PORT;
    s_config.esp_cmd_port = CONFIG_ESP_CMD_PORT;
    s_config.recv_timeout_ms = CONFIG_RECV_TIMEOUT_MS;

    /* Motor */
    s_config.pole_pairs = CONFIG_MOTOR_POLE_PAIRS;
    s_config.motor_r = CONFIG_MOTOR_R;
    s_config.motor_l = CONFIG_MOTOR_L;
    s_config.motor_phi_m = CONFIG_MOTOR_PHI_M;
    s_config.motor_j = CONFIG_MOTOR_J;
    s_config.motor_b = CONFIG_MOTOR_B;
    s_config.sensor_offset_elec = CONFIG_SENSOR_OFFSET_ELEC;  /* chaud */

    /* Control */
    s_config.foc_period_ms = CONFIG_FOC_PERIOD_MS;
    s_config.supervisor_period_ms = CONFIG_SUPERVISOR_PERIOD_MS;

    s_config.pi_d.Kp = CONFIG_PI_D_KP;
    s_config.pi_d.Ki = CONFIG_PI_D_KI;
    s_config.pi_d.Vmax = CONFIG_PI_D_VMAX;
    s_config.pi_d.Ts = CONFIG_FOC_PERIOD_MS / 1000.0f;

    s_config.pi_q.Kp = CONFIG_PI_Q_KP;
    s_config.pi_q.Ki = CONFIG_PI_Q_KI;
    s_config.pi_q.Vmax = CONFIG_PI_Q_VMAX;
    s_config.pi_q.Ts = CONFIG_FOC_PERIOD_MS / 1000.0f;

    s_config.id_reference = CONFIG_ID_REFERENCE;   /* chaud */
    s_config.iq_reference = CONFIG_IQ_REFERENCE;    /* chaud */
    s_config.stop_ramp_ms = CONFIG_STOP_RAMP_MS;   /* chaud */

    s_config.deadman_timeout_ms = CONFIG_DEADMAN_TIMEOUT_MS;
    s_config.sensor_loss_fault_ms = CONFIG_SENSOR_LOSS_FAULT_MS;
    s_config.arm_max_omega = CONFIG_ARM_MAX_OMEGA;
    s_config.overcurrent_a = CONFIG_OVERCURRENT_A;
    s_config.angle_drift_warn_rad = CONFIG_ANGLE_DRIFT_WARN_RAD;

    /* Cohérence firmware (REQ-SAFE-005) — le chargement Python a déjà
     * validé l'ensemble ; ce contrôle défensif vérifie le sous-ensemble C. */
    char err_buf[128];
    if (config_validate_coherence(&s_config, err_buf, sizeof(err_buf)) !=
        CONFIG_REASON_NONE) {
        ESP_LOGE(TAG, "Configuration incohérente: %s", err_buf);
    }

    ESP_LOGI(TAG, "Configuration chargée:");
    ESP_LOGI(TAG, "  Moteur: %d paires de pôles, offset capteur=%.3f rad",
             s_config.pole_pairs, (double)s_config.sensor_offset_elec);
    ESP_LOGI(TAG, "  PI-D: Kp=%.2f Ki=%.1f Vmax=%.1f | PI-Q: Kp=%.2f Ki=%.1f Vmax=%.1f",
             (double)s_config.pi_d.Kp, (double)s_config.pi_d.Ki, (double)s_config.pi_d.Vmax,
             (double)s_config.pi_q.Kp, (double)s_config.pi_q.Ki, (double)s_config.pi_q.Vmax);
    ESP_LOGI(TAG, "  Consignes: Id=%.2f A, Iq=%.2f A | stop_ramp=%d ms",
             (double)s_config.id_reference, (double)s_config.iq_reference,
             s_config.stop_ramp_ms);
    ESP_LOGI(TAG, "  Sécurité: deadman=%d ms, sensor_loss=%d ms, arm_max_omega=%.1f rad/s, "
             "overcurrent=%.1f A",
             s_config.deadman_timeout_ms, s_config.sensor_loss_fault_ms,
             (double)s_config.arm_max_omega, (double)s_config.overcurrent_a);
}

// =============================================================================
// Tâche boucle FOC (core 1, priorité 20)
// =============================================================================

void foc_loop_task(void *pvParameters)
{
    TickType_t last_wake_time = xTaskGetTickCount();
    const TickType_t period = pdMS_TO_TICKS(s_config.foc_period_ms);

    ESP_LOGI(TAG, "Boucle FOC démarrée: période=%d ms, priorité=20, core=1",
             s_config.foc_period_ms);

    while (1) {
        vTaskDelayUntil(&last_wake_time, period);

#ifdef CONFIG_MC_TEST_HOOKS
        /* Hook de test UNIQUEMENT (TEST-S-111) : simule un gel de la boucle.
         * Compilé seulement si CONFIG_MC_TEST_HOOKS (Kconfig). */
        if (s_sm.test_hang_requested) {
            ESP_LOGE(TAG, "TEST HOOK: gel simulé de la boucle FOC (TEST-S-111)");
            while (1) {
                vTaskDelay(pdMS_TO_TICKS(1000));
            }
        }
#endif

        foc_controller_step(&s_foc_state, &s_config, &s_sm, &s_cmd_queue);
    }
}

// =============================================================================
// Tâche moniteur watchdog (core 0) — REQ-SAFE-009
// =============================================================================
// Surveille le compteur d'itérations de la boucle FOC. Si la boucle ne
// s'exécute pas pendant 2 périodes consécutives : coupure des tensions et
// FAULT verrouillé. Tâche dédiée core 0 : un watchdog dans la tâche FOC ne
// pourrait pas détecter son propre gel (décision documentée, spec §3.2).

void watchdog_monitor_task(void *pvParameters)
{
    TickType_t last_wake_time = xTaskGetTickCount();
    const TickType_t period = pdMS_TO_TICKS(s_config.foc_period_ms);

    ESP_LOGI(TAG, "Moniteur watchdog démarré: période=%d ms, core=0",
             s_config.foc_period_ms);

    while (1) {
        vTaskDelayUntil(&last_wake_time, period);

        uint32_t now_ms = (uint32_t)(esp_timer_get_time() / 1000);
        if (mc_sm_watchdog_check(&s_sm, now_ms, (uint32_t)s_config.foc_period_ms)) {
            /* Gel détecté : coupure IMMÉDIATE des tensions puis FAULT
             * verrouillé (REQ-SAFE-009). La boucle FOC étant gelée, il n'y
             * a pas d'écrivain concurrent sur la machine à états. */
            voltage_t zero = {0.0f, 0.0f, 0.0f};
            motor_hal_write_voltage(zero);
            mc_sm_latch_fault(&s_sm, MC_FAULT_WATCHDOG);
            ESP_LOGE(TAG, "WATCHDOG: gel de la boucle FOC détecté — "
                     "tensions coupées, FAULT verrouillé (REQ-SAFE-009)");
        }
    }
}

// =============================================================================
// Tâche superviseur système (core 0, 1 Hz)
// =============================================================================

void system_supervisor_task(void *pvParameters)
{
    TickType_t last_wake_time = xTaskGetTickCount();
    const TickType_t period = pdMS_TO_TICKS(s_config.supervisor_period_ms);

    while (1) {
        vTaskDelayUntil(&last_wake_time, period);

        int64_t uptime_us = esp_timer_get_time();
        ESP_LOGI("supervisor",
                 "Uptime: %lld ms | État: %s | FAULT: %s | Backend: %s | "
                 "Erreurs lecture: %lu | Itérations FOC: %lu | config_rev: %u",
                 uptime_us / 1000,
                 mc_state_name(s_sm.state),
                 mc_fault_name(s_sm.last_fault),
                 motor_hal_backend_name(),
                 (unsigned long)s_sm.total_read_errors,
                 (unsigned long)s_sm.iteration,
                 (unsigned)s_sm.config_rev);
    }
}

// =============================================================================
// Initialisation réseau Ethernet (OpenEth pour QEMU)
// =============================================================================

static esp_err_t init_ethernet(void)
{
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());

    esp_netif_config_t cfg = ESP_NETIF_DEFAULT_ETH();
    esp_netif_t *eth_netif = esp_netif_new(&cfg);

    eth_mac_config_t mac_config = ETH_MAC_DEFAULT_CONFIG();
    eth_phy_config_t phy_config = ETH_PHY_DEFAULT_CONFIG();
    phy_config.phy_addr = -1;  // Pas de PHY physique sous QEMU

    esp_eth_mac_t *mac = esp_eth_mac_new_openeth(&mac_config);
    esp_eth_phy_t *phy = esp_eth_phy_new_generic(&phy_config);

    esp_eth_config_t config = ETH_DEFAULT_CONFIG(mac, phy);
    esp_eth_handle_t eth_handle = NULL;
    ESP_ERROR_CHECK(esp_eth_driver_install(&config, &eth_handle));

    ESP_ERROR_CHECK(esp_netif_attach(eth_netif, esp_eth_new_netif_glue(eth_handle)));
    ESP_ERROR_CHECK(esp_eth_start(eth_handle));

    ESP_LOGI(TAG, "Attente d'une adresse IP...");
    esp_netif_ip_info_t ip_info;
    while (1) {
        esp_netif_get_ip_info(eth_netif, &ip_info);
        if (ip_info.ip.addr != 0) {
            ESP_LOGI(TAG, "IP obtenue: " IPSTR, IP2STR(&ip_info.ip));
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(500));
    }
    return ESP_OK;
}

// =============================================================================
// Point d'entrée principal
// =============================================================================

void app_main(void)
{
    ESP_LOGI(TAG, "========================================");
    ESP_LOGI(TAG, "  ESP32-PMSM-FOC v0.1 (spec v3)");
    ESP_LOGI(TAG, "  Contrôle vectoriel PMSM + sécurité");
    ESP_LOGI(TAG, "========================================");

    /* 1. Configuration (validée REQ-SAFE-005 au chargement Python) */
    load_configuration();

    /* 2. Réseau Ethernet (bloquant jusqu'à obtention IP) */
    if (init_ethernet() != ESP_OK) {
        ESP_LOGE(TAG, "Échec de l'initialisation Ethernet");
        return;
    }

    /* 3. Sélection du backend HAL depuis le YAML (REQ-FONC-002) */
    app_backend_t app_backend = app_backend_from_string(CONFIG_HAL_BACKEND);
    if (app_backend == APP_BACKEND_UNKNOWN) {
        /* Échec PROPRE au démarrage avec message EXPLICITE (REQ-FONC-002,
         * TEST-S-121) : aucun fallback silencieux. */
        ESP_LOGE(TAG, " Backend inconnu: \"%s\"", CONFIG_HAL_BACKEND);
        ESP_LOGE(TAG, "  Valeurs acceptées dans config/default.yaml (hal.backend): udp, real");
        ESP_LOGE(TAG, "  Démarrage avorté — corrigez la configuration et recompilez.");
        return;
    }
    hal_backend_t backend = (app_backend == APP_BACKEND_UDP)
                                ? HAL_BACKEND_UDP
                                : HAL_BACKEND_REAL;

    /* 4. Init du HAL */
    if (motor_hal_init(backend) != ESP_OK) {
        ESP_LOGE(TAG, "Échec de l'initialisation du HAL (backend: %s)",
                 motor_hal_backend_name());
        return;
    }
    ESP_LOGI(TAG, "HAL initialisé: %s", motor_hal_backend_name());

    /* 5. Machine à états + auto-test (REQ-SAFE-010) */
    mc_sm_init(&s_sm);
    mc_cmd_queue_init(&s_cmd_queue);

    char err_buf[128];
    bool self_test_ok = mc_sm_self_test(err_buf, sizeof(err_buf));
    if (!self_test_ok) {
        ESP_LOGE(TAG, "AUTO-TEST ÉCHOUÉ: %s", err_buf);
    } else {
        ESP_LOGI(TAG, "Auto-test OK (Clarke/Park connus, PI borné)");
    }
    mc_sm_self_test_done(&s_sm, self_test_ok);
    ESP_LOGI(TAG, "État initial: %s", mc_state_name(s_sm.state));

    /* 6. Contrôleur FOC */
    foc_controller_init(&s_foc_state);

    /* 7. Tâches FreeRTOS */
    xTaskCreatePinnedToCore(
        system_supervisor_task, "system_supervisor", 2048, NULL, 5, NULL, 0);

    xTaskCreatePinnedToCore(
        watchdog_monitor_task, "watchdog_monitor", 2048, NULL, 5, NULL, 0);

    xTaskCreatePinnedToCore(
        foc_loop_task, "foc_loop", 4096, NULL, 20, NULL, 1);

    /* Message de readiness conservé pour start.sh (compatibilité v2) */
    ESP_LOGI(TAG, "Système démarré. Boucle FOC active. État: %s",
             mc_state_name(s_sm.state));
}
