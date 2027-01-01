/**
 * config_validate.c — Implémentation de la validation de configuration (C pur)
 *
 * Voir config_validate.h. Mirror de simulator/core/config_validator.py.
 * Traçabilité : REQ-SAFE-005, REQ-SAFE-003, TEST-H-204.
 */

#include "config_validate.h"
#include "safety_limits.h"
#include <stdio.h>
#include <string.h>

// -----------------------------------------------------------------------------
// Recherche de descripteur
// -----------------------------------------------------------------------------

const config_param_spec_t *config_find_spec(uint8_t param_id)
{
    for (int i = 0; i < CONFIG_PARAM_COUNT; i++) {
        if (config_param_table[i].id == param_id) {
            return &config_param_table[i];
        }
    }
    return NULL;
}

// -----------------------------------------------------------------------------
// Résolution des bornes (statiques + dynamiques liés aux limites absolues)
// -----------------------------------------------------------------------------

/**
 * Résout les bornes effectives d'un paramètre.
 * Les bornes dynamiques référencent les limites absolues COMPILÉES
 * (safety_limits.h, REQ-SAFE-003) ou d'autres paramètres de la config.
 */
static void resolve_bounds(const app_config_t *cfg, const config_param_spec_t *spec,
                           float *lo, float *hi, int *exclusive_lo)
{
    *lo = spec->min;
    *hi = spec->max;
    *exclusive_lo = 0;

    switch (spec->bound_kind) {
        case PARAM_BOUND_ABS_VMAX:
            *hi = ABS_VMAX;                       /* REQ-SAFE-003 */
            break;
        case PARAM_BOUND_ABS_IQ_REF:
            *lo = -ABS_IQ_REF_MAX;                /* REQ-SAFE-003 */
            *hi =  ABS_IQ_REF_MAX;
            break;
        case PARAM_BOUND_ABS_OMEGA:
            *hi = ABS_OMEGA_MAX;                  /* REQ-SAFE-003 */
            break;
        case PARAM_BOUND_FOC_PERIOD:
            *hi = (float)cfg->foc_period_ms;
            break;
        case PARAM_BOUND_POSITIVE:
            *lo = 0.0f;
            *exclusive_lo = 1;                    /* strictement > 0 (§2.4) */
            break;
        case PARAM_BOUND_ENUM:
            /* énumération : non validable via une valeur float (SET_CONFIG) */
            break;
        case PARAM_BOUND_STATIC:
        default:
            break;
    }
}

// -----------------------------------------------------------------------------
// Validation d'une valeur
// -----------------------------------------------------------------------------

uint8_t config_validate_value(const app_config_t *cfg, uint8_t param_id, float value)
{
    const config_param_spec_t *spec = config_find_spec(param_id);
    if (spec == NULL) {
        return CONFIG_REASON_UNKNOWN_PARAM;
    }
    /* §2.4 : « Un paramètre froid modifié à chaud doit être rejeté avec le
     * message : "paramètre froid, redémarrage requis" » */
    if (spec->cls == PARAM_CLASS_COLD) {
        return CONFIG_REASON_COLD_PARAM;
    }
    /* Paramètre du simulateur : non applicable au firmware */
    if (spec->target == PARAM_TARGET_SIMULATOR) {
        return CONFIG_REASON_INVALID_TARGET;
    }
    /* Énumérations / chaînes : non modifiables via une valeur float */
    if (spec->ptype == PARAM_TYPE_ENUM) {
        return CONFIG_REASON_INVALID;
    }

    float lo, hi;
    int exclusive_lo;
    resolve_bounds(cfg, spec, &lo, &hi, &exclusive_lo);

    if (exclusive_lo) {
        if (!(value > lo)) {
            return CONFIG_REASON_OUT_OF_BOUNDS;
        }
    } else if (value < lo || value > hi) {
        return CONFIG_REASON_OUT_OF_BOUNDS;
    }
    return CONFIG_REASON_NONE;
}

// -----------------------------------------------------------------------------
// Cohérence inter-paramètres (sous-ensemble firmware)
// -----------------------------------------------------------------------------

