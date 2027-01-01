/**
 * safety_manager.c — Implémentation de la machine à états de sécurité
 *
 * Voir safety_manager.h pour l'architecture et le placement temps réel.
 * C pur (maths + string.h uniquement) : testé côté hôte (TEST-H-206).
 *
 * Traçabilité : REQ-SAFE-001..010, TEST-H-205, TEST-H-206, TEST-S-101..112.
 */

#include "safety_manager.h"
#include "safety_limits.h"
#include "foc_math.h"
#include "foc_pi.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

#ifndef M_PI_F
#define M_PI_F 3.14159265358979323846f
#endif
#define TWO_PI_F (2.0f * M_PI_F)

// Seuil minimal de |Iq| pour estimer la dérive d'angle (REQ-SAFE-007)
#define DRIFT_MIN_IQ_A 0.2f
// Seuil max de |Id_ref| pour considérer « consigne Id = 0 » (REQ-SAFE-007)
#define DRIFT_MAX_ID_REF_A 0.05f

// -----------------------------------------------------------------------------
// Utilitaires internes
// -----------------------------------------------------------------------------

static void transition_to(mc_sm_t *sm, mc_state_t new_state)
{
    if (sm->state == new_state) {
        return;
    }
    sm->prev_state = sm->state;
    sm->state = new_state;
    sm->transition_count++;
}

void mc_sm_latch_fault(mc_sm_t *sm, mc_fault_t cause)
{
    /* REQ-SAFE-001 : FAULT verrouillant. On conserve la PREMIÈRE cause
     * (diagnostic) ; les défauts suivants ne font qu'incrémenter le compteur. */
    if (sm->state != MC_STATE_FAULT) {
        sm->prev_state = sm->state;
        sm->state = MC_STATE_FAULT;
        sm->last_fault = cause;
        sm->transition_count++;
    }
    sm->fault_count++;
    sm->output_enabled = false;
    sm->ramping = false;
}

static void start_ramp(mc_sm_t *sm, app_config_t *cfg)
{
    /* REQ-SAFE-004 / REQ-FONC-006 : rampe de la consigne Iq à zéro en
     * stop_ramp_ms, puis IDLE. La consigne de couple est ANNULÉE dès le
     * début de la rampe : même si la liaison revient en cours de rampe,
     * le moteur ne repart pas sans nouvelle commande ARM+RUN (TEST-S-106). */
    sm->ramping = true;
    sm->ramp_iq_start = safety_clamp_iq_ref(cfg->iq_reference);
    int period = cfg->foc_period_ms > 0 ? cfg->foc_period_ms : 1;
    int ramp_ms = cfg->stop_ramp_ms > 0 ? cfg->stop_ramp_ms : 0;
    sm->ramp_iterations_total = (uint32_t)(ramp_ms / period);
    if (sm->ramp_iterations_total == 0) {
        sm->ramp_iterations_total = 1;
    }
    sm->ramp_iteration = 0;
    cfg->iq_reference = 0.0f;
}

/**
 * La cause du FAULT a-t-elle disparu ? (REQ-SAFE-001 :
 * « ACK n'est accepté que si la cause du défaut a disparu »)
 */
static bool fault_cause_cleared(const mc_sm_t *sm, const app_config_t *cfg)
{
    switch (sm->last_fault) {
        case MC_FAULT_SENSOR_LOSS:
            return sm->last_sensors_ok;
        case MC_FAULT_OVERCURRENT:
            return sm->max_current_meas <= cfg->overcurrent_a;
        case MC_FAULT_WATCHDOG:
            /* la boucle tourne à nouveau (le moniteur a réarmé le compteur) */
            return sm->wd_stall_count == 0;
        case MC_FAULT_CONFIG:
            return true;  /* config rejetée : rien n'a été appliqué */
        case MC_FAULT_SELF_TEST:
            return false; /* cause permanentes : seul un reset matériel suffit */
        case MC_FAULT_DEADMAN:
        case MC_FAULT_OVERSPEED:
        case MC_FAULT_NONE:
        default:
            return true;
    }
}

