/* test_safety.c — TEST-H-205 / TEST-H-206, REQ-SAFE-001..010 :
 * machine à états de sécurité (safety_manager.c, C pur).
 *
 * Traçabilité :
 *   TEST-H-205 : offset capteur / theta_electrique, dérive d'angle
 *   TEST-H-206 : table de transitions, FAULT verrouillants, ACK conditionnel
 *   REQ-SAFE-001 : FAULT verrouillant, ACK manuel conditionnel
 *   REQ-SAFE-002 : perte capteurs → tensions à zéro ≤ 1 itération, FAULT si
 *                  persistance > sensor_loss_fault_ms
 *   REQ-SAFE-003 : clamps absolus appliqués par la machine à états
 *   REQ-SAFE-004 : deadman (rampe à zéro puis IDLE, consigne annulée)
 *   REQ-SAFE-006 : ARM refusé si omega > arm_max_omega
 *   REQ-SAFE-007 : offset capteur + alerte dérive d'angle
 *   REQ-SAFE-008 : surintensité logique → coupure immédiate + FAULT
 *   REQ-SAFE-009 : watchdog temporel de la boucle FOC (2 périodes)
 *   REQ-SAFE-010 : auto-test au démarrage, aucune tension hors ARMED/RUNNING
 *
 * Horloge virtuelle : tous les délais sont comptés en ITERATIONS de boucle
 * FOC (foc_period_ms = 10 ms) : deadman 500 ms = 50 itérations, sensor
 * loss 100 ms = 10 itérations, rampe 50 ms = 5 itérations.
 */

#include "unity.h"
#include "test_common.h"
#include "safety_manager.h"
#include "safety_limits.h"
#include "protocol.h"
#include <math.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif
#define TWO_PI_F (2.0f * (float)M_PI)

#define TOL 1e-5f

void setUp(void) {}
void tearDown(void) {}

/* ------------------------------------------------------------------------- */
/* TEST-H-205 / REQ-SAFE-007 : angle électrique corrigé de l'offset capteur   */
/* ------------------------------------------------------------------------- */

void test_h_205_theta_electric_cas_connu(void)
{
    /* theta_e = (theta_m * pole_pairs + offset) mod 2π */
    float expected = fmodf(0.1f * 12.0f + 0.5f, TWO_PI_F);
    TEST_ASSERT_FLOAT_WITHIN(TOL, expected,
                             mc_theta_electric(0.1f, 12, 0.5f));
    TEST_ASSERT_FLOAT_WITHIN(TOL, 1.7f, mc_theta_electric(0.1f, 12, 0.5f));
}

void test_h_205_theta_electric_offset_negatif(void)
{
    float expected = fmodf(0.1f * 12.0f - 0.5f, TWO_PI_F);
    TEST_ASSERT_FLOAT_WITHIN(TOL, expected,
                             mc_theta_electric(0.1f, 12, -0.5f));
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.7f, mc_theta_electric(0.1f, 12, -0.5f));
}

void test_h_205_theta_electric_wrap_dans_0_2pi(void)
{
    /* wrap positif : 12 rad > 2π */
    float v = mc_theta_electric(1.0f, 12, 0.0f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 12.0f - (float)(2.0 * M_PI), v);
    TEST_ASSERT_TRUE(v >= 0.0f && v < TWO_PI_F);

    /* wrap négatif : -12 rad → ramené dans [0, 2π) */
    v = mc_theta_electric(-1.0f, 12, 0.0f);
    TEST_ASSERT_TRUE(v >= 0.0f && v < TWO_PI_F);
    TEST_ASSERT_FLOAT_WITHIN(TOL, (float)(2.0 * M_PI) - (12.0f - (float)(2.0 * M_PI)), v);

    /* balayage : toujours dans [0, 2π) */
    for (float th = -10.0f; th <= 10.0f; th += 0.37f) {
        for (float off = -7.0f; off <= 7.0f; off += 1.3f) {
            v = mc_theta_electric(th, 12, off);
            TEST_ASSERT_TRUE_MESSAGE(v >= 0.0f && v < TWO_PI_F,
                                     "theta_e hors de [0, 2π)");
        }
    }
}

