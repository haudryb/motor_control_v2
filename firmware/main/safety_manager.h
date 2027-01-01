/**
 * safety_manager.h — Machine à états de sécurité du contrôleur (spec §2.1)
 *
 * Responsabilités (exigences figées §1.6) :
 *   - REQ-SAFE-001 : FAULT verrouillant, tensions à zéro, ACK manuel conditionnel
 *   - REQ-SAFE-002 : perte capteurs → tensions à zéro ≤ 1 itération, FAULT si
 *     persistance au-delà de sensor_loss_fault_ms
 *   - REQ-SAFE-003 : clamps absolus compilés (safety_limits.h) sur consignes
 *   - REQ-SAFE-004 : deadman (rampe à zéro en stop_ramp_ms puis IDLE)
 *   - REQ-SAFE-005 : validation atomique des configs à chaud (config_validate.c)
 *   - REQ-SAFE-006 : ARM refusé si omega > arm_max_omega
 *   - REQ-SAFE-007 : offset capteur + alerte dérive d'angle
 *   - REQ-SAFE-008 : surintensité logique → coupure immédiate + FAULT
 *   - REQ-SAFE-009 : watchdog de la boucle FOC (2 périodes consécutives)
 *   - REQ-SAFE-010 : auto-test au démarrage, aucune tension hors ARMED/RUNNING
 *
 * Placement temps réel (spec §3.2, décision documentée) : mc_sm_update() est
 * appelé SÉQUENTIELLEMENT dans la tâche de la boucle FOC (pas de concurrence
 * sur la machine à états en fonctionnement nominal). Seul le watchdog
 * (mc_sm_watchdog_check) tourne dans une tâche dédiée core 0 : il ne fait que
 * lire le compteur d'itérations et, en cas de gel avéré, couper les tensions
 * et verrouiller le FAULT (la boucle FOC étant gelée, il n'y a pas d'écrivain
 * concurrent à ce moment-là).
 *
 * Temps : tous les délais sont comptés en ITERATIONS de boucle FOC
 * (horloge virtuelle exacte sous QEMU, spec §4.0 — « règle des deadlines »).
 *
 * C pur sans dépendance ESP-IDF : compilé et testé côté hôte (TEST-H-206).
 */

#ifndef SAFETY_MANAGER_H
#define SAFETY_MANAGER_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "app_config.h"
#include "protocol.h"        /* mc_state_t, mc_fault_t, cmd_t, cmd_result_t */
#include "command_link.h"    /* mc_command_t */
#include "config_validate.h" /* config_batch_t */

