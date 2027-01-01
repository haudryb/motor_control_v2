/**
 * motor_hal.h — Hardware Abstraction Layer pour le contrôle moteur
 *
 * Ce header définit l'interface entre la logique de contrôle FOC et le
 * matériel sous-jacent (simulateur UDP ou vrai hardware).
 *
 * Architecture :
 *   - Le contrôleur FOC appelle motor_hal_read_sensors() et motor_hal_write_voltage()
 *   - L'implémentation concrète dépend du backend choisi à l'initialisation
 *   - Backends disponibles :
 *       * HAL_BACKEND_UDP  : communication UDP avec simulateur (QEMU/PC)
 *       * HAL_BACKEND_REAL : accès direct GPIO/ADC/PWM (non implémenté)
 *
 * Pour ajouter un nouveau backend :
 *   1. Ajouter une valeur dans hal_backend_t
 *   2. Créer un fichier motor_hal_<backend>.c implémentant les 3 fonctions
 *   3. Modifier motor_hal_init() pour dispatcher vers le bon backend
 */

#ifndef MOTOR_HAL_H
#define MOTOR_HAL_H

#include "esp_err.h"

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
    /** Accès direct au hardware réel (GPIO/ADC/PWM) — NON IMPLEMENTÉ */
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
 * Cette fonction doit être appelée une seule fois au démarrage, avant
 * toute utilisation de motor_hal_read_sensors() ou motor_hal_write_voltage().
 *
 * @param backend  Backend matériel à utiliser
 * @return ESP_OK si l'initialisation réussit, code d'erreur sinon
 *
 * @note Pour HAL_BACKEND_UDP, cette fonction configure les sockets UDP.
 *       Pour HAL_BACKEND_REAL, elle configurerait les GPIO/ADC/PWM.
 */
esp_err_t motor_hal_init(hal_backend_t backend);

/**
 * @brief Lit les données capteurs depuis le moteur
 *
 * Cette fonction est bloquante ou non selon le backend :
 *   - UDP : bloque jusqu'à réception d'une trame ou timeout
 *   - REAL : lirait les ADC instantanément
 *
 * @param[out] sensors  Pointeur vers la structure à remplir
 * @return ESP_OK si les données sont valides, ESP_FAIL si timeout/erreur
 *
 * @warning En cas d'échec (ESP_FAIL), l'appelant doit mettre les tensions
 *          à zéro par sécurité pour éviter l'emballement du moteur.
 */
esp_err_t motor_hal_read_sensors(sensors_data_t *sensors);

/**
 * @brief Écrit les consignes de tension vers le moteur
 *
 * @param voltage  Tensions triphasées à appliquer
 * @return ESP_OK si l'écriture réussit, code d'erreur sinon
 *
 * @note Sur hardware réel, cette fonction mettrait à jour les registres PWM.
 *       Dans le simulateur UDP, elle envoie une trame réseau.
 */
esp_err_t motor_hal_write_voltage(voltage_t voltage);

/**
 * @brief Retourne le nom lisible du backend actuel
 *
 * Utile pour les logs de diagnostic.
 *
 * @return Chaîne de caractères décrivant le backend (ex: "UDP", "REAL")
 */
const char *motor_hal_backend_name(void);

#ifdef __cplusplus
}
#endif

#endif // MOTOR_HAL_H
