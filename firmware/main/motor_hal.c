/**
 * motor_hal.c — Implémentation du HAL avec dispatch vers les backends
 *
 * Ce fichier contient :
 *   1. Le dispatcher motor_hal_init() qui aiguille vers le bon backend
 *      (REQ-FONC-002 : backend sélectionné par hal.backend dans le YAML,
 *      mappé dans main.c via app_backend_from_string)
 *   2. Les wrappers motor_hal_read_sensors() / motor_hal_write_voltage()
 *   3. La réception NON bloquante des commandes (motor_hal_poll_commands,
 *      spec §3.2) et l'émission de télémétrie (StatusFrame /
 *      ConfigApplyResult, spec §2.5)
 *   4. L'implémentation du backend UDP (sockets lwIP)
 *
 * Pour ajouter un backend REAL (évolution §6) :
 *   - Créer motor_hal_real.c avec les fonctions statiques correspondantes
 *   - Décommenter la section REAL dans le dispatcher ci-dessous
 */

#include "motor_hal.h"
#include "esp_log.h"
#include "esp_timer.h"
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <sys/time.h>
#include "lwip/sockets.h"
#include "lwip/inet.h"

// -----------------------------------------------------------------------------
// Protocole partagé (généré depuis shared/protocol.py)
// -----------------------------------------------------------------------------
#include "protocol.h"

// -----------------------------------------------------------------------------
// Configuration générée depuis config/default.yaml (validée REQ-SAFE-005)
// -----------------------------------------------------------------------------
#include "config_generated.h"

static const char *TAG = "motor_hal";

// -----------------------------------------------------------------------------
// État interne du HAL
// -----------------------------------------------------------------------------

/** Backend actuellement actif */
static hal_backend_t s_active_backend = HAL_BACKEND_COUNT;

/** Socket UDP capteurs (réception SensorFrame, NON bloquant : drain à
 * chaque itération FOC, cf. udp_backend_read_sensors) */
static int s_udp_sock = -1;

/** Dernière trame capteurs valide reçue (maintenue pendant un silence
 * plus court que recv_timeout_ms — ZOH sans bloquer la boucle FOC) */
static sensor_frame_t s_last_frame;
static bool s_has_last_frame = false;
static int64_t s_last_frame_us = 0;

/** Socket UDP commandes (réception CommandFrame, NON bloquant) */
static int s_cmd_sock = -1;

/** Adresse cible pour l'émission UDP (simulateur Python) */
static struct sockaddr_in s_udp_target_addr;

// -----------------------------------------------------------------------------
// Configuration UDP (issue de config/default.yaml via config_generated.h)
// -----------------------------------------------------------------------------

#ifndef CONFIG_ESP_PORT
#define CONFIG_ESP_PORT 5000
#endif
#ifndef CONFIG_SIM_PORT
#define CONFIG_SIM_PORT 5001
#endif
#ifndef CONFIG_ESP_CMD_PORT
#define CONFIG_ESP_CMD_PORT 5002
#endif
#ifndef CONFIG_RECV_TIMEOUT_MS
#define CONFIG_RECV_TIMEOUT_MS 8
#endif
#ifndef CONFIG_QEMU_HOST_IP
#define CONFIG_QEMU_HOST_IP "10.0.2.2"
#endif

#define UDP_LOCAL_PORT     CONFIG_ESP_PORT
#define UDP_CMD_PORT       CONFIG_ESP_CMD_PORT
#define UDP_TARGET_PORT    CONFIG_SIM_PORT
#define UDP_TARGET_IP      CONFIG_QEMU_HOST_IP  // Passerelle hôte sous QEMU

// =============================================================================
// BACKEND UDP — Implémentation
// =============================================================================