void test_h_205_estimation_derive_angle(void)
{
    /* REQ-SAFE-007 : |Id_mes|/|Iq_mes| ≈ tan(|δ|) → δ = atan2(|Id|, |Iq|) */
    TEST_ASSERT_FLOAT_WITHIN(TOL, atan2f(0.3f, 1.0f),
                             mc_estimate_angle_drift(0.3f, 1.0f));
    TEST_ASSERT_FLOAT_WITHIN(TOL, atan2f(0.5f, 1.0f),
                             mc_estimate_angle_drift(0.5f, 1.0f));
    /* signes : la valeur absolue est utilisée */
    TEST_ASSERT_FLOAT_WITHIN(TOL, atan2f(0.3f, 1.0f),
                             mc_estimate_angle_drift(-0.3f, -1.0f));
    /* |Iq| trop faible → inexploitable → 0 */
    TEST_ASSERT_EQUAL_FLOAT(0.0f, mc_estimate_angle_drift(0.5f, 0.0f));
    TEST_ASSERT_EQUAL_FLOAT(0.0f, mc_estimate_angle_drift(0.5f, 1e-4f));
}

/* ------------------------------------------------------------------------- */
/* REQ-SAFE-010 : auto-test au démarrage                                      */
/* ------------------------------------------------------------------------- */

void test_req_safe_010_self_test_passe(void)
{
    char err_buf[128];
    err_buf[0] = '\0';
    TEST_ASSERT_TRUE_MESSAGE(mc_sm_self_test(err_buf, sizeof(err_buf)), err_buf);
}

void test_req_safe_010_self_test_echec_verrouille_fault(void)
{
    mc_sm_t sm;
    mc_sm_init(&sm);
    TEST_ASSERT_EQUAL(MC_STATE_SELF_TEST, sm.state);
    mc_sm_self_test_done(&sm, false);
    TEST_ASSERT_EQUAL(MC_STATE_FAULT, sm.state);
    TEST_ASSERT_EQUAL(MC_FAULT_SELF_TEST, sm.last_fault);

    /* REQ-SAFE-001 : cause permanente → ACK refusé, FAULT verrouillé */
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;
    mc_command_t ack = { .cmd = CMD_ACK, .param_id = 0, .value = 0.0f, .seq = 1 };
    test_step_cmd(&sm, &cfg, &in, &out, &ack);
    TEST_ASSERT_EQUAL(CMD_RESULT_ACK_REFUSED, sm.last_cmd_result);
    TEST_ASSERT_EQUAL(MC_STATE_FAULT, sm.state);
    TEST_ASSERT_FALSE(out.output_enable);
}

void test_req_safe_010_aucune_tension_hors_armed_running(void)
{
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;

    /* SELF_TEST : aucune tension */
    mc_sm_init(&sm);
    mc_sm_update(&sm, &cfg, &in, &out);
    TEST_ASSERT_EQUAL(MC_STATE_SELF_TEST, sm.state);
    TEST_ASSERT_FALSE(out.output_enable);

    /* IDLE : aucune tension */
    mc_sm_self_test_done(&sm, true);
    mc_sm_update(&sm, &cfg, &in, &out);
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);
    TEST_ASSERT_FALSE(out.output_enable);
}

/* ------------------------------------------------------------------------- */
/* TEST-H-206 : table de transitions nominale                                 */
/* ------------------------------------------------------------------------- */

