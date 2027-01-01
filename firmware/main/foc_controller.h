/**
 * foc_controller.h — Contrôleur FOC (Field-Oriented Control) pour PMSM
 *
 * Ce module implémente la boucle de contrôle vectoriel d'un moteur
 * synchrone à aimants permanents (PMSM).
 *
 * Principe du FOC :
 *   1. Mesurer les courants triphasés (ia, ib) et la position rotor (theta_m)
 *   2. Transformer dans le repère tournant (Clarke puis Park) → courants Id, Iq
 *   3. Réguler Id et Iq avec des correcteurs PI
 *   4. Transformer les tensions de commande en repère stator (Park inverse, Clarke inverse)
 *   5. Appliquer les tensions triphasées au moteur
 *
 * Avantages du FOC :
 *   - Contrôle indépendant du flux (Id) et du couple (Iq)
 *   - Couple proportionnel à Iq, comme dans un moteur DC
 *   - Réponse dynamique rapide et précise
 *
 * Ce module est indépendante du matériel : il appelle motor_hal_* pour
 * lire les sensors et écrire les tensions, ce qui permet de l'utiliser
 * avec le simulateur UDP ou le hardware réel sans modification.
 */

#ifndef FOC_CONTROLLER_H
#define FOC_CONTROLLER_H

#include "esp_err.h"
#include "motor_hal.h"
#include "foc_pi.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * @brief Configuration du contrôleur FOC
 *
 * Tous les paramètres sont regroupés dans cette structure pour permettre
 * une configuration centralisée (issue de config/default.yaml).
 */
typedef struct {
    /** Nombre de paires de pôles du moteur (pour calcul theta_e = theta_m * p) */
    int pole_pairs;

    /** Configuration du régulateur PI pour l'axe D (flux) */
    foc_pi_config_t pi_d;

    /** Configuration du régulateur PI pour l'axe Q (couple) */
    foc_pi_config_t pi_q;

    /** Consigne de courant D en Ampères (généralement 0 pour PMSM de surface) */
    float id_reference;

    /** Consigne de courant Q en Ampères (proportionnelle au couple demandé) */
    float iq_reference;
} foc_config_t;

/**
 * @brief État interne du contrôleur FOC
 *
 * Contient les états des régulateurs PI et les dernières valeurs mesurées.
 * Ces données doivent persister entre les appels à foc_controller_step().
 */
typedef struct {
    /** État du régulateur PI axe D (terme intégral) */
    foc_pi_state_t pi_d_state;

    /** État du régulateur PI axe Q (terme intégral) */
    foc_pi_state_t pi_q_state;

    /** Dernières mesures capteurs (pour diagnostic/télémétrie) */
    sensors_data_t last_sensors;

    /** Dernières tensions appliquées (pour diagnostic/télémétrie) */
    voltage_t last_voltage;

    /** Compteur d'erreurs de lecture consécutives (pour détection de panne) */
    uint32_t read_error_count;
} foc_state_t;

/**
 * @brief Initialise le contrôleur FOC
 *
 * Réinitialise les états des régulateurs PI et copie la configuration.
 * Doit être appelée une fois au démarrage avant foc_controller_step().
 *
 * @param[out] state   État du contrôleur à initialiser
 * @param[in]  config  Configuration à appliquer
 */
void foc_controller_init(foc_state_t *state, const foc_config_t *config);

/**
 * @brief Exécute une itération de la boucle FOC
 *
 * Cette fonction réalise un cycle complet de contrôle :
 *   1. Lecture des sensors via motor_hal_read_sensors()
 *   2. Calcul de l'angle électrique theta_e
 *   3. Transformées de Clarke et Park
 *   4. Régulation PI sur les axes D et Q
 *   5. Transformées inverses (Park puis Clarke)
 *   6. Écriture des tensions via motor_hal_write_voltage()
 *
 * En cas d'échec de lecture des sensors (timeout, erreur réseau), les
 * tensions sont mises à zéro par sécurité et le compteur d'erreurs est
 * incrémenté.
 *
 * @param[in,out] state   État du contrôleur (modifié par l/itération)
 * @param[in]     config  Configuration (peut être modifiée à chaud)
 * @return ESP_OK si le cycle s'est déroulé normalement, ESP_FAIL si erreur capteur
 *
 * @note Cette fonction est prévue pour être appelée périodiquement à une
 *       fréquence fixe (typiquement 100 Hz = 10 ms) depuis une tâche FreeRTOS.
 */
esp_err_t foc_controller_step(foc_state_t *state, const foc_config_t *config);

/**
 * @brief Réinitialise les régulateurs PI (remise à zéro des intégrateurs)
 *
 * Utile lors d'un arrêt d'urgence ou d'un changement de mode de contrôle.
 *
 * @param[in,out] state  État du contrôleur à réinitialiser
 */
void foc_controller_reset(foc_state_t *state);

#ifdef __cplusplus
}
#endif

#endif // FOC_CONTROLLER_H