static esp_err_t udp_backend_init(void)
{
    // 1. Socket capteurs : réception bloquante avec timeout (fail-safe
    //    REQ-SAFE-002 géré par le safety manager)
    s_udp_sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_IP);
    if (s_udp_sock < 0) {
        ESP_LOGE(TAG, "[UDP] Impossible de créer le socket capteurs: errno %d", errno);
        return ESP_FAIL;
    }
    int opt = 1;
    setsockopt(s_udp_sock, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    /* Socket capteurs NON bloquant : la boucle FOC drène la file à chaque
     * itération et garde la trame la plus récente (jamais d'attente
     * bloquante dans la boucle temps réel, spec §3.2). La détection de
     * perte capteurs repose sur le délai depuis la dernière trame valide
     * (recv_timeout_ms, REQ-SAFE-002), pas sur un timeout de recvfrom. */
    int flags = fcntl(s_udp_sock, F_GETFL, 0);
    fcntl(s_udp_sock, F_SETFL, flags | O_NONBLOCK);

    struct sockaddr_in local_addr = {
        .sin_family = AF_INET,
        .sin_port = htons(UDP_LOCAL_PORT),
        .sin_addr.s_addr = htonl(INADDR_ANY)
    };
    if (bind(s_udp_sock, (struct sockaddr *)&local_addr, sizeof(local_addr)) < 0) {
        ESP_LOGE(TAG, "[UDP] Échec du bind capteurs sur le port %d: errno %d",
                 UDP_LOCAL_PORT, errno);
        close(s_udp_sock);
        s_udp_sock = -1;
        return ESP_FAIL;
    }

    // 2. Socket commandes : NON bloquant (spec §3.2 — jamais bloquant dans
    //    la boucle temps réel ; pollé à chaque itération FOC)
    s_cmd_sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_IP);
    if (s_cmd_sock < 0) {
        ESP_LOGE(TAG, "[UDP] Impossible de créer le socket commandes: errno %d", errno);
        close(s_udp_sock);
        s_udp_sock = -1;
        return ESP_FAIL;
    }
    setsockopt(s_cmd_sock, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    struct sockaddr_in cmd_addr = {
        .sin_family = AF_INET,
        .sin_port = htons(UDP_CMD_PORT),
        .sin_addr.s_addr = htonl(INADDR_ANY)
    };
    if (bind(s_cmd_sock, (struct sockaddr *)&cmd_addr, sizeof(cmd_addr)) < 0) {
        ESP_LOGE(TAG, "[UDP] Échec du bind commandes sur le port %d: errno %d",
                 UDP_CMD_PORT, errno);
        close(s_cmd_sock);
        close(s_udp_sock);
        s_cmd_sock = -1;
        s_udp_sock = -1;
        return ESP_FAIL;
    }
    // Passage en non bloquant
    flags = fcntl(s_cmd_sock, F_GETFL, 0);
    fcntl(s_cmd_sock, F_SETFL, flags | O_NONBLOCK);

    // 3. Adresse cible d'émission (tensions + télémétrie vers le simulateur)
    memset(&s_udp_target_addr, 0, sizeof(s_udp_target_addr));
    s_udp_target_addr.sin_family = AF_INET;
    s_udp_target_addr.sin_port = htons(UDP_TARGET_PORT);
    inet_pton(AF_INET, UDP_TARGET_IP, &s_udp_target_addr.sin_addr);

    ESP_LOGI(TAG, "[UDP] Initialisé. Capteurs: port %d (non bloquant, perte "
             "déclarée après %d ms de silence) | "
             "Commandes: port %d (non bloquant) | Cible: %s:%d",
             UDP_LOCAL_PORT, CONFIG_RECV_TIMEOUT_MS, UDP_CMD_PORT,
             UDP_TARGET_IP, UDP_TARGET_PORT);
    return ESP_OK;
}

