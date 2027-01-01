/**
 * foc_controller.c — Implémentation du contrôleur FOC intégré à la sécurité
 *
 * Voir foc_controller.h pour le séquencement d'une itération.
 *
 * Traçabilité : REQ-SAFE-001..010, REQ-FONC-004/006/007,
 * TEST-S-101..112 (comportements observables en télémétrie).
 */

#include "foc_controller.h"
#include "foc_math.h"
#include "safety_limits.h"
#include "esp_log.h"
#include <math.h>
#include <string.h>

#ifndef M_PI_F
#define M_PI_F 3.14159265358979323846f
#endif
#define TWO_PI_F (2.0f * M_PI_F)

static const char *TAG = "foc_ctrl";

/** Constante du filtre passe-bas de l'estimation de vitesse (0..1). */
#define OMEGA_FILTER_ALPHA 0.3f

// -----------------------------------------------------------------------------
// Estimation de la vitesse mécanique
// -----------------------------------------------------------------------------
// theta_m est reçu dans [0, 2π) : on le "déroule" par différence finie avec
// repliement à ±π. Borne de Nyquist : |omega_m| < π/dt (314 rad/s à dt=10 ms,
// cohérent avec ABS_OMEGA_MAX — au-delà, l'angle échantillonné aliaserait).

static float estimate_omega(foc_state_t *st, float theta_m, float dt_s)
{
    if (!st->prev_theta_valid) {
        st->prev_theta_m = theta_m;
        st->prev_theta_valid = true;
        return st->omega_est;
    }
    float delta = theta_m - st->prev_theta_m;
    if (delta > M_PI_F) {
        delta -= TWO_PI_F;
    } else if (delta < -M_PI_F) {
        delta += TWO_PI_F;
    }
    st->prev_theta_m = theta_m;

    float omega_inst = (dt_s > 0.0f) ? (delta / dt_s) : 0.0f;
    st->omega_est += OMEGA_FILTER_ALPHA * (omega_inst - st->omega_est);
    /* REQ-SAFE-003 : la vitesse utilisée par le contrôle est clampée */
    return safety_clamp_omega(st->omega_est);
}

// -----------------------------------------------------------------------------
// Télémétrie
// -----------------------------------------------------------------------------

static void send_status_frame(foc_state_t *st, const app_config_t *cfg,
                              const mc_sm_t *sm, const mc_sm_output_t *out,
                              float id_meas, float iq_meas, float omega,
                              voltage_t voltage)
{
    status_frame_t frame;
    memset(&frame, 0, sizeof(frame));

    uint8_t flags = 0;
    if (out->output_enable) {
        flags |= STATUS_FLAG_OUTPUT_ENABLED;
    }
    if (out->angle_drift_alert) {
        flags |= STATUS_FLAG_ANGLE_DRIFT_ALERT;
    }
    if (sm->ramping) {
        flags |= STATUS_FLAG_RAMPING;
    }
    if (sm->deadman_triggered) {
        flags |= STATUS_FLAG_DEADMAN_TRIGGERED;
    }

    frame.state = (uint8_t)sm->state;
    frame.fault_cause = (uint8_t)sm->last_fault;
    frame.flags = flags;
    frame.last_cmd_id = sm->last_cmd_id;
    frame.last_cmd_result = sm->last_cmd_result;
    frame.reserved = 0;
    frame.id_meas = id_meas;
    frame.iq_meas = iq_meas;
    frame.omega_meas = omega;
    frame.va = voltage.a;
    frame.vb = voltage.b;
    frame.vc = voltage.c;
    frame.iq_ref_eff = out->iq_ref;
    frame.id_ref_eff = out->id_ref;
    frame.read_error_count = (uint16_t)(sm->total_read_errors & 0xFFFF);
    frame.foc_iterations = sm->iteration;
    frame.config_rev = sm->config_rev;
    frame.consecutive_sensor_errors =
        (uint16_t)(sm->consecutive_sensor_errors & 0xFFFF);

    motor_hal_send_status(&frame);
}

static void send_config_result_frame(const mc_sm_t *sm)
{
    config_apply_result_t frame;
    memset(&frame, 0, sizeof(frame));

    frame.status = sm->last_batch_status;
    int n = sm->last_batch_rejects;
    if (n > 8) {
        n = 8;  /* MAX_REJECTS côté protocole */
    }
    frame.num_rejects = (uint8_t)n;
    frame.config_rev = sm->config_rev;
    for (int i = 0; i < n; i++) {
        frame.reject_param_id[i] = sm->last_batch_param_ids[i];
        frame.reject_reason[i] = sm->last_batch_reasons[i];
    }
    frame.value_echo = sm->last_batch_value_echo;

    motor_hal_send_config_result(&frame);
}

// -----------------------------------------------------------------------------
// API publique
// -----------------------------------------------------------------------------

void foc_controller_init(foc_state_t *state)
{
    memset(state, 0, sizeof(*state));
    foc_pi_state_reset(&state->pi_d_state);
    foc_pi_state_reset(&state->pi_q_state);
    state->last_sc = foc_get_sincos(0.0f);
    ESP_LOGI(TAG, "FOC initialise (integrateurs PI a zero)");
}

