/**
 * foc_controller.h — Contrôleur FOC (Field-Oriented Control) pour PMSM
 *
 * Ce module implémente la boucle de contrôle vectoriel d'un moteur
 * synchrone à aimants permanents (PMSM), INTÉGRÉE à la machine à états de
 * sécurité (safety_manager.c, spec §2.1) :
 *
 *   1. Poll des commandes interface (non bloquant, spec §3.2)
 *   2. Lecture des capteurs via motor_hal_read_sensors()
 *   3. Calcul de theta_e (corrigé de sensor_offset_elec, REQ-SAFE-007) et
 *      estimation de la vitesse mecanique
 *   4. Transformées de Clarke et Park → courants Id, Iq mesurés
 *   5. mc_sm_update() : commandes, défauts, machine à états, consignes
 *      effectives clampées (REQ-SAFE-001..010)
 *   6. Si sorties autorisées (ARMED/RUNNING uniquement, REQ-SAFE-010) :
 *      régulation PI sur les consignes effectives, transformées inverses,
 *      clamp des tensions à ±ABS_VMAX (REQ-SAFE-003), écriture HAL
 *      Sinon : tensions à zéro (REQ-SAFE-001)
 *   7. Télémétrie : StatusFrame à chaque itération (≥ 10 Hz requis,
 *      REQ-FONC-004) + ConfigApplyResult si un batch de config vient
 *      d'être traité (REQ-SAFE-005)
 *
 * Ce module dépend du HAL (motor_hal_*) et d'ESP-IDF (esp_log) : il est
 * compilé pour la cible/QEMU. La logique pure (maths, machine à états,
 * validation) reste dans foc_libs/ et les modules C purs, testés côté hôte.
 */

#ifndef FOC_CONTROLLER_H
#define FOC_CONTROLLER_H

#include "esp_err.h"
#include "motor_hal.h"
#include "foc_pi.h"
#include "foc_math.h"
#include "app_config.h"
#include "safety_manager.h"
#include "command_link.h"

#ifdef __cplusplus
extern "C" {
#endif

/**
 * État interne du contrôleur FOC (persiste entre les itérations).
 */
typedef struct {
    /** État du régulateur PI axe D (terme intégral) */
    foc_pi_state_t pi_d_state;

    /** État du régulateur PI axe Q (terme intégral) */
    foc_pi_state_t pi_q_state;

    /** Dernières mesures capteurs (diagnostic/télémétrie) */
    sensors_data_t last_sensors;

    /** Dernières tensions appliquées (diagnostic/télémétrie) */
    voltage_t last_voltage;

    /** Dernier angle électrique et son sinus/cosinus (réutilisés pour les tensions) */
    float last_theta_e;
    foc_sincosth_t last_sc;

    /* --- Estimation de la vitesse mécanique (différence finie sur theta_m
     * déroulé + filtre passe-bas ; borne de Nyquist : |omega| < π/dt, soit
     * 314 rad/s à 10 ms — cohérent avec ABS_OMEGA_MAX) --- */
    float prev_theta_m;
    bool prev_theta_valid;
    float omega_est;

    /** Front montant de l'alerte dérive d'angle (log une fois, REQ-SAFE-007) */
    bool prev_drift_alert;
} foc_state_t;

/**
 * Initialise le contrôleur FOC (intégrateurs PI à zéro, estimations à zéro).
 *
 * @param[out] state   État du contrôleur à initialiser
 */
void foc_controller_init(foc_state_t *state);

/**
 * Exécute une itération complète de la boucle FOC + sécurité.
 *
 * Séquencement (une itération = une période FOC, horloge virtuelle §4.0) :
 *   poll commandes → lecture capteurs → mesures dq/omega → mc_sm_update
 *   → tensions (PI + clamps si autorisées, zéro sinon) → télémétrie.
 *
 * @param[in,out] state      État du contrôleur
 * @param[in,out] config     Configuration runtime (mutable : configs à chaud
 *                           validées et annulation de consigne sur STOP/deadman)
 * @param[in,out] sm         Safety manager (machine à états)
 * @param[in,out] cmd_queue  File des commandes reçues (remplie par le poll HAL)
 * @return ESP_OK si les capteurs ont été lus, ESP_FAIL sinon (les tensions
 *         ont dans tous les cas été écrites — à zéro en cas de défaut)
 */
esp_err_t foc_controller_step(foc_state_t *state, app_config_t *config,
                              mc_sm_t *sm, mc_cmd_queue_t *cmd_queue);

/**
 * Réinitialise les régulateurs PI (remise à zéro des intégrateurs).
 */
void foc_controller_reset(foc_state_t *state);

#ifdef __cplusplus
}
#endif

#endif // FOC_CONTROLLER_H
