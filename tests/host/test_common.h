/* test_common.h — helpers partagés par les tests hôte (config nominale
 * inspirée de firmware/main/config_generated.h, entrées synthetic
 * safety manager). Functions static inline : aucun warning « unused ».
 */

#ifndef TEST_COMMON_H
#define TEST_COMMON_H

#include <string.h>
#include "app_config.h"
#include "safety_manager.h"

/* Configuration nominale (valeurs de config/default.yaml validées). */
static inline app_config_t test_nominal_cfg(void)
{
    app_config_t cfg;
    memset(&cfg, 0, sizeof(cfg));
    cfg.esp_port = 5000;
    cfg.sim_port = 5001;
    cfg.esp_cmd_port = 5002;
    cfg.recv_timeout_ms = 8;
    cfg.pole_pairs = 12;
    cfg.motor_r = 7.0f;
    cfg.motor_l = 0.05f;
    cfg.motor_phi_m = 0.15f;
    cfg.motor_j = 0.01f;
    cfg.motor_b = 0.01f;
    cfg.sensor_offset_elec = 0.0f;
    cfg.foc_period_ms = 10;
    cfg.supervisor_period_ms = 1000;
    cfg.pi_d.Kp = 1.0f;  cfg.pi_d.Ki = 140.0f; cfg.pi_d.Vmax = 24.0f; cfg.pi_d.Ts = 0.01f;
    cfg.pi_q.Kp = 1.0f;  cfg.pi_q.Ki = 140.0f; cfg.pi_q.Vmax = 24.0f; cfg.pi_q.Ts = 0.01f;
    cfg.id_reference = 0.0f;
    cfg.iq_reference = 0.0f;
    cfg.stop_ramp_ms = 50;
    cfg.deadman_timeout_ms = 500;
    cfg.sensor_loss_fault_ms = 100;
    cfg.arm_max_omega = 5.0f;
    cfg.overcurrent_a = 4.0f;
    cfg.angle_drift_warn_rad = 0.3f;
    cfg.backend = APP_BACKEND_UDP;
    return cfg;
}

/* Entrée synthetic nominale : capteurs OK, mesures nulles, aucune commande. */
static inline mc_sm_input_t test_base_input(void)
{
    mc_sm_input_t in;
    memset(&in, 0, sizeof(in));
    in.sensors_ok = true;
    in.commands = NULL;
    in.num_commands = 0;
    return in;
}

/* Exécute une itération portant une unique commande. */
static inline void test_step_cmd(mc_sm_t *sm, app_config_t *cfg,
                                 mc_sm_input_t *in, mc_sm_output_t *out,
                                 const mc_command_t *cmd)
{
    in->commands = cmd;
    in->num_commands = 1;
    mc_sm_update(sm, cfg, in, out);
    in->commands = NULL;
    in->num_commands = 0;
}

/* Init + auto-test OK → IDLE. */
static inline void test_sm_init_idle(mc_sm_t *sm)
{
    mc_sm_init(sm);
    mc_sm_self_test_done(sm, true);
}

#endif /* TEST_COMMON_H */