esp_err_t foc_controller_step(foc_state_t *st, app_config_t *cfg,
                              mc_sm_t *sm, mc_cmd_queue_t *cmd_queue)
{
    /* -------------------------------------------------------------------------
     * Étape 1 : poll des commandes interface (NON bloquant, spec §3.2)
     * ------------------------------------------------------------------------- */
    motor_hal_poll_commands(cmd_queue);

    /* -------------------------------------------------------------------------
     * Étape 2 : lecture des capteurs (bloquante avec timeout — backend UDP)
     * ------------------------------------------------------------------------- */
    sensors_data_t sensors = {0};
    esp_err_t read_err = motor_hal_read_sensors(&sensors);
    bool sensors_ok = (read_err == ESP_OK);

    /* -------------------------------------------------------------------------
     * Étape 3 : mesures (theta_e corrigé REQ-SAFE-007, Clarke/Park, omega)
     * ------------------------------------------------------------------------- */
    float id_meas = 0.0f;
    float iq_meas = 0.0f;
    float omega = sm->omega_meas;  /* conserve la dernière estimation si perte */
    foc_sincosth_t sc = st->last_sc;

    if (sensors_ok) {
        st->last_sensors = sensors;
        float theta_e = mc_theta_electric(sensors.theta_m, cfg->pole_pairs,
                                          cfg->sensor_offset_elec);
        sc = foc_get_sincos(theta_e);
        st->last_theta_e = theta_e;
        st->last_sc = sc;

        foc_alphabeta_t i_ab = foc_clarke(sensors.ia, sensors.ib);
        foc_dq_t i_dq = foc_park(i_ab, sc);
        id_meas = i_dq.d;
        iq_meas = i_dq.q;

        float dt_s = (cfg->foc_period_ms > 0) ? (cfg->foc_period_ms / 1000.0f) : 0.01f;
        omega = estimate_omega(st, sensors.theta_m, dt_s);
    }

    /* -------------------------------------------------------------------------
     * Étape 4 : draine la file de commandes
     * ------------------------------------------------------------------------- */
    mc_command_t cmds[MC_CMD_QUEUE_SIZE];
    int num_cmds = 0;
    mc_command_t c;
    while (num_cmds < MC_CMD_QUEUE_SIZE && mc_cmd_queue_pop(cmd_queue, &c)) {
        cmds[num_cmds++] = c;
    }

    /* -------------------------------------------------------------------------
     * Étape 5 : safety manager (commandes, défauts, machine à états,
     * consignes effectives clampées) — REQ-SAFE-001..010
     * ------------------------------------------------------------------------- */
    mc_sm_input_t in = {
        .sensors_ok = sensors_ok,
        .ia = sensors.ia,
        .ib = sensors.ib,
        .ic = sensors.ic,
        .id_meas = id_meas,
        .iq_meas = iq_meas,
        .omega_meas = omega,
        .commands = cmds,
        .num_commands = num_cmds,
    };
    mc_sm_output_t out;
    mc_sm_update(sm, cfg, &in, &out);

    /* -------------------------------------------------------------------------
     * Étape 6 : tensions
     * ------------------------------------------------------------------------- */
    voltage_t voltage = {0.0f, 0.0f, 0.0f};

    if (out.output_enable && sensors_ok) {
        /* Régulation PI sur les consignes EFFECTIVES (clampées + rampées) */
        float error_d = out.id_ref - id_meas;
        float vd = foc_pi_update(&cfg->pi_d, &st->pi_d_state, error_d);
        float error_q = out.iq_ref - iq_meas;
        float vq = foc_pi_update(&cfg->pi_q, &st->pi_q_state, error_q);

        foc_dq_t v_dq = { .d = vd, .q = vq };
        foc_alphabeta_t v_ab = foc_inv_park(v_dq, sc);
        foc_abc_t v_abc = foc_inv_clarke(v_ab);

        /* REQ-SAFE-003 / TEST-H-203 : toute tension de sortie est clampée
         * à ±ABS_VMAX, quoi que dise la configuration. */
        voltage.a = safety_clamp_voltage(v_abc.a);
        voltage.b = safety_clamp_voltage(v_abc.b);
        voltage.c = safety_clamp_voltage(v_abc.c);
    } else {
        /* Hors ARMED/RUNNING ou défaut : tensions à ZERO
         * (REQ-SAFE-001, REQ-SAFE-010) et intégrateurs remis à zéro pour
         * éviter tout à-coup à la prochaine autorisation. */
        foc_pi_state_reset(&st->pi_d_state);
        foc_pi_state_reset(&st->pi_q_state);
    }

    st->last_voltage = voltage;
    motor_hal_write_voltage(voltage);

    /* -------------------------------------------------------------------------
     * Étape 7 : télémétrie (StatusFrame à chaque itération — 100 Hz ≥ 10 Hz
     * requis par REQ-FONC-004 ; ConfigApplyResult si un batch vient d'être
     * traité, REQ-SAFE-005)
     * ------------------------------------------------------------------------- */
    send_status_frame(st, cfg, sm, &out, id_meas, iq_meas, omega, voltage);

    if (sm->config_result_pending) {
        send_config_result_frame(sm);
        sm->config_result_pending = false;
    }

    /* Alerte dérive d'angle : log au front montant (REQ-SAFE-007) */
    if (out.angle_drift_alert && !st->prev_drift_alert) {
        ESP_LOGW(TAG, "ALERTE derive d'angle: est=%.3f rad (seuil=%.3f)",
                 (double)out.angle_drift_est_rad,
                 (double)cfg->angle_drift_warn_rad);
    }
    st->prev_drift_alert = out.angle_drift_alert;

    return sensors_ok ? ESP_OK : ESP_FAIL;
}

void foc_controller_reset(foc_state_t *state)
{
    foc_pi_state_reset(&state->pi_d_state);
    foc_pi_state_reset(&state->pi_q_state);
    state->omega_est = 0.0f;
    state->prev_theta_valid = false;
    ESP_LOGI(TAG, "FOC reinitialise (integrateurs PI a zero)");
}