uint8_t config_validate_coherence(const app_config_t *cfg, char *err_buf, size_t err_len)
{
    if (cfg->recv_timeout_ms >= cfg->foc_period_ms) {
        if (err_buf && err_len > 0) {
            snprintf(err_buf, err_len,
                     "recv_timeout_ms (%d) doit etre < foc_period_ms (%d)",
                     cfg->recv_timeout_ms, cfg->foc_period_ms);
        }
        return CONFIG_REASON_COHERENCE;
    }
    if (cfg->deadman_timeout_ms < cfg->foc_period_ms) {
        if (err_buf && err_len > 0) {
            snprintf(err_buf, err_len,
                     "deadman_timeout_ms (%d) doit etre >= foc_period_ms (%d)",
                     cfg->deadman_timeout_ms, cfg->foc_period_ms);
        }
        return CONFIG_REASON_COHERENCE;
    }
    if (cfg->sensor_loss_fault_ms < cfg->foc_period_ms) {
        if (err_buf && err_len > 0) {
            snprintf(err_buf, err_len,
                     "sensor_loss_fault_ms (%d) doit etre >= foc_period_ms (%d)",
                     cfg->sensor_loss_fault_ms, cfg->foc_period_ms);
        }
        return CONFIG_REASON_COHERENCE;
    }
    return CONFIG_REASON_NONE;
}

// -----------------------------------------------------------------------------
// Lecture / écriture de paramètres par id
// -----------------------------------------------------------------------------

float config_get_value(const app_config_t *cfg, uint8_t param_id)
{
    switch (param_id) {
        case PARAM_PI_D_KP:          return cfg->pi_d.Kp;
        case PARAM_PI_D_KI:          return cfg->pi_d.Ki;
        case PARAM_PI_D_VMAX:        return cfg->pi_d.Vmax;
        case PARAM_PI_Q_KP:          return cfg->pi_q.Kp;
        case PARAM_PI_Q_KI:          return cfg->pi_q.Ki;
        case PARAM_PI_Q_VMAX:        return cfg->pi_q.Vmax;
        case PARAM_IQ_REFERENCE:     return cfg->iq_reference;
        case PARAM_ID_REFERENCE:     return cfg->id_reference;
        case PARAM_STOP_RAMP_MS:     return (float)cfg->stop_ramp_ms;
        case PARAM_SENSOR_OFFSET_ELEC: return cfg->sensor_offset_elec;
        case PARAM_RECV_TIMEOUT_MS:  return (float)cfg->recv_timeout_ms;
        case PARAM_ESP_PORT:         return (float)cfg->esp_port;
        case PARAM_SIM_PORT:         return (float)cfg->sim_port;
        case PARAM_ESP_CMD_PORT:     return (float)cfg->esp_cmd_port;
        case PARAM_POLE_PAIRS:       return (float)cfg->pole_pairs;
        case PARAM_MOTOR_R:          return cfg->motor_r;
        case PARAM_MOTOR_L:          return cfg->motor_l;
        case PARAM_MOTOR_PHI_M:      return cfg->motor_phi_m;
        case PARAM_MOTOR_J:          return cfg->motor_j;
        case PARAM_MOTOR_B:          return cfg->motor_b;
        case PARAM_FOC_PERIOD_MS:    return (float)cfg->foc_period_ms;
        case PARAM_SUPERVISOR_PERIOD_MS: return (float)cfg->supervisor_period_ms;
        case PARAM_DEADMAN_TIMEOUT_MS:   return (float)cfg->deadman_timeout_ms;
        case PARAM_SENSOR_LOSS_FAULT_MS: return (float)cfg->sensor_loss_fault_ms;
        case PARAM_ARM_MAX_OMEGA:    return cfg->arm_max_omega;
        case PARAM_OVERCURRENT_A:    return cfg->overcurrent_a;
        case PARAM_ANGLE_DRIFT_WARN_RAD: return cfg->angle_drift_warn_rad;
        default:                     return 0.0f;
    }
}