void test_h_206_transitions_nominales(void)
{
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;

    /* init → SELF_TEST */
    mc_sm_init(&sm);
    TEST_ASSERT_EQUAL(MC_STATE_SELF_TEST, sm.state);

    /* auto-test OK → IDLE */
    mc_sm_self_test_done(&sm, true);
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);

    /* ARM (omega=0) → ARMED, tensions autorisées */
    mc_command_t arm = { .cmd = CMD_ARM, .param_id = 0, .value = 0.0f, .seq = 1 };
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    TEST_ASSERT_EQUAL(MC_STATE_ARMED, sm.state);
    TEST_ASSERT_EQUAL(CMD_RESULT_OK, sm.last_cmd_result);
    TEST_ASSERT_TRUE(out.output_enable);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, out.iq_ref);

    /* SET_IQ 1.0 → RUNNING */
    mc_command_t set_iq = { .cmd = CMD_SET_IQ, .param_id = 0, .value = 1.0f, .seq = 2 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq);
    TEST_ASSERT_EQUAL(MC_STATE_RUNNING, sm.state);
    TEST_ASSERT_EQUAL(CMD_RESULT_OK, sm.last_cmd_result);
    TEST_ASSERT_TRUE(out.output_enable);
    TEST_ASSERT_EQUAL_FLOAT(1.0f, out.iq_ref);
    TEST_ASSERT_EQUAL_FLOAT(1.0f, cfg.iq_reference);

    /* SET_IQ 0 → IDLE, tensions coupées */
    mc_command_t set_iq0 = { .cmd = CMD_SET_IQ, .param_id = 0, .value = 0.0f, .seq = 3 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq0);
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);
    TEST_ASSERT_FALSE(out.output_enable);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, out.iq_ref);
}

/* REQ-SAFE-003 : la consigne Iq qui traverse la machine à états est
 * clampée par la limite absolue compilée, quoi que demande l'interface. */
void test_h_206_req_safe_003_set_iq_clampe(void)
{
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;
    test_sm_init_idle(&sm);

    mc_command_t arm = { .cmd = CMD_ARM, .param_id = 0, .value = 0.0f, .seq = 1 };
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    TEST_ASSERT_EQUAL(MC_STATE_ARMED, sm.state);

    /* l'interface demande 10 A → clampé à ABS_IQ_REF_MAX = 2 A */
    mc_command_t set_iq = { .cmd = CMD_SET_IQ, .param_id = 0, .value = 10.0f, .seq = 2 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq);
    TEST_ASSERT_EQUAL(MC_STATE_RUNNING, sm.state);
    TEST_ASSERT_EQUAL_FLOAT(ABS_IQ_REF_MAX, cfg.iq_reference);
    TEST_ASSERT_EQUAL_FLOAT(ABS_IQ_REF_MAX, out.iq_ref);

    /* et -10 A → -2 A */
    mc_command_t set_iq_neg = { .cmd = CMD_SET_IQ, .param_id = 0, .value = -10.0f, .seq = 3 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq_neg);
    TEST_ASSERT_EQUAL_FLOAT(-ABS_IQ_REF_MAX, cfg.iq_reference);
    TEST_ASSERT_EQUAL_FLOAT(-ABS_IQ_REF_MAX, out.iq_ref);
}

/* ------------------------------------------------------------------------- */
/* REQ-SAFE-006 : ARM refusé si omega > arm_max_omega                         */
/* ------------------------------------------------------------------------- */

void test_req_safe_006_arm_refuse_omega_eleve(void)
{
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;
    test_sm_init_idle(&sm);

    /* omega = 10 > arm_max_omega = 5 → refus explicite, état IDLE */
    in.omega_meas = 10.0f;
    mc_command_t arm = { .cmd = CMD_ARM, .param_id = 0, .value = 0.0f, .seq = 1 };
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);
    TEST_ASSERT_EQUAL(CMD_RESULT_ARM_REFUSED_OMEGA, sm.last_cmd_result);
    TEST_ASSERT_FALSE(out.output_enable);

    /* omega négatif élevé : |omega| est comparé */
    in.omega_meas = -10.0f;
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);
    TEST_ASSERT_EQUAL(CMD_RESULT_ARM_REFUSED_OMEGA, sm.last_cmd_result);

    /* frontière : omega == arm_max_omega est accepté (comparaison stricte) */
    in.omega_meas = 5.0f;
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    TEST_ASSERT_EQUAL(MC_STATE_ARMED, sm.state);
    TEST_ASSERT_EQUAL(CMD_RESULT_OK, sm.last_cmd_result);
}