// -----------------------------------------------------------------------------
// Traitement des commandes (spec §2.5, REQ-FONC-006)
// -----------------------------------------------------------------------------

static void process_command(mc_sm_t *sm, app_config_t *cfg, const mc_command_t *cmd)
{
    /* HEARTBEAT = keepalive deadman (REQ-SAFE-004) : ce n'est pas une
     * commande fonctionnelle — il ne doit pas écraser last_cmd_id /
     * last_cmd_result de la télémétrie (REQ-FONC-007). */
    if (cmd->cmd == CMD_HEARTBEAT) {
        return;
    }

    sm->last_cmd_id = cmd->cmd;
    uint8_t result = CMD_RESULT_OK;

    switch (cmd->cmd) {
        case CMD_ARM:
            /* REQ-SAFE-006 : IDLE→ARMED refusé si omega > arm_max_omega */
            if (sm->state != MC_STATE_IDLE) {
                result = CMD_RESULT_REJECTED;
            } else if (fabsf(sm->omega_meas) > cfg->arm_max_omega) {
                result = CMD_RESULT_ARM_REFUSED_OMEGA;
            } else {
                sm->deadman_triggered = false;
                transition_to(sm, MC_STATE_ARMED);
            }
            break;

        case CMD_DISARM:
            if (sm->state == MC_STATE_ARMED) {
                transition_to(sm, MC_STATE_IDLE);
            } else if (sm->state == MC_STATE_RUNNING) {
                start_ramp(sm, cfg);  /* DISARM depuis RUNNING = arrêt rampé */
            } else {
                result = CMD_RESULT_REJECTED;
            }
            break;

        case CMD_SET_IQ:
            /* Consigne Iq clampée par la limite absolue compilée (REQ-SAFE-003)
             * quoi que demande l'interface. Refusée pendant une rampe :
             * l'opérateur reprend la main après la fin de rampe (ARM+SET_IQ).
             *
             * Autorisée en FAULT/SELF_TEST : la consigne n'est PAS une sortie
             * — les tensions restent gated par la machine à états
             * (output_enable, REQ-SAFE-001/010). Cela permet de préparer ou
             * annuler la consigne pendant un FAULT (acquittement puis ARM). */
            if (sm->ramping) {
                result = CMD_RESULT_REJECTED;
            } else {
                cfg->iq_reference = safety_clamp_iq_ref(cmd->value);
                sm->config_rev++;  /* application de config journalisée (REQ-FONC-008) */
            }
            break;

        case CMD_STOP:
            /* STOP : rampe à zéro en stop_ramp_ms puis IDLE (REQ-FONC-006) */
            if (sm->state == MC_STATE_RUNNING || sm->state == MC_STATE_ARMED) {
                start_ramp(sm, cfg);
            } else if (sm->state == MC_STATE_IDLE) {
                /* déjà à l'arrêt : acquittement idempotent */
            } else {
                result = CMD_RESULT_REJECTED;
            }
            break;

        case CMD_ACK:
            /* REQ-SAFE-001 : ACK manuel UNIQUEMENT, et seulement si la cause
             * du défaut a disparu. */
            if (sm->state == MC_STATE_FAULT && fault_cause_cleared(sm, cfg)) {
                transition_to(sm, MC_STATE_IDLE);
                sm->last_fault = MC_FAULT_NONE;
            } else {
                result = CMD_RESULT_ACK_REFUSED;
            }
            break;

        case CMD_SET_CONFIG:
            /* Accumulation du batch à chaud ; la validation et l'application
             * atomique ont lieu au COMMIT (REQ-SAFE-005). */
            if (sm->pending_batch.count >= CONFIG_BATCH_MAX) {
                result = CMD_RESULT_REJECTED;
            } else {
                sm->pending_batch.entries[sm->pending_batch.count].param_id = cmd->param_id;
                sm->pending_batch.entries[sm->pending_batch.count].value = cmd->value;
                sm->pending_batch.count++;
                sm->batch_active = true;
            }
            break;

        case CMD_CONFIG_COMMIT: {
            /* REQ-SAFE-005 : validation AVANT application, atomique.
             * Si une seule valeur est invalide, rien n'est appliqué. */
            uint8_t reasons[CONFIG_BATCH_MAX];
            int applied = 0;
            memset(reasons, 0, sizeof(reasons));
            uint8_t last_param_id =
                (sm->pending_batch.count > 0)
                    ? sm->pending_batch.entries[sm->pending_batch.count - 1].param_id
                    : 0;
            int rejects = config_apply_batch(cfg, &sm->pending_batch, reasons, &applied);
            /* Mémorise les param_id du batch pour le ConfigApplyResult */
            for (int i = 0; i < sm->pending_batch.count && i < CONFIG_BATCH_MAX; i++) {
                sm->last_batch_param_ids[i] = sm->pending_batch.entries[i].param_id;
            }
            sm->pending_batch.count = 0;
            sm->batch_active = false;

            sm->config_result_pending = true;
            sm->last_batch_rejects = rejects;
            memcpy(sm->last_batch_reasons, reasons, sizeof(reasons));
            if (rejects == 0) {
                sm->config_rev++;
                sm->last_batch_status = CONFIG_STATUS_OK;
                /* valeur effective du dernier paramètre appliqué (écho télémétrie) */
                sm->last_batch_value_echo = config_get_value(cfg, last_param_id);
            } else {
                sm->last_batch_status = CONFIG_STATUS_REJECTED;
                sm->last_batch_value_echo = 0.0f;
                result = CMD_RESULT_REJECTED;
            }
            break;
        }

#ifdef CONFIG_MC_TEST_HOOKS
        case CMD_TEST_HANG:
            /* TEST-S-111 uniquement : simule un gel de la boucle FOC.
             * La tâche FOC bloque sur ce flag (voir main.c). */
            sm->test_hang_requested = true;
            break;
#endif

        default:
            result = CMD_RESULT_UNKNOWN_CMD;
            break;
    }

    sm->last_cmd_result = result;
}