void config_set_value(app_config_t *cfg, uint8_t param_id, float value)
{
    switch (param_id) {
        case PARAM_PI_D_KP:          cfg->pi_d.Kp = value; break;
        case PARAM_PI_D_KI:          cfg->pi_d.Ki = value; break;
        case PARAM_PI_D_VMAX:        cfg->pi_d.Vmax = value; break;
        case PARAM_PI_Q_KP:          cfg->pi_q.Kp = value; break;
        case PARAM_PI_Q_KI:          cfg->pi_q.Ki = value; break;
        case PARAM_PI_Q_VMAX:        cfg->pi_q.Vmax = value; break;
        case PARAM_IQ_REFERENCE:     cfg->iq_reference = value; break;
        case PARAM_ID_REFERENCE:     cfg->id_reference = value; break;
        case PARAM_STOP_RAMP_MS:     cfg->stop_ramp_ms = (int)value; break;
        case PARAM_SENSOR_OFFSET_ELEC: cfg->sensor_offset_elec = value; break;
        case PARAM_RECV_TIMEOUT_MS:  cfg->recv_timeout_ms = (int)value; break;
        case PARAM_ESP_PORT:         cfg->esp_port = (int)value; break;
        case PARAM_SIM_PORT:         cfg->sim_port = (int)value; break;
        case PARAM_ESP_CMD_PORT:     cfg->esp_cmd_port = (int)value; break;
        case PARAM_POLE_PAIRS:       cfg->pole_pairs = (int)value; break;
        case PARAM_MOTOR_R:          cfg->motor_r = value; break;
        case PARAM_MOTOR_L:          cfg->motor_l = value; break;
        case PARAM_MOTOR_PHI_M:      cfg->motor_phi_m = value; break;
        case PARAM_MOTOR_J:          cfg->motor_j = value; break;
        case PARAM_MOTOR_B:          cfg->motor_b = value; break;
        case PARAM_FOC_PERIOD_MS:    cfg->foc_period_ms = (int)value; break;
        case PARAM_SUPERVISOR_PERIOD_MS: cfg->supervisor_period_ms = (int)value; break;
        case PARAM_DEADMAN_TIMEOUT_MS:   cfg->deadman_timeout_ms = (int)value; break;
        case PARAM_SENSOR_LOSS_FAULT_MS: cfg->sensor_loss_fault_ms = (int)value; break;
        case PARAM_ARM_MAX_OMEGA:    cfg->arm_max_omega = value; break;
        case PARAM_OVERCURRENT_A:    cfg->overcurrent_a = value; break;
        case PARAM_ANGLE_DRIFT_WARN_RAD: cfg->angle_drift_warn_rad = value; break;
        default: break;  /* paramètres simulateur / inconnus : ignorés */
    }
}

// -----------------------------------------------------------------------------
// Application atomique d'un batch (REQ-SAFE-005)
// -----------------------------------------------------------------------------

int config_apply_batch(app_config_t *cfg, const config_batch_t *batch,
                       uint8_t *reasons, int *applied_count)
{
    int rejects = 0;
    char err_buf[128];

    *applied_count = 0;
    if (batch->count <= 0 || batch->count > CONFIG_BATCH_MAX) {
        if (reasons) reasons[0] = CONFIG_REASON_INVALID;
        return 1;
    }

    /* 1. Validation de chaque entrée (sans rien modifier) */
    for (int i = 0; i < batch->count; i++) {
        uint8_t reason = config_validate_value(cfg, batch->entries[i].param_id,
                                               batch->entries[i].value);
        if (reasons) {
            reasons[i] = reason;
        }
        if (reason != CONFIG_REASON_NONE) {
            rejects++;
        }
    }
    if (rejects > 0) {
        return rejects;  /* ATOMICITÉ : rien n'est appliqué */
    }

    /* 2. Cohérence de la configuration résultante (projetée) */
    app_config_t projected = *cfg;
    for (int i = 0; i < batch->count; i++) {
        config_set_value(&projected, batch->entries[i].param_id,
                         batch->entries[i].value);
    }
    uint8_t coherence = config_validate_coherence(&projected, err_buf, sizeof(err_buf));
    if (coherence != CONFIG_REASON_NONE) {
        for (int i = 0; i < batch->count; i++) {
            if (reasons) {
                reasons[i] = coherence;
            }
        }
        return batch->count;  /* ATOMICITÉ : rien n'est appliqué */
    }

    /* 3. Application effective (tout est valide) */
    for (int i = 0; i < batch->count; i++) {
        config_set_value(cfg, batch->entries[i].param_id, batch->entries[i].value);
    }
    *applied_count = batch->count;
    return 0;
}