/* ------------------------------------------------------------------------- */
/* REQ-SAFE-008 / REQ-SAFE-001 : surintensité → FAULT verrouillant,
 * ACK conditionnel à la disparition de la cause                              */
/* ------------------------------------------------------------------------- */

void test_req_safe_008_overcurrent_fault_verrouillant_ack(void)
{
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;
    test_sm_init_idle(&sm);

    /* ARM + SET_IQ → RUNNING */
    mc_command_t arm = { .cmd = CMD_ARM, .param_id = 0, .value = 0.0f, .seq = 1 };
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    mc_command_t set_iq = { .cmd = CMD_SET_IQ, .param_id = 0, .value = 1.0f, .seq = 2 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq);
    TEST_ASSERT_EQUAL(MC_STATE_RUNNING, sm.state);

    /* surintensité logique : ia = 5 A > overcurrent_a = 4 A
     * → coupure immédiate + FAULT (REQ-SAFE-008) */
    in.ia = 5.0f;
    mc_sm_update(&sm, &cfg, &in, &out);
    TEST_ASSERT_EQUAL(MC_STATE_FAULT, sm.state);
    TEST_ASSERT_EQUAL(MC_FAULT_OVERCURRENT, sm.last_fault);
    TEST_ASSERT_FALSE(out.output_enable);
    TEST_ASSERT_FALSE(sm.output_enabled);

    /* REQ-SAFE-001 : en FAULT, toute commande ARM est rejetée (verrouillant) */
    in.ia = 0.0f;
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    TEST_ASSERT_EQUAL(MC_STATE_FAULT, sm.state);
    TEST_ASSERT_EQUAL(CMD_RESULT_REJECTED, sm.last_cmd_result);
    TEST_ASSERT_FALSE(out.output_enable);

    /* ACK avec la cause ENCORE PRÉSENTE (courant toujours 5 A) → refusé */
    in.ia = 5.0f;
    mc_command_t ack = { .cmd = CMD_ACK, .param_id = 0, .value = 0.0f, .seq = 3 };
    test_step_cmd(&sm, &cfg, &in, &out, &ack);
    TEST_ASSERT_EQUAL(CMD_RESULT_ACK_REFUSED, sm.last_cmd_result);
    TEST_ASSERT_EQUAL(MC_STATE_FAULT, sm.state);

    /* ACK avec la cause DISPARUE (courant retombé à 0) → IDLE */
    in.ia = 0.0f;
    test_step_cmd(&sm, &cfg, &in, &out, &ack);
    TEST_ASSERT_EQUAL(CMD_RESULT_OK, sm.last_cmd_result);
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);
    TEST_ASSERT_EQUAL(MC_FAULT_NONE, sm.last_fault);
}

/* ------------------------------------------------------------------------- */
/* REQ-SAFE-002 : perte capteurs                                              */
/* ------------------------------------------------------------------------- */

void test_req_safe_002_perte_capteurs_fault(void)
{
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;
    test_sm_init_idle(&sm);

    /* ARM + SET_IQ → RUNNING (les capteurs ont été vus OK : sensors_ever_ok) */
    mc_command_t arm = { .cmd = CMD_ARM, .param_id = 0, .value = 0.0f, .seq = 1 };
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    mc_command_t set_iq = { .cmd = CMD_SET_IQ, .param_id = 0, .value = 1.0f, .seq = 2 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq);
    TEST_ASSERT_EQUAL(MC_STATE_RUNNING, sm.state);
    TEST_ASSERT_TRUE(out.output_enable);

    /* perte capteurs : tensions à zéro DÈS la première itération en défaut
     * (≤ 1 période FOC), sans attendre le FAULT */
    in.sensors_ok = false;
    mc_sm_update(&sm, &cfg, &in, &out);
    TEST_ASSERT_FALSE(out.output_enable);
    TEST_ASSERT_FALSE(sm.output_enabled);
    TEST_ASSERT_EQUAL(MC_STATE_RUNNING, sm.state); /* pas encore FAULT */

    /* la perte doit persister sensor_loss_fault_ms/foc_period = 10 itérations
     * → FAULT à la 10ème itération consécutive (10 × 10 ms = 100 ms) */
    for (int i = 2; i <= 9; i++) {
        mc_sm_update(&sm, &cfg, &in, &out);
        TEST_ASSERT_EQUAL(MC_STATE_RUNNING, sm.state);
        TEST_ASSERT_FALSE(out.output_enable);
    }
    mc_sm_update(&sm, &cfg, &in, &out); /* 10ème itération */
    TEST_ASSERT_EQUAL(MC_STATE_FAULT, sm.state);
    TEST_ASSERT_EQUAL(MC_FAULT_SENSOR_LOSS, sm.last_fault);
    TEST_ASSERT_FALSE(out.output_enable);
}

