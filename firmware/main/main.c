/**
 * main.c — Point d'entrée du firmware ESP32-PMSM-FOC
 *
 * Ce fichier est volontairement minimal. Il se contente de :
 *   1. Initialiser la pile réseau (Ethernet OpenEth pour QEMU)
 *   2. Initialiser le HAL (Hardware Abstraction Layer)
 *   3. Initialiser le contrôleur FOC
 *   4. Créer les tâches FreeRTOS (superviseur + boucle FOC)
 *
 * Toute la logique métier est déléguée à des modules dédiés :
 *   - foc_controller.c : boucle de contrôle vectoriel
 *   - motor_hal.c      : abstraction matérielle (UDP ou hardware réel)
 *   - foc_libs/        : mathématiques partagées (Clarke/Park, PI)
 *
 * La configuration (gains PI, paramètres moteur, ports réseau) provient
 * de config/default.yaml via le header généré config_generated.h.
 */

#include <stdio.h>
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

// -----------------------------------------------------------------------------
// Configuration générée depuis config/default.yaml
// -----------------------------------------------------------------------------
// Ce header est généré automatiquement par :
//   python3 simulator/core/config_loader.py
// Il contient des #define pour tous les paramètres de configuration.
// -----------------------------------------------------------------------------
#include "config_generated.h"

// -----------------------------------------------------------------------------
// Logs
// -----------------------------------------------------------------------------
static const char *TAG = "main";

// -----------------------------------------------------------------------------
// État global du contrôleur FOC
// -----------------------------------------------------------------------------
// Alloué statiquement pour éviter les allocations dynamiques sur ESP32.
// -----------------------------------------------------------------------------
static foc_state_t s_foc_state;
static foc_config_t s_foc_config;

// =============================================================================
// Tâche superviseur système
// =============================================================================
// Tâche de fond peu prioritaire qui surveille l'état général du système.
// Elle s'exécute périodiquement (1 Hz par défaut) et pourrait être étendue
// pour surveiller : température, consommation mémoire, état réseau, etc.
// =============================================================================

/**
 * @brief Tâche FreeRTOS de supervision système
 *
 * S'exécute périodiquement pour afficher l'uptime et l'état du système.
 * Dans une version future, cette tâche pourrait :
 *   - Surveiller la température du microcontrôleur
 *   - Détecter les watchdog et redémarrer si nécessaire
 *   - Exposer des statistiques via une interface de monitoring
 *
 * @param pvParameters  Non utilisé (passé par FreeRTOS)
 */
void system_supervisor_task(void *pvParameters)
{
    TickType_t last_wake_time = xTaskGetTickCount();
    const TickType_t period = pdMS_TO_TICKS(CONFIG_SUPERVISOR_PERIOD_MS);

    while (1) {
        vTaskDelayUntil(&last_wake_time, period);

        int64_t uptime_us = esp_timer_get_time();
        ESP_LOGI("supervisor", "Uptime: %lld ms | Backend: %s | Erreurs lecture: %lu",
                 uptime_us / 1000,
                 motor_hal_backend_name(),
                 (unsigned long)s_foc_state.read_error_count);
    }
}

// =============================================================================
// Tâche boucle FOC
// =============================================================================
// Tâche temps réel haute priorité qui exécute la boucle de contrôle
// vectoriel à fréquence fixe (100 Hz = 10 ms par défaut).
//
// Cette tâche est épinglée sur le core 1 pour garantir des temps
// d'exécution déterministes, indépendants des autres tâches système.
// =============================================================================

/**
 * @brief Tâche FreeRTOS exécutant la boucle FOC
 *
 * Cette tâche appelle foc_controller_step() à chaque période.
 * Le contrôleur gère lui-même :
 *   - La lecture des capteurs
 *   - Les transformées mathématiques
 *   - La régulation PI
 *   - L'écriture des tensions
 *
 * En cas d'erreur de lecture capteurs, le contrôleur coupe automatiquement
 * les tensions (comportement fail-safe).
 *
 * @param pvParameters  Non utilisé (passé par FreeRTOS)
 */
