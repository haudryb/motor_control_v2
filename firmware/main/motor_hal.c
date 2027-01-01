/**
 * motor_hal.c — Implémentation du HAL avec dispatch vers les backends
 *
 * Ce fichier contient :
 *   1. Le dispatcher motor_hal_init() qui aiguille vers le bon backend
 *   2. Les wrappers motor_hal_read_sensors() et motor_hal_write_voltage()
 *      qui appellent l'implémentation du backend actif
 *   3. L'implémentation du backend UDP (motor_hal_udp.c est inclus ici
 *      pour simplifier la gestion de build ESP-IDF)
 *
 * Pour ajouter un backend REAL :
 *   - Créer motor_hal_real.c avec les fonctions statiques correspondantes
 *   - Décommenter la section REAL dans le dispatcher ci-dessous
 */

#include "motor_hal.h"
#include "esp_log.h"
#include <string.h>
#include <errno.h>
#include <sys/time.h>
#include "lwip/sockets.h"
#include "lwip/inet.h"

// -----------------------------------------------------------------------------
// Inclusion du protocole partagé (généré depuis shared/protocol.py)
// -----------------------------------------------------------------------------
#include "protocol.h"

// -----------------------------------------------------------------------------
// Logs
// -----------------------------------------------------------------------------
static const char *TAG = "motor_hal";

// -----------------------------------------------------------------------------
// État interne du HAL
// -----------------------------------------------------------------------------

/** Backend actuellement actif */
static hal_backend_t s_active_backend = HAL_BACKEND_COUNT;

/** Socket UDP (utilisé uniquement par le backend UDP) */
static int s_udp_sock = -1;

/** Adresse cible pour l'envoi UDP (simulateur Python) */
static struct sockaddr_in s_udp_target_addr;

// -----------------------------------------------------------------------------
// Configuration UDP (issue de config/default.yaml via config_generated.h)
// -----------------------------------------------------------------------------
// Ces valeurs sont générées automatiquement. Pour les modifier, éditez
// config/default.yaml puis régénérez avec :
//   python3 simulator/core/config_loader.py
// -----------------------------------------------------------------------------

#ifndef CONFIG_ESP_PORT
#define CONFIG_ESP_PORT 5000
#endif

#ifndef CONFIG_SIM_PORT
#define CONFIG_SIM_PORT 5001
#endif

#ifndef CONFIG_RECV_TIMEOUT_MS
#define CONFIG_RECV_TIMEOUT_MS 8
#endif

#define UDP_LOCAL_PORT   CONFIG_ESP_PORT
#define UDP_TARGET_PORT  CONFIG_SIM_PORT
#define UDP_TARGET_IP    "10.0.2.2"  // Loopback hôte sous QEMU

// =============================================================================
// BACKEND UDP — Implémentation
// =============================================================================
// Ce backend communique avec le simulateur Python via des sockets UDP.
// Il est utilisé quand le firmware tourne sous QEMU ou sur un ESP32 réel
// connecté au même réseau que le PC de simulation.
// =============================================================================

/**
 * @brief Initialise le backend UDP
 *
 * Crée un socket UDP, le lie au port local, et configure l'adresse
 * cible pour l'envoi des tensions vers le simulateur.
 *
 * @return ESP_OK si succès, ESP_FAIL sinon
 */