static esp_err_t udp_backend_read_sensors(sensors_data_t *sensors)
{
    sensor_frame_t frame;
    int got = 0;

    /* DRAIN NON BLOQUANT de la file : on garde la trame valide la PLUS
     * RÉCENTE. Indispensable pour la boucle de contrôle : l'émetteur
     * (simulateur) envoie plus vite (2-5 ms) que la boucle FOC ne lit
     * (10 ms) — une lecture FIFO laisserait la file croître sans borne et
     * le contrôle utiliserait des mesures de plus en plus périmées
     * (instabilité). Surtout, la lecture ne doit JAMAIS bloquer la boucle
     * FOC : une attente bloquante (select/recvfrom) étirerait les itérations
     * au-delà de 2 périodes et déclencherait de FAUX POSITIFS du watchdog
     * (REQ-SAFE-009) pendant une simple coupure capteurs. */
    for (;;) {
        int len = recvfrom(s_udp_sock, &frame, sizeof(frame), MSG_DONTWAIT,
                           NULL, NULL);
        if (len <= 0) {
            break;
        }
        if (len == SENSOR_FRAME_SIZE) {
            s_last_frame = frame;
            s_has_last_frame = true;
            s_last_frame_us = esp_timer_get_time();
            got = 1;
        }
        /* trames de taille invalide : ignorées */
    }

    /* Aucune trame disponible à cette itération : la perte capteurs n'est
     * déclarée (ESP_FAIL → fail-safe REQ-SAFE-002) que si le silence dépasse
     * recv_timeout_ms. En deçà, la dernière trame est maintenue (ZOH) — sans
     * jamais bloquer la boucle. */
    if (!got && (!s_has_last_frame ||
                 (esp_timer_get_time() - s_last_frame_us) >
                     (int64_t)CONFIG_RECV_TIMEOUT_MS * 1000)) {
        return ESP_FAIL;
    }

    sensors->ia = s_last_frame.ia;
    sensors->ib = s_last_frame.ib;
    sensors->ic = s_last_frame.ic;
    sensors->theta_m = s_last_frame.theta_m;
    return ESP_OK;
}

static esp_err_t udp_backend_write_voltage(voltage_t voltage)
{
    voltage_frame_t frame = {
        .va = voltage.a,
        .vb = voltage.b,
        .vc = voltage.c
    };

    int len = sendto(s_udp_sock, &frame, sizeof(frame), 0,
                     (struct sockaddr *)&s_udp_target_addr,
                     sizeof(s_udp_target_addr));
    if (len != VOLTAGE_FRAME_SIZE) {
        ESP_LOGW(TAG, "[UDP] Envoi tensions incomplet: %d/%d octets", len, VOLTAGE_FRAME_SIZE);
        return ESP_FAIL;
    }
    return ESP_OK;
}

// -----------------------------------------------------------------------------
// Commandes (non bloquant) et télémétrie — backend UDP
// -----------------------------------------------------------------------------

static int udp_backend_poll_commands(mc_cmd_queue_t *queue)
{
    int decoded = 0;
    uint8_t buf[64];

    for (;;) {
        int len = recvfrom(s_cmd_sock, buf, sizeof(buf), 0, NULL, NULL);
        if (len <= 0) {
            break;  // plus rien en attente (non bloquant) ou erreur
        }
        mc_command_t cmd;
        mc_cmd_decode_result_t res = mc_command_decode(buf, (size_t)len, &cmd);
        if (res == MC_CMD_DECODE_OK) {
            if (mc_cmd_queue_push(queue, &cmd)) {
                decoded++;
            } else {
                ESP_LOGW(TAG, "[UDP] File de commandes pleine — commande perdue");
            }
        } else if (res == MC_CMD_DECODE_ERR_CRC) {
            ESP_LOGW(TAG, "[UDP] Commande ignorée : CRC invalide");
        } else {
            ESP_LOGW(TAG, "[UDP] Commande ignorée : taille invalide (%d)", len);
        }
    }
    return decoded;
}

static esp_err_t udp_backend_send_frame(const void *frame, size_t size)
{
    int len = sendto(s_udp_sock, frame, size, 0,
                     (struct sockaddr *)&s_udp_target_addr,
                     sizeof(s_udp_target_addr));
    if (len != (int)size) {
        ESP_LOGW(TAG, "[UDP] Envoi trame incomplet: %d/%d octets", len, (int)size);
        return ESP_FAIL;
    }
    return ESP_OK;
}

// =============================================================================
// BACKEND REAL — Stub (évolution §6, hors périmètre v0.1)
// =============================================================================

static esp_err_t real_backend_init(void)
{
    ESP_LOGE(TAG, "[REAL] Backend hardware réel non implémenté (évolution §6)");
    ESP_LOGE(TAG, "[REAL] Pour l'implémenter : ADC courants, capteur de position,");
    ESP_LOGE(TAG, "[REAL] PWM triphasés (MCPWM/LEDC + dead time) — voir SPEC-MASTER §6.");
    return ESP_ERR_NOT_SUPPORTED;
}