void foc_loop_task(void *pvParameters)
{
    TickType_t last_wake_time = xTaskGetTickCount();
    const TickType_t period = pdMS_TO_TICKS(CONFIG_FOC_PERIOD_MS);

    ESP_LOGI(TAG, "Boucle FOC démarrée: période=%d ms, priorité=20, core=1",
             CONFIG_FOC_PERIOD_MS);

    while (1) {
        vTaskDelayUntil(&last_wake_time, period);

        // Exécuter une itération de contrôle
        // La configuration est relue à chaque itération pour permettre
        // les modifications à chaud (via NVS ou interface de configuration)
        foc_controller_step(&s_foc_state, &s_foc_config);
    }
}

// =============================================================================
// Initialisation réseau Ethernet (OpenEth pour QEMU)
// =============================================================================
// QEMU émule un contrôleur Ethernet OpenCores (OpenEth) que l'ESP32
// peut piloter via son driver dedicated. Cette section configure :
//   1. La pile TCP/IP (esp_netif)
//   2. La boucle d'événements système
//   3. Le driver Ethernet avec MAC OpenEth et PHY virtuel
//   4. L'attente de l'obtention d'une adresse IP (DHCP simulé par QEMU)
// =============================================================================

/**
 * @brief Initialise la connectivité Ethernet pour QEMU
 *
 * @return ESP_OK si l'initialisation réussit et une IP est obtenue,
 *         code d'erreur sinon
 *
 * @note Cette fonction bloque jusqu'à l'obtention d'une adresse IP.
 *       Sous QEMU, le DHCP est simulé et l'IP est typiquement 10.0.2.15.
 */
static esp_err_t init_ethernet(void)
{
    // 1. Initialisation de la pile réseau et de la boucle d'événements
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());

    // 2. Création de l'interface réseau par défaut pour Ethernet
    esp_netif_config_t cfg = ESP_NETIF_DEFAULT_ETH();
    esp_netif_t *eth_netif = esp_netif_new(&cfg);

    // 3. Configuration du MAC OpenEth (spécifique à QEMU) et d'un PHY virtuel
    eth_mac_config_t mac_config = ETH_MAC_DEFAULT_CONFIG();
    eth_phy_config_t phy_config = ETH_PHY_DEFAULT_CONFIG();
    phy_config.phy_addr = -1;  // Pas de PHY physique sous QEMU

    esp_eth_mac_t *mac = esp_eth_mac_new_openeth(&mac_config);
    esp_eth_phy_t *phy = esp_eth_phy_new_generic(&phy_config);

    // 4. Installation du driver Ethernet
    esp_eth_config_t config = ETH_DEFAULT_CONFIG(mac, phy);
    esp_eth_handle_t eth_handle = NULL;
    ESP_ERROR_CHECK(esp_eth_driver_install(&config, &eth_handle));

    // 5. Attachement du driver à esp_netif et démarrage
    ESP_ERROR_CHECK(esp_netif_attach(eth_netif, esp_eth_new_netif_glue(eth_handle)));
    ESP_ERROR_CHECK(esp_eth_start(eth_handle));

    // 6. Attente de l'obtention d'une adresse IP
    //    Sous QEMU, le serveur DHCP intégré attribue typiquement 10.0.2.15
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
// Chargement de la configuration
// =============================================================================
// La configuration provient de config/default.yaml via les #define
// générés dans config_generated.h. Cette fonction construit les
// structures C à partir de ces constantes.
// =============================================================================

/**
 * @brief Charge la configuration du contrôleur FOC depuis les #define
 *
 * Remplit la structure s_foc_config avec les valeurs issues de
 * config/default.yaml (via config_generated.h).
 */