static esp_err_t udp_backend_init(void)
{
    // 1. Création du socket UDP
    s_udp_sock = socket(AF_INET, SOCK_DGRAM, IPPROTO_IP);
    if (s_udp_sock < 0) {
        ESP_LOGE(TAG, "[UDP] Impossible de créer le socket: errno %d", errno);
        return ESP_FAIL;
    }

    // 2. Autoriser la réutilisation de l'adresse (évite "Address already in use"
    //    si le firmware est relancé rapidement après un arrêt)
    int opt = 1;
    setsockopt(s_udp_sock, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    // 3. Timeout de réception : si aucune trame n'arrive dans ce délai,
    //    motor_hal_read_sensors() retourne ESP_FAIL (sécurité)
    struct timeval tv = {
        .tv_sec = 0,
        .tv_usec = CONFIG_RECV_TIMEOUT_MS * 1000  // Conversion ms -> µs
    };
    setsockopt(s_udp_sock, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof(tv));

    // 4. Bind sur le port local (réception des sensors depuis le simulateur)
    struct sockaddr_in local_addr = {
        .sin_family = AF_INET,
        .sin_port = htons(UDP_LOCAL_PORT),
        .sin_addr.s_addr = htonl(INADDR_ANY)  // Écouter sur toutes les interfaces
    };

    if (bind(s_udp_sock, (struct sockaddr *)&local_addr, sizeof(local_addr)) < 0) {
        ESP_LOGE(TAG, "[UDP] Échec du bind sur le port %d: errno %d", UDP_LOCAL_PORT, errno);
        close(s_udp_sock);
        s_udp_sock = -1;
        return ESP_FAIL;
    }

    // 5. Configuration de l'adresse cible (envoi des tensions vers le simulateur)
    memset(&s_udp_target_addr, 0, sizeof(s_udp_target_addr));
    s_udp_target_addr.sin_family = AF_INET;
    s_udp_target_addr.sin_port = htons(UDP_TARGET_PORT);
    inet_pton(AF_INET, UDP_TARGET_IP, &s_udp_target_addr.sin_addr);

    ESP_LOGI(TAG, "[UDP] Initialisé. Écoute: port %d | Cible: %s:%d",
             UDP_LOCAL_PORT, UDP_TARGET_IP, UDP_TARGET_PORT);
    return ESP_OK;
}

/**
 * @brief Lit les sensors via UDP (backend UDP)
 *
 * Bloque jusqu'à réception d'une trame SensorFrame ou jusqu'au timeout.
 *
 * @param[out] sensors  Structure à remplir avec les données reçues
 * @return ESP_OK si une trame valide a été reçue, ESP_FAIL sinon
 */
static esp_err_t udp_backend_read_sensors(sensors_data_t *sensors)
{
    sensor_frame_t frame;
    struct sockaddr_in from_addr;
    socklen_t addr_len = sizeof(from_addr);

    // Réception bloquante avec timeout (configuré dans udp_backend_init)
    // On utilise from_addr (et pas s_udp_target_addr) pour ne pas écraser
    // l'adresse cible utilisée par sendto()
    int len = recvfrom(s_udp_sock, &frame, sizeof(frame), 0,
                       (struct sockaddr *)&from_addr, &addr_len);

    if (len <= 0) {
        if (errno == EAGAIN || errno == EWOULDBLOCK) {
            // Timeout : aucune trame reçue dans le délai imparti
            // C'est normal si le simulateur est en pause ou pas démarré
            ESP_LOGD(TAG, "[UDP] Timeout réception (aucune trame)");
        } else {
            // Vraie erreur réseau
            ESP_LOGE(TAG, "[UDP] Erreur recvfrom: errno %d (%s)", errno, strerror(errno));
        }
        return ESP_FAIL;
    }

    // Vérification de la taille (protection contre les trames corrompues)
    if (len != SENSOR_FRAME_SIZE) {
        ESP_LOGW(TAG, "[UDP] Taille de trame invalide: %d (attendu %d)", len, SENSOR_FRAME_SIZE);
        return ESP_FAIL;
    }

    // Dépaquetage : copie directe car les structures sont packed et
    // little-endian des deux côtés (ESP32 et x86)
    sensors->ia = frame.ia;
    sensors->ib = frame.ib;
    sensors->theta_m = frame.theta_m;

    return ESP_OK;
}

/**
 * @brief Écrit les tensions via UDP (backend UDP)
 *
 * Envoie une trame VoltageFrame au simulateur Python.
 *
 * @param voltage  Tensions triphasées à envoyer
 * @return ESP_OK si le paquet a été envoyé, ESP_FAIL sinon
 */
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
        ESP_LOGW(TAG, "[UDP] Envoi incomplet: %d/%d octets", len, VOLTAGE_FRAME_SIZE);
        return ESP_FAIL;
    }

    return ESP_OK;
}

// =============================================================================
// BACKEND REAL — Placeholder (non implémenté)
// =============================================================================
// Ce backend permettra de piloter un vrai moteur via GPIO/ADC/PWM.
// Il est laisse en standby pour une future implémentation.
// =============================================================================

/**
 * @brief Initialise le backend hardware réel (NON IMPLEMENTÉ)
 *
 * @return ESP_ERR_NOT_SUPPORTED toujours, car non implémenté
 */
static esp_err_t real_backend_init(void)
{
    ESP_LOGE(TAG, "[REAL] Backend hardware réel non implémenté");
    ESP_LOGE(TAG, "[REAL] Pour l'implémenter :");
    ESP_LOGE(TAG, "[REAL]   1. Configurer les ADC pour les courants ia/ib");
    ESP_LOGE(TAG, "[REAL]   2. Configurer le capteur de position (encodeur/Hall)");
    ESP_LOGE(TAG, "[REAL]   3. Configurer les PWM triphasés pour l'onduleur");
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

// =============================================================================
// DISPATCHER PUBLIC — Interface exposée au contrôleur FOC
// =============================================================================

esp_err_t motor_hal_init(hal_backend_t backend)
{
    if (backend >= HAL_BACKEND_COUNT) {
        ESP_LOGE(TAG, "Backend invalide: %d", backend);
        return ESP_ERR_INVALID_ARG;
    }

    s_active_backend = backend;

    switch (backend) {
        case HAL_BACKEND_UDP:
            return udp_backend_init();

        case HAL_BACKEND_REAL:
            return real_backend_init();

        default:
            ESP_LOGE(TAG, "Backend non géré: %d", backend);
            return ESP_ERR_NOT_SUPPORTED;
    }
}

esp_err_t motor_hal_read_sensors(sensors_data_t *sensors)
{
    if (sensors == NULL) {
        return ESP_ERR_INVALID_ARG;
    }

    switch (s_active_backend) {
        case HAL_BACKEND_UDP:
            return udp_backend_read_sensors(sensors);

        case HAL_BACKEND_REAL:
            return real_backend_read_sensors(sensors);

        default:
            ESP_LOGE(TAG, "HAL non initialisé ! Appelez motor_hal_init() d'abord.");
            return ESP_ERR_INVALID_STATE;
    }
}

esp_err_t motor_hal_write_voltage(voltage_t voltage)
{
    switch (s_active_backend) {
        case HAL_BACKEND_UDP:
            return udp_backend_write_voltage(voltage);

        case HAL_BACKEND_REAL:
            return real_backend_write_voltage(voltage);

        default:
            ESP_LOGE(TAG, "HAL non initialisé ! Appelez motor_hal_init() d'abord.");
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