static esp_err_t real_backend_read_sensors(sensors_data_t *sensors)
{
    (void)sensors;
    return ESP_ERR_NOT_SUPPORTED;
}

static esp_err_t real_backend_write_voltage(voltage_t voltage)
{
    (void)voltage;
    return ESP_ERR_NOT_SUPPORTED;
}

static int real_backend_poll_commands(mc_cmd_queue_t *queue)
{
    (void)queue;
    return 0;
}

static esp_err_t real_backend_send_frame(const void *frame, size_t size)
{
    (void)frame;
    (void)size;
    return ESP_ERR_NOT_SUPPORTED;
}

// =============================================================================
// DISPATCHER PUBLIC — Interface exposée au contrôleur FOC
// =============================================================================

esp_err_t motor_hal_init(hal_backend_t backend)
{
    if (backend >= HAL_BACKEND_COUNT) {
        /* REQ-FONC-002 : backend inconnu → échec propre avec message explicite */
        ESP_LOGE(TAG, "Backend invalide: %d — valeurs acceptées: udp (0), real (1)",
                 (int)backend);
        return ESP_ERR_INVALID_ARG;
    }

    s_active_backend = backend;

    switch (backend) {
        case HAL_BACKEND_UDP:
            return udp_backend_init();
        case HAL_BACKEND_REAL:
            return real_backend_init();
        default:
            ESP_LOGE(TAG, "Backend non géré: %d", (int)backend);
            return ESP_ERR_NOT_SUPPORTED;
    }
}

esp_err_t motor_hal_read_sensors(sensors_data_t *sensors)
{
    if (sensors == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    switch (s_active_backend) {
        case HAL_BACKEND_UDP:  return udp_backend_read_sensors(sensors);
        case HAL_BACKEND_REAL: return real_backend_read_sensors(sensors);
        default:
            ESP_LOGE(TAG, "HAL non initialisé ! Appelez motor_hal_init() d'abord.");
            return ESP_ERR_INVALID_STATE;
    }
}

esp_err_t motor_hal_write_voltage(voltage_t voltage)
{
    switch (s_active_backend) {
        case HAL_BACKEND_UDP:  return udp_backend_write_voltage(voltage);
        case HAL_BACKEND_REAL: return real_backend_write_voltage(voltage);
        default:
            ESP_LOGE(TAG, "HAL non initialisé ! Appelez motor_hal_init() d'abord.");
            return ESP_ERR_INVALID_STATE;
    }
}

int motor_hal_poll_commands(mc_cmd_queue_t *queue)
{
    if (queue == NULL) {
        return -1;
    }
    switch (s_active_backend) {
        case HAL_BACKEND_UDP:  return udp_backend_poll_commands(queue);
        case HAL_BACKEND_REAL: return real_backend_poll_commands(queue);
        default:
            return -1;
    }
}

esp_err_t motor_hal_send_status(const status_frame_t *frame)
{
    if (frame == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    switch (s_active_backend) {
        case HAL_BACKEND_UDP:
            return udp_backend_send_frame(frame, STATUS_FRAME_SIZE);
        case HAL_BACKEND_REAL:
            return real_backend_send_frame(frame, STATUS_FRAME_SIZE);
        default:
            return ESP_ERR_INVALID_STATE;
    }
}

esp_err_t motor_hal_send_config_result(const config_apply_result_t *frame)
{
    if (frame == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    switch (s_active_backend) {
        case HAL_BACKEND_UDP:
            return udp_backend_send_frame(frame, CONFIG_APPLY_RESULT_SIZE);
        case HAL_BACKEND_REAL:
            return real_backend_send_frame(frame, CONFIG_APPLY_RESULT_SIZE);
        default:
            return ESP_ERR_INVALID_STATE;
    }
}

const char *motor_hal_backend_name(void)
{
    switch (s_active_backend) {
        case HAL_BACKEND_UDP:  return "UDP (simulateur)";
        case HAL_BACKEND_REAL: return "REAL (hardware)";
        default:               return "NON INITIALISE";
    }
}