#ifdef __cplusplus
extern "C" {
#endif

/** État complet du safety manager (exposé en télémétrie, spec §2.1). */
typedef struct {
    /* --- Machine à états --- */
    mc_state_t state;              /**< état courant */
    mc_state_t prev_state;         /**< état précédent (dernière transition) */
    mc_fault_t last_fault;         /**< cause du dernier FAULT */
    uint32_t fault_count;          /**< nombre de passages en FAULT */
    uint32_t transition_count;     /**< nombre de transitions */

    /* --- Horloge virtuelle : compteurs en itérations FOC (spec §4.0) --- */
    volatile uint32_t iteration;   /**< incrémenté à chaque mc_sm_update */
    uint32_t iterations_since_cmd; /**< deadman (REQ-SAFE-004) */
    uint32_t consecutive_sensor_errors; /**< perte capteurs (REQ-SAFE-002) */
    uint32_t total_read_errors;    /**< total erreurs de lecture capteurs */

    /* --- Dernières mesures (pour les décisions sur commandes) --- */
    bool last_sensors_ok;
    bool sensors_ever_ok;      /**< capteurs déjà reçus au moins une fois
                                    (la « perte » capteurs n'a de sens qu'après
                                    une première réception — au boot sans
                                    simulateur, pas de FAULT intempestif) */
    float omega_meas;
    float max_current_meas;

    /* --- Rampe d'arrêt (REQ-SAFE-004, REQ-FONC-006 STOP) --- */
    bool ramping;
    float ramp_iq_start;
    uint32_t ramp_iterations_total;
    uint32_t ramp_iteration;
    bool deadman_triggered;        /**< flag télémétrie (effacé au prochain ARM) */

    /* --- Watchdog boucle FOC (REQ-SAFE-009) --- */
    /* Écrits par la tâche moniteur (core 0), lus par la tâche FOC (ACK).
     * Le watchdog est TEMPOREL : il mesure le délai écoulé depuis la
     * dernière progression du compteur d'itérations (et non un simple
     * nombre de checks) — un comptage de checks à période égale à celle
     * de la boucle FOC peut se verrouiller en phase et faussement
     * détecter un gel (constaté sous QEMU). */
    volatile uint32_t wd_last_iteration;
    volatile uint32_t wd_last_change_ms;
    volatile uint32_t wd_stall_count;
    volatile bool wd_initialized;

    /* --- Config à chaud (REQ-SAFE-005) --- */
    uint16_t config_rev;           /**< révision config (télémétrie) */
    config_batch_t pending_batch;  /**< batch en cours d'accumulation */
    bool batch_active;
    /* Résultat du dernier COMMIT, à envoyer en ConfigApplyResult */
    bool config_result_pending;
    uint8_t last_batch_status;     /**< config_status_t */
    uint8_t last_batch_reasons[CONFIG_BATCH_MAX];
    uint8_t last_batch_param_ids[CONFIG_BATCH_MAX];
    int last_batch_rejects;
    float last_batch_value_echo;

    /* --- Dérive d'angle (REQ-SAFE-007) --- */
    bool angle_drift_alert;
    float angle_drift_est_rad;

    /* --- Dernière commande reçue (télémétrie, REQ-FONC-007) --- */
    uint8_t last_cmd_id;
    uint8_t last_cmd_result;       /**< cmd_result_t */

    /* --- Sortie courante --- */
    bool output_enabled;
    float id_ref_eff;
    float iq_ref_eff;

#ifdef CONFIG_MC_TEST_HOOKS
    /* Hook de test UNIQUEMENT (TEST-S-111) : gel simulé de la boucle FOC.
     * Compilé seulement si CONFIG_MC_TEST_HOOKS (Kconfig, sdkconfig.defaults). */
    volatile bool test_hang_requested;
#endif
} mc_sm_t;

/** Entrées d'une itération (mesures + commandes reçues). */
typedef struct {
    bool sensors_ok;
    float ia, ib, ic;        /**< courants phase mesurés (A) */
    float id_meas, iq_meas;  /**< courants dq mesurés (A) */
    float omega_meas;        /**< vitesse mécanique estimée (rad/s) */
    const mc_command_t *commands; /**< commandes reçues depuis la dernière itération */
    int num_commands;
} mc_sm_input_t;

/** Sorties d'une itération (consignes effectives pour le contrôleur). */
typedef struct {
    bool output_enable;      /**< true UNIQUEMENT en ARMED/RUNNING sans défaut */
    float id_ref;            /**< consigne Id effective (clampée REQ-SAFE-003) */
    float iq_ref;            /**< consigne Iq effective (clampée + rampe) */
    bool angle_drift_alert;  /**< alerte dérive d'angle (REQ-SAFE-007) */
    float angle_drift_est_rad;
} mc_sm_output_t;

/** Initialise le safety manager dans l'état SELF_TEST (spec §2.1). */
void mc_sm_init(mc_sm_t *sm);

/**
 * Auto-test de démarrage (REQ-SAFE-010) : Clarke/Park sur cas connus,
 * PI borné (anti-windup). À appeler après l'init HAL, avant la boucle FOC.
 *
 * @param err_buf  recevant un message explicite en cas d'échec (peut être NULL)
 * @param err_len  taille du buffer
 * @return true si l'auto-test passe
 */
bool mc_sm_self_test(char *err_buf, size_t err_len);

/**
 * Termine la phase SELF_TEST : succès → IDLE, échec → FAULT verrouillé
 * (REQ-SAFE-010 : « SELF_TEST --> IDLE : auto-test OK / FAULT : échec »).
 */
void mc_sm_self_test_done(mc_sm_t *sm, bool ok);

/**
 * Exécute une itération de sécurité : traite les commandes, détecte les
 * défauts, fait évoluer la machine à états, calcule les consignes effectives.
 *
 * Appelé SÉQUENTIELLEMENT dans la tâche de la boucle FOC (spec §3.2).
 * cfg est mutable : STOP/deadman annulent la consigne Iq (REQ-SAFE-004) et
 * les configs à chaud validées y sont appliquées (REQ-SAFE-005).
 */
void mc_sm_update(mc_sm_t *sm, app_config_t *cfg, const mc_sm_input_t *in,
                  mc_sm_output_t *out);

/**
 * Watchdog de la boucle FOC (REQ-SAFE-009), à appeler périodiquement depuis
 * la tâche moniteur (core 0).
 *
 * Détection TEMPORELLE : si le compteur d'itérations n'a pas progressé depuis
 * au moins 2 × period_ms (2 périodes FOC consécutives sans exécution),
 * retourne true. L'appelant DOIT alors couper les tensions et verrouiller
 * le FAULT (mc_sm_latch_fault(sm, MC_FAULT_WATCHDOG)).
 *
 * @param sm         safety manager
 * @param now_ms     temps monotonique courant en ms (esp_timer côté cible,
 *                   temps synthétique côté tests hôte)
 * @param period_ms  période de la boucle FOC en ms
 * @return true si un gel est détecté
 */
bool mc_sm_watchdog_check(mc_sm_t *sm, uint32_t now_ms, uint32_t period_ms);

/** Verrouille le FAULT avec une cause (REQ-SAFE-001 : état verrouillant). */
void mc_sm_latch_fault(mc_sm_t *sm, mc_fault_t cause);

/** Noms lisibles (logs, télémétrie). */
const char *mc_state_name(mc_state_t state);
const char *mc_fault_name(mc_fault_t fault);

/**
 * Angle électrique corrigé de l'offset capteur (REQ-SAFE-007, TEST-H-205) :
 *   theta_e = (theta_m * pole_pairs + sensor_offset_elec) mod 2π
 */
float mc_theta_electric(float theta_m, int pole_pairs, float sensor_offset_elec);

/**
 * Estimation de l'erreur d'angle depuis les courants mesurés (REQ-SAFE-007) :
 * à consigne Id=0 avec un offset δ, |Id_mes|/|Iq_mes| ≈ tan(|δ|).
 * Retourne 0 si |Iq_mes| est trop faible pour être exploitable.
 */
float mc_estimate_angle_drift(float id_meas, float iq_meas);

#ifdef __cplusplus
}
#endif

#endif // SAFETY_MANAGER_H