// -----------------------------------------------------------------------------
// API publique
// -----------------------------------------------------------------------------

void mc_sm_init(mc_sm_t *sm)
{
    memset(sm, 0, sizeof(*sm));
    sm->state = MC_STATE_SELF_TEST;   /* spec §2.1 : [*] --> SELF_TEST */
    sm->prev_state = MC_STATE_SELF_TEST;
    sm->last_fault = MC_FAULT_NONE;
    sm->last_cmd_result = CMD_RESULT_NONE;
}

bool mc_sm_self_test(char *err_buf, size_t err_len)
{
    /* REQ-SAFE-010 : auto-test « clarke/park connus, PI bornés » */

    /* 1. Clarke sur cas connu : ia=1, ib=0 → alpha=1, beta=1/√3 */
    foc_alphabeta_t ab = foc_clarke(1.0f, 0.0f);
    if (fabsf(ab.alpha - 1.0f) > 1e-5f ||
        fabsf(ab.beta - ONE_BY_SQRT3) > 1e-5f) {
        if (err_buf && err_len > 0) {
            snprintf(err_buf, err_len, "Clarke invalide: alpha=%f beta=%f",
                     (double)ab.alpha, (double)ab.beta);
        }
        return false;
    }

    /* 2. Park à theta=0 : d=alpha, q=beta ; puis roundtrip Park/inv-Park */
    foc_sincosth_t sc0 = foc_get_sincos(0.0f);
    foc_dq_t dq = foc_park(ab, sc0);
    if (fabsf(dq.d - ab.alpha) > 1e-5f || fabsf(dq.q - ab.beta) > 1e-5f) {
        if (err_buf && err_len > 0) {
            snprintf(err_buf, err_len, "Park(0) invalide: d=%f q=%f",
                     (double)dq.d, (double)dq.q);
        }
        return false;
    }
    foc_alphabeta_t ab2 = foc_inv_park(dq, sc0);
    if (fabsf(ab2.alpha - ab.alpha) > 1e-4f || fabsf(ab2.beta - ab.beta) > 1e-4f) {
        if (err_buf && err_len > 0) {
            snprintf(err_buf, err_len, "Roundtrip Park invalide");
        }
        return false;
    }

    /* 3. Clarke inverse : somme des phases nulle, amplitude conservée */
    foc_abc_t abc = foc_inv_clarke(ab);
    if (fabsf(abc.a + abc.b + abc.c) > 1e-4f) {
        if (err_buf && err_len > 0) {
            snprintf(err_buf, err_len, "Clarke inverse: somme phases non nulle");
        }
        return false;
    }

    /* 4. PI borné + anti-windup : grande erreur → sortie saturée à Vmax et
     * intégrateur gelé (TEST-H-201 mécanisme, vérifié ici au démarrage) */
    foc_pi_config_t pi = { .Kp = 1.0f, .Ki = 140.0f, .Vmax = 24.0f, .Ts = 0.01f };
    foc_pi_state_t pi_state;
    foc_pi_state_reset(&pi_state);
    float u = foc_pi_update(&pi, &pi_state, 1000.0f);
    if (fabsf(u) > 24.0f + 1e-3f) {
        if (err_buf && err_len > 0) {
            snprintf(err_buf, err_len, "PI non borné: u=%f", (double)u);
        }
        return false;
    }
    if (fabsf(pi_state.integral_term) > 1e-3f) {
        if (err_buf && err_len > 0) {
            snprintf(err_buf, err_len, "Anti-windup inactif: I=%f",
                     (double)pi_state.integral_term);
        }
        return false;
    }

    return true;
}

