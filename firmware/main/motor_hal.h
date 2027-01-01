/**
 * motor_hal.h — Hardware Abstraction Layer pour le contrôle moteur
 *
 * Ce header définit l'interface entre la logique de contrôle FOC et le
 * matériel sous-jacent (simulateur UDP ou vrai hardware).
 *
 * Architecture :
 *   - Le contrôleur FOC appelle motor_hal_read_sensors() et motor_hal_write_voltage()
 *   - L'implémentation concrète dépend du backend choisi à l'initialisation
 *     (REQ-FONC-002 : hal.backend dans le YAML)
 *   - Backends disponibles :
 *       * HAL_BACKEND_UDP  : communication UDP avec simulateur (QEMU/PC)
 *       * HAL_BACKEND_REAL : accès direct GPIO/ADC/PWM (stub, évolution §6)
 *
 * Liaisions UDP (spec §2.5) :
 *   - port esp_port      : réception SensorFrame (bloquant avec timeout)
 *   - port esp_cmd_port  : réception CommandFrame (NON bloquant, pollé à
 *                          chaque itération FOC via motor_hal_poll_commands,
 *                          spec §3.2 — jamais bloquant dans la boucle temps réel)
 *   - port sim_port      : émission VoltageFrame + StatusFrame +
 *                          ConfigApplyResult (démultiplexées par taille côté
 *                          simulateur)
 */

#ifndef MOTOR_HAL_H
#define MOTOR_HAL_H

#include "esp_err.h"
#include "protocol.h"
#include "command_link.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Backends matériels disponibles
 *
 * Le backend est choisi au moment de l'initialisation et ne peut plus
 * être changé pendant l'exécution (nécessiterait une réinitialisation).
 */
typedef enum {
    /** Communication UDP avec le simulateur Python (QEMU ou PC local) */
    HAL_BACKEND_UDP = 0,
    /** Accès direct au hardware réel (GPIO/ADC/PWM) — STUB (évolution §6) */
    HAL_BACKEND_REAL,
    /** Nombre total de backends (pour validation) */
    HAL_BACKEND_COUNT
} hal_backend_t;

/**
 * @brief Données capteurs lues depuis le moteur
 *
 * Sur hardware réel, ces valeurs proviendraient des ADC et du capteur
 * de position (encodeur, resolver, Hall sensors).
 * Dans le simulateur, elles sont reçues par UDP depuis Python.
 */
typedef struct {
    float ia;       /**< Courant de phase A en Ampères */
    float ib;       /**< Courant de phase B en Ampères */
    float ic;       /**< Courant de phase C en Ampères (surintensité REQ-SAFE-008) */
    float theta_m;  /**< Angle mécanique du rotor en radians [0, 2π] */
} sensors_data_t;

/**
 * @brief Consignes de tension triphasée à appliquer au moteur
 *
 * Sur hardware réel, ces tensions seraient converties en rapport cyclique
 * PWM pour piloter l'onduleur triphasé.
 * Dans le simulateur, elles sont envoyées par UDP à Python.
 */
typedef struct {
    float a;  /**< Tension de phase A en Volts */
    float b;  /**< Tension de phase B en Volts */
    float c;  /**< Tension de phase C en Volts */
} voltage_t;

/**
 * @brief Initialise le HAL avec le backend spécifié
 *
 * REQ-FONC-002 : un backend inconnu/invalide retourne une erreur explicite
 * (échec propre au démarrage, message dans les logs).
 *
 * @param backend  Backend matériel à utiliser
 * @return ESP_OK si l'initialisation réussit, code d'erreur sinon
 */
esp_err_t motor_hal_init(hal_backend_t backend);

/**
 * @brief Lit les données capteurs depuis le moteur
 *
 * Cette fonction est bloquante ou non selon le backend :
 *   - UDP : bloque jusqu'à réception d'une trame ou timeout (recv_timeout_ms)
 *   - REAL : lirait les ADC instantanément
 *
 * @param[out] sensors  Pointeur vers la structure à remplir
 * @return ESP_OK si les données sont valides, ESP_FAIL si timeout/erreur
 *
 * @warning En cas d'échec (ESP_FAIL), le safety manager met les tensions
 *          à zéro dès l'itération suivante (REQ-SAFE-002).
 */
esp_err_t motor_hal_read_sensors(sensors_data_t *sensors);

/**
 * @brief Écrit les consignes de tension vers le moteur
 *
 * @param voltage  Tensions triphasées à appliquer (déjà clampées ±ABS_VMAX
 *                 par l'appelant, REQ-SAFE-003)
 * @return ESP_OK si l'écriture réussit, code d'erreur sinon
 *
 * @note Sur hardware réel, cette fonction mettrait à jour les registres PWM
 *       (spec §3.3 : toute transition vers IDLE/FAULT force les sorties à 0 %
 *       — garanti par l'appelant qui écrit des tensions nulles).
 */
esp_err_t motor_hal_write_voltage(voltage_t voltage);

/**
 * @brief Poll NON bloquant des commandes interface (spec §3.2)
 *
 * Lit tous les datagrammes CommandFrame en attente sur le socket de
 * commandes, les décode (taille + CRC, command_link.c) et les empile dans
 * la file passée en paramètre. À appeler À CHAQUE itération de la boucle
 * FOC ; ne bloque jamais.
 *
 * @param[in,out] queue  File de commandes à remplir
 * @return nombre de commandes décodées et empilées (-1 si erreur HAL)
 */
int motor_hal_poll_commands(mc_cmd_queue_t *queue);

/**
 * @brief Envoie une StatusFrame de télémétrie à l'interface (REQ-FONC-004)
 *
 * @param frame  Trame de télémétrie (état machine, mesures, compteurs)
 * @return ESP_OK si envoyée
 */
esp_err_t motor_hal_send_status(const status_frame_t *frame);

/**
 * @brief Envoie un ConfigApplyResult à l'interface (REQ-SAFE-005)
 *
 * @param frame  Résultat d'application de config (succès ou rejets détaillés)
 * @return ESP_OK si envoyée
 */
esp_err_t motor_hal_send_config_result(const config_apply_result_t *frame);

/**
 * @brief Retourne le nom lisible du backend actuel (logs)
 */
const char *motor_hal_backend_name(void);

#ifdef __cplusplus
}
#endif

#endif // MOTOR_HAL_H