static void load_configuration(void)
{
    // Paramètres moteur
    s_foc_config.pole_pairs = CONFIG_MOTOR_POLE_PAIRS;

    // Régulateur PI axe D
    s_foc_config.pi_d.Kp = CONFIG_PI_D_KP;
    s_foc_config.pi_d.Ki = CONFIG_PI_D_KI;
    s_foc_config.pi_d.Vmax = CONFIG_PI_D_VMAX;
    s_foc_config.pi_d.Ts = CONFIG_FOC_PERIOD_MS / 1000.0f;  // Conversion ms -> s

    // Régulateur PI axe Q
    s_foc_config.pi_q.Kp = CONFIG_PI_Q_KP;
    s_foc_config.pi_q.Ki = CONFIG_PI_Q_KI;
    s_foc_config.pi_q.Vmax = CONFIG_PI_Q_VMAX;
    s_foc_config.pi_q.Ts = CONFIG_FOC_PERIOD_MS / 1000.0f;

    // Consignes de courant
    s_foc_config.id_reference = CONFIG_ID_REFERENCE;
    s_foc_config.iq_reference = CONFIG_IQ_REFERENCE;

    ESP_LOGI(TAG, "Configuration chargée:");
    ESP_LOGI(TAG, "  Moteur: %d paires de pôles", s_foc_config.pole_pairs);
    ESP_LOGI(TAG, "  PI-D: Kp=%.1f, Ki=%.1f, Vmax=%.1f",
             s_foc_config.pi_d.Kp, s_foc_config.pi_d.Ki, s_foc_config.pi_d.Vmax);
    ESP_LOGI(TAG, "  PI-Q: Kp=%.1f, Ki=%.1f, Vmax=%.1f",
             s_foc_config.pi_q.Kp, s_foc_config.pi_q.Ki, s_foc_config.pi_q.Vmax);
    ESP_LOGI(TAG, "  Consignes: Id=%.2f A, Iq=%.2f A",
             s_foc_config.id_reference, s_foc_config.iq_reference);
}

// =============================================================================
// Point d'entrée principal
// =============================================================================

/**
 * @brief Point d'entrée du firmware (appelé par le bootloader ESP-IDF)
 *
 * Séquence de démarrage :
 *   1. Affichage d'un message de bienvenue
 *   2. Chargement de la configuration
 *   3. Initialisation réseau Ethernet (bloquant jusqu'à obtention IP)
 *   4. Initialisation du HAL (backend UDP par défaut)
 *   5. Initialisation du contrôleur FOC
 *   6. Création des tâches FreeRTOS
 */
void app_main(void)
{
    ESP_LOGI(TAG, "========================================");
    ESP_LOGI(TAG, "  ESP32-PMSM-FOC v2.0");
    ESP_LOGI(TAG, "  Contrôle vectoriel pour moteur PMSM");
    ESP_LOGI(TAG, "========================================");

    // 1. Charger la configuration depuis config/default.yaml
    load_configuration();

    // 2. Initialiser la connectivité réseau (bloquant)
    //    Nécessaire pour le backend UDP
    if (init_ethernet() != ESP_OK) {
        ESP_LOGE(TAG, "Échec de l'initialisation Ethernet");
        return;
    }

    // 3. Initialiser le HAL avec le backend configuré
    //    HAL_BACKEND_UDP  : communication avec le simulateur Python
    //    HAL_BACKEND_REAL : hardware réel (non implémenté)
    hal_backend_t backend = HAL_BACKEND_UDP;  // TODO: lire depuis config
    if (motor_hal_init(backend) != ESP_OK) {
        ESP_LOGE(TAG, "Échec de l'initialisation du HAL (backend: %s)",
                 motor_hal_backend_name());
        return;
    }
    ESP_LOGI(TAG, "HAL initialisé: %s", motor_hal_backend_name());

    // 4. Initialiser le contrôleur FOC
    foc_controller_init(&s_foc_state, &s_foc_config);

    // 5. Créer la tâche superviseur (basse priorité, core 0)
    //    Surveille l'état général du système
    xTaskCreatePinnedToCore(
        system_supervisor_task,   // Fonction de la tâche
        "system_supervisor",      // Nom (pour le débogage)
        2048,                     // Taille de stack en octets
        NULL,                     // Paramètres
        5,                        // Priorité (basse)
        NULL,                     // Handle (non utilisé)
        0                         // Core 0
    );

    // 6. Créer la tâche boucle FOC (haute priorité, core 1)
    //    C'est le cœur temps réel du système
    xTaskCreatePinnedToCore(
        foc_loop_task,            // Fonction de la tâche
        "foc_loop",               // Nom
        4096,                     // Stack plus grande (appels mathématiques)
        NULL,                     // Paramètres
        20,                       // Priorité haute (temps réel)
        NULL,                     // Handle
        1                         // Core 1 (dédié au temps réel)
    );

    ESP_LOGI(TAG, "Système démarré. Boucle FOC active.");
}