void mc_sm_self_test_done(mc_sm_t *sm, bool ok)
{
    if (ok) {
        transition_to(sm, MC_STATE_IDLE);
    } else {
        mc_sm_latch_fault(sm, MC_FAULT_SELF_TEST);
    }
}

void mc_sm_update(mc_sm_t *sm, app_config_t *cfg, const mc_sm_input_t *in,
                  mc_sm_output_t *out)
{
    /* Horloge virtuelle : une itération = une période FOC (spec §4.0) */
    sm->iteration++;

    /* Mesures courantes (utilisées par les décisions sur commandes) */
    sm->last_sensors_ok = in->sensors_ok;
    sm->omega_meas = safety_clamp_omega(in->omega_meas);  /* REQ-SAFE-003 */
    float max_i = fabsf(in->ia);
    if (fabsf(in->ib) > max_i) max_i = fabsf(in->ib);
    if (fabsf(in->ic) > max_i) max_i = fabsf(in->ic);
    if (fabsf(in->id_meas) > max_i) max_i = fabsf(in->id_meas);
    if (fabsf(in->iq_meas) > max_i) max_i = fabsf(in->iq_meas);
    sm->max_current_meas = max_i;

    /* 1. Commandes reçues (toute commande valide réarme le deadman) */
    for (int i = 0; i < in->num_commands; i++) {
        process_command(sm, cfg, &in->commands[i]);
    }
    if (in->num_commands > 0) {
        sm->iterations_since_cmd = 0;
    } else {
        sm->iterations_since_cmd++;
    }

    /* 2. Perte capteurs (REQ-SAFE-002) : tensions à zéro DÈS cette itération
     * (≤ 1 période FOC) ; FAULT si la perte persiste au-delà de
     * sensor_loss_fault_ms (compté en itérations, horloge virtuelle).
     * La détection ne s'arme qu'après une première réception valide
     * (sensors_ever_ok) : au boot sans simulateur, l'absence de trames
     * n'est pas une « perte » et ne doit pas provoquer de FAULT. */
    if (in->sensors_ok) {
        sm->sensors_ever_ok = true;
        sm->consecutive_sensor_errors = 0;
    } else if (sm->sensors_ever_ok) {
        sm->consecutive_sensor_errors++;
        sm->total_read_errors++;
        sm->output_enabled = false;
        int period = cfg->foc_period_ms > 0 ? cfg->foc_period_ms : 1;
        if ((int)(sm->consecutive_sensor_errors * (uint32_t)period) >=
            cfg->sensor_loss_fault_ms) {
            mc_sm_latch_fault(sm, MC_FAULT_SENSOR_LOSS);
        }
    }

    /* 3. Surintensité LOGIQUE (REQ-SAFE-008) : coupure immédiate + FAULT.
     * Ne remplace pas une protection matérielle (hors périmètre, §1.5). */
    if (in->sensors_ok && sm->state != MC_STATE_FAULT &&
        sm->max_current_meas > cfg->overcurrent_a) {
        mc_sm_latch_fault(sm, MC_FAULT_OVERCURRENT);
    }

    /* 4. Deadman (REQ-SAFE-004) : aucune trame de commande valide pendant
     * deadman_timeout_ms alors que le moteur est armé → rampe à zéro puis
     * IDLE. Compty en itérations (horloge virtuelle). */
    if ((sm->state == MC_STATE_ARMED || sm->state == MC_STATE_RUNNING) &&
        !sm->ramping) {
        int period = cfg->foc_period_ms > 0 ? cfg->foc_period_ms : 1;
        if ((int)(sm->iterations_since_cmd * (uint32_t)period) >=
            cfg->deadman_timeout_ms) {
            sm->deadman_triggered = true;
            start_ramp(sm, cfg);
        }
    }

    /* 5. Rampe d'arrêt en cours : la consigne Iq décroît linéairement */
    float iq_ref_eff;
    if (sm->ramping) {
        sm->ramp_iteration++;
        float progress = (float)sm->ramp_iteration /
                         (float)sm->ramp_iterations_total;
        if (progress > 1.0f) {
            progress = 1.0f;
        }
        iq_ref_eff = sm->ramp_iq_start * (1.0f - progress);
        if (sm->ramp_iteration >= sm->ramp_iterations_total ||
            fabsf(iq_ref_eff) < 1e-4f) {
            iq_ref_eff = 0.0f;
            sm->ramping = false;
            if (sm->state == MC_STATE_RUNNING || sm->state == MC_STATE_ARMED) {
                transition_to(sm, MC_STATE_IDLE);
            }
        }
    } else {
        /* REQ-SAFE-003 : toute consigne est clampée par les bornes absolues
         * compilées, quoi que dise la configuration. */
        iq_ref_eff = safety_clamp_iq_ref(cfg->iq_reference);
    }
    float id_ref_eff = safety_clamp_id_ref(cfg->id_reference);

    /* 6. Transitions pilotées par la consigne (spec §2.1) :
     *    ARMED → RUNNING : consigne Iq non nulle
     *    RUNNING → IDLE  : consigne nulle */
    if (!sm->ramping && sm->state != MC_STATE_FAULT) {
        if (sm->state == MC_STATE_ARMED && iq_ref_eff != 0.0f) {
            transition_to(sm, MC_STATE_RUNNING);
        } else if (sm->state == MC_STATE_RUNNING && iq_ref_eff == 0.0f) {
            transition_to(sm, MC_STATE_IDLE);
        }
    }

    /* 7. Dérive d'angle (REQ-SAFE-007) : alerte si l'erreur d'angle estimée
     * (Id mesuré non nul à consigne Id=0) dépasse le seuil. L'alerte est
     * MÉMORISÉE pendant toute la phase RUNNING (journalisée au front montant
     * par l'appelant) : en régime établi boucle fermée, le régulateur ramène
     * le Id mesuré à zéro dans son propre repère — l'offset capteur n'y est
     * observable que durant le transitoire qui suit son apparition ; une
     * alerte non mémorisée serait manquée. Effacée en quittant RUNNING. */
    if (sm->state == MC_STATE_RUNNING && in->sensors_ok &&
        fabsf(iq_ref_eff) > DRIFT_MIN_IQ_A && fabsf(id_ref_eff) < DRIFT_MAX_ID_REF_A) {
        float drift = mc_estimate_angle_drift(in->id_meas, in->iq_meas);
        if (drift > sm->angle_drift_est_rad) {
            sm->angle_drift_est_rad = drift;  /* conserve le max de la phase */
        }
        if (drift > cfg->angle_drift_warn_rad) {
            sm->angle_drift_alert = true;     /* mémorisée */
        }
    } else if (sm->state != MC_STATE_RUNNING) {
        sm->angle_drift_alert = false;
        sm->angle_drift_est_rad = 0.0f;
    }

    /* 8. Sorties : tensions autorisées UNIQUEMENT en ARMED/RUNNING, sans
     * défaut capteur (REQ-SAFE-010 : « aucune écriture de tension possible
     * hors des états ARMED/RUNNING » ; REQ-SAFE-001 : zéro en FAULT). */
    sm->output_enabled =
        (sm->state == MC_STATE_ARMED || sm->state == MC_STATE_RUNNING) &&
        in->sensors_ok;
    sm->id_ref_eff = id_ref_eff;
    sm->iq_ref_eff = iq_ref_eff;

    out->output_enable = sm->output_enabled;
    out->id_ref = id_ref_eff;
    out->iq_ref = iq_ref_eff;
    out->angle_drift_alert = sm->angle_drift_alert;
    out->angle_drift_est_rad = sm->angle_drift_est_rad;
}