void test_req_safe_002_pas_de_fault_avant_premiere_reception(void)
{
    /* Au boot sans simulateur, l'absence de trames n'est pas une « perte » :
     * pas de FAULT intempestif tant que les capteurs n'ont jamais été vus. */
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;
    test_sm_init_idle(&sm);

    in.sensors_ok = false;
    for (int i = 0; i < 20; i++) {
        mc_sm_update(&sm, &cfg, &in, &out);
    }
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);
    TEST_ASSERT_EQUAL(0u, sm.fault_count);
    TEST_ASSERT_EQUAL(0u, sm.consecutive_sensor_errors);
    TEST_ASSERT_FALSE(out.output_enable);
}

/* ------------------------------------------------------------------------- */
/* REQ-SAFE-004 : deadman                                                     */
/* ------------------------------------------------------------------------- */

void test_req_safe_004_deadman_rampe_puis_idle(void)
{
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;
    test_sm_init_idle(&sm);

    /* ARM + SET_IQ 1.0 → RUNNING */
    mc_command_t arm = { .cmd = CMD_ARM, .param_id = 0, .value = 0.0f, .seq = 1 };
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    mc_command_t set_iq = { .cmd = CMD_SET_IQ, .param_id = 0, .value = 1.0f, .seq = 2 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq);
    TEST_ASSERT_EQUAL(MC_STATE_RUNNING, sm.state);
    TEST_ASSERT_EQUAL_FLOAT(1.0f, cfg.iq_reference);

    /* 49 itérations sans commande : 49 × 10 ms = 490 ms < 500 ms → rien */
    for (int i = 0; i < 49; i++) {
        mc_sm_update(&sm, &cfg, &in, &out);
        TEST_ASSERT_EQUAL(MC_STATE_RUNNING, sm.state);
        TEST_ASSERT_FALSE(sm.ramping);
        TEST_ASSERT_FALSE(sm.deadman_triggered);
    }

    /* 50ème itération sans commande : 500 ms ≥ deadman_timeout_ms
     * → deadman déclenché, rampe à zéro, consigne cfg annulée */
    mc_sm_update(&sm, &cfg, &in, &out);
    TEST_ASSERT_TRUE(sm.deadman_triggered);
    TEST_ASSERT_TRUE(sm.ramping);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, cfg.iq_reference);
    /* 1ère itération de rampe : progress = 1/5 → iq_ref_eff = 0.8 */
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.8f, out.iq_ref);

    /* la rampe décroît sur stop_ramp_ms/foc_period = 5 itérations puis IDLE */
    const float attendu[] = { 0.6f, 0.4f, 0.2f, 0.0f };
    for (int i = 0; i < 4; i++) {
        mc_sm_update(&sm, &cfg, &in, &out);
        TEST_ASSERT_FLOAT_WITHIN(TOL, attendu[i], out.iq_ref);
    }
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);
    TEST_ASSERT_FALSE(sm.ramping);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, out.iq_ref);
    TEST_ASSERT_FALSE(out.output_enable);

    /* REQ-SAFE-004 : le moteur ne repart pas tout seul — il faut ARM+SET_IQ */
    mc_sm_update(&sm, &cfg, &in, &out);
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, out.iq_ref);
}

/* ------------------------------------------------------------------------- */
/* REQ-SAFE-004 / REQ-FONC-006 : rampe sur commande STOP                      */
/* ------------------------------------------------------------------------- */

void test_req_safe_004_stop_rampe_puis_idle(void)
{
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;
    test_sm_init_idle(&sm);

    mc_command_t arm = { .cmd = CMD_ARM, .param_id = 0, .value = 0.0f, .seq = 1 };
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    mc_command_t set_iq = { .cmd = CMD_SET_IQ, .param_id = 0, .value = 1.0f, .seq = 2 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq);
    TEST_ASSERT_EQUAL(MC_STATE_RUNNING, sm.state);

    /* STOP → rampe démarrée, consigne cfg annulée dès le début */
    mc_command_t stop = { .cmd = CMD_STOP, .param_id = 0, .value = 0.0f, .seq = 3 };
    test_step_cmd(&sm, &cfg, &in, &out, &stop);
    TEST_ASSERT_TRUE(sm.ramping);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, cfg.iq_reference);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.8f, out.iq_ref);

    /* SET_IQ pendant la rampe → refusé (l'opérateur reprend la main après) */
    mc_command_t set_iq2 = { .cmd = CMD_SET_IQ, .param_id = 0, .value = 1.0f, .seq = 4 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq2);
    TEST_ASSERT_EQUAL(CMD_RESULT_REJECTED, sm.last_cmd_result);
    TEST_ASSERT_TRUE(sm.ramping);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.6f, out.iq_ref);

    /* fin de rampe (5 itérations au total) → IDLE, iq_ref_eff = 0 */
    const float attendu[] = { 0.4f, 0.2f, 0.0f };
    for (int i = 0; i < 3; i++) {
        mc_sm_update(&sm, &cfg, &in, &out);
        TEST_ASSERT_FLOAT_WITHIN(TOL, attendu[i], out.iq_ref);
    }
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);
    TEST_ASSERT_FALSE(sm.ramping);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, out.iq_ref);
    TEST_ASSERT_FALSE(out.output_enable);
}

/* ------------------------------------------------------------------------- */
/* REQ-SAFE-009 : watchdog temporel de la boucle FOC                          */
/* ------------------------------------------------------------------------- */

void test_req_safe_009_watchdog_temporel(void)
{
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;
    mc_sm_init(&sm);
    mc_sm_self_test_done(&sm, true);

    /* premier appel : initialise, retourne false */
    TEST_ASSERT_FALSE(mc_sm_watchdog_check(&sm, 0, 10));

    /* boucle qui tourne : l'itération avance en même temps que now
     * → jamais de détection */
    mc_sm_update(&sm, &cfg, &in, &out); /* iteration = 1 */
    TEST_ASSERT_FALSE(mc_sm_watchdog_check(&sm, 10, 10));
    mc_sm_update(&sm, &cfg, &in, &out); /* iteration = 2 */
    TEST_ASSERT_FALSE(mc_sm_watchdog_check(&sm, 20, 10));

    /* gel : itération figée alors que now avance
     * → détection dès que le délai dépasse 2 × period_ms = 20 ms */
    TEST_ASSERT_FALSE(mc_sm_watchdog_check(&sm, 25, 10));  /* 5 ms écoulées */
    TEST_ASSERT_FALSE(mc_sm_watchdog_check(&sm, 39, 10)); /* 19 ms écoulées */
    TEST_ASSERT_TRUE(mc_sm_watchdog_check(&sm, 40, 10));  /* 20 ms : gel avéré */
    TEST_ASSERT_TRUE(mc_sm_watchdog_check(&sm, 100, 10)); /* persiste */

    /* reprise de la boucle : l'itération avance → plus de détection */
    mc_sm_update(&sm, &cfg, &in, &out); /* iteration = 3 */
    TEST_ASSERT_FALSE(mc_sm_watchdog_check(&sm, 110, 10));
}

/* ------------------------------------------------------------------------- */
/* REQ-SAFE-007 : alerte dérive d'angle en RUNNING                            */
/* ------------------------------------------------------------------------- */