bool mc_sm_watchdog_check(mc_sm_t *sm, uint32_t now_ms, uint32_t period_ms)
{
    /* REQ-SAFE-009 : si la boucle FOC ne s'exécute pas pendant 2 périodes
     * consécutives, le moniteur détecte le gel. Détection TEMPORELLE (délai
     * depuis la dernière progression) pour éviter le verrouillage de phase
     * entre la tâche moniteur et la boucle FOC (même période). */
    if (!sm->wd_initialized) {
        sm->wd_initialized = true;
        sm->wd_last_iteration = sm->iteration;
        sm->wd_last_change_ms = now_ms;
        sm->wd_stall_count = 0;
        return false;
    }
    if (sm->iteration != sm->wd_last_iteration) {
        sm->wd_last_iteration = sm->iteration;
        sm->wd_last_change_ms = now_ms;
        sm->wd_stall_count = 0;
        return false;
    }
    sm->wd_stall_count++;
    if (period_ms == 0) {
        period_ms = 1;
    }
    /* Gel avéré : aucune progression depuis au moins 2 périodes FOC */
    return (now_ms - sm->wd_last_change_ms) >= 2u * period_ms;
}

const char *mc_state_name(mc_state_t state)
{
    switch (state) {
        case MC_STATE_SELF_TEST: return "SELF_TEST";
        case MC_STATE_IDLE:      return "IDLE";
        case MC_STATE_ARMED:     return "ARMED";
        case MC_STATE_RUNNING:   return "RUNNING";
        case MC_STATE_FAULT:     return "FAULT";
        default:                 return "?";
    }
}