void test_req_safe_007_alerte_derive_angle(void)
{
    mc_sm_t sm;
    app_config_t cfg = test_nominal_cfg();
    mc_sm_input_t in = test_base_input();
    mc_sm_output_t out;
    test_sm_init_idle(&sm);

    mc_command_t arm = { .cmd = CMD_ARM, .param_id = 0, .value = 0.0f, .seq = 1 };
    test_step_cmd(&sm, &cfg, &in, &out, &arm);
    TEST_ASSERT_EQUAL(MC_STATE_ARMED, sm.state);

    /* RUNNING avec Id mesuré non nul à consigne Id=0 :
     * id_meas=0.5, iq_meas=1.0 → dérive = atan2(0.5, 1) ≈ 0.46 rad
     * > angle_drift_warn_rad = 0.3 → alerte */
    in.id_meas = 0.5f;
    in.iq_meas = 1.0f;
    mc_command_t set_iq = { .cmd = CMD_SET_IQ, .param_id = 0, .value = 1.0f, .seq = 2 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq);
    TEST_ASSERT_EQUAL(MC_STATE_RUNNING, sm.state);
    TEST_ASSERT_TRUE(sm.angle_drift_alert);
    TEST_ASSERT_TRUE(out.angle_drift_alert);
    TEST_ASSERT_FLOAT_WITHIN(TOL, atan2f(0.5f, 1.0f), out.angle_drift_est_rad);

    /* Comportement documenté (safety_manager.c étape 7) : l'alerte est
     * MÉMORISÉE pendant toute la phase RUNNING et l'estimation conserve le
     * MAX de la phase — une dérive repérée n'est pas manquée quand le
     * régulateur ramène ensuite le Id mesuré à zéro dans son propre repère. */
    in.id_meas = 0.1f; /* atan2(0.1, 1) ≈ 0.0997 < 0.3 : sous le seuil */
    mc_sm_update(&sm, &cfg, &in, &out);
    TEST_ASSERT_TRUE(out.angle_drift_alert); /* mémorisée */
    TEST_ASSERT_FLOAT_WITHIN(TOL, atan2f(0.5f, 1.0f), out.angle_drift_est_rad);

    /* effacée en quittant RUNNING (SET_IQ 0 → IDLE) */
    mc_command_t set_iq0 = { .cmd = CMD_SET_IQ, .param_id = 0, .value = 0.0f, .seq = 3 };
    test_step_cmd(&sm, &cfg, &in, &out, &set_iq0);
    TEST_ASSERT_EQUAL(MC_STATE_IDLE, sm.state);
    TEST_ASSERT_FALSE(out.angle_drift_alert);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, out.angle_drift_est_rad);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_h_205_theta_electric_cas_connu);
    RUN_TEST(test_h_205_theta_electric_offset_negatif);
    RUN_TEST(test_h_205_theta_electric_wrap_dans_0_2pi);
    RUN_TEST(test_h_205_estimation_derive_angle);
    RUN_TEST(test_req_safe_010_self_test_passe);
    RUN_TEST(test_req_safe_010_self_test_echec_verrouille_fault);
    RUN_TEST(test_req_safe_010_aucune_tension_hors_armed_running);
    RUN_TEST(test_h_206_transitions_nominales);
    RUN_TEST(test_h_206_req_safe_003_set_iq_clampe);
    RUN_TEST(test_req_safe_006_arm_refuse_omega_eleve);
    RUN_TEST(test_req_safe_008_overcurrent_fault_verrouillant_ack);
    RUN_TEST(test_req_safe_002_perte_capteurs_fault);
    RUN_TEST(test_req_safe_002_pas_de_fault_avant_premiere_reception);
    RUN_TEST(test_req_safe_004_deadman_rampe_puis_idle);
    RUN_TEST(test_req_safe_004_stop_rampe_puis_idle);
    RUN_TEST(test_req_safe_009_watchdog_temporel);
    RUN_TEST(test_req_safe_007_alerte_derive_angle);
    return UNITY_END();
}