const char *mc_fault_name(mc_fault_t fault)
{
    switch (fault) {
        case MC_FAULT_NONE:        return "NONE";
        case MC_FAULT_SELF_TEST:   return "SELF_TEST";
        case MC_FAULT_SENSOR_LOSS: return "SENSOR_LOSS";
        case MC_FAULT_DEADMAN:     return "DEADMAN";
        case MC_FAULT_OVERCURRENT: return "OVERCURRENT";
        case MC_FAULT_WATCHDOG:    return "WATCHDOG";
        case MC_FAULT_CONFIG:      return "CONFIG";
        case MC_FAULT_OVERSPEED:   return "OVERSPEED";
        default:                   return "?";
    }
}

float mc_theta_electric(float theta_m, int pole_pairs, float sensor_offset_elec)
{
    /* REQ-SAFE-007 / TEST-H-205 : theta_e corrigé de l'offset capteur */
    float theta_e = fmodf(theta_m * (float)pole_pairs + sensor_offset_elec, TWO_PI_F);
    if (theta_e < 0.0f) {
        theta_e += TWO_PI_F;
    }
    return theta_e;
}

float mc_estimate_angle_drift(float id_meas, float iq_meas)
{
    /* REQ-SAFE-007 : à consigne Id=0 avec un offset d'angle δ, le vecteur
     * courant mesuré dans le repère tourné de δ donne
     *   Id_mes ≈ -Iq·sin(δ), Iq_mes ≈ Iq·cos(δ)  →  |Id|/|Iq| ≈ tan(|δ|).
     * Estimation simple (petits angles) suffisante pour une alerte. */
    float aq = fabsf(iq_meas);
    if (aq < 1e-3f) {
        return 0.0f;
    }
    return atan2f(fabsf(id_meas), aq);
}
