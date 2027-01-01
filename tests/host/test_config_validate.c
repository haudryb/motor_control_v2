/* test_config_validate.c — TEST-H-204 / REQ-SAFE-005 : validation de
 * configuration côté firmware (schéma, chaud/froid, bornes statiques et
 * dynamiques, cohérence inter-paramètres, application ATOMIQUE).
 *
 * Traçabilité : TEST-H-204 (spec §5.1), REQ-SAFE-005, REQ-SAFE-003,
 * REQ-FONC-002 (backend HAL). Table source : shared/config_params.h
 * (GÉNÉRÉE depuis shared/config_params.py — ne pas éditer).
 *
 * NOTE de traçabilité (écart mission vs table générée) : la mission
 * attendait des rejets « OUT_OF_BOUNDS »/« NONE » pour PARAM_RECV_TIMEOUT_MS
 * (borne dynamique foc_period) et PARAM_MOTOR_R (borne positive). Or la
 * table générée classe ces deux paramètres en PARAM_CLASS_COLD, et
 * config_validate_value() — comme son mirror Python
 * (simulator/core/config_validator.py::validate_hot_batch) — rejette un
 * paramètre froid AVANT toute vérification de bornes, conformément à la
 * spec §2.4 (« paramètre froid modifié à chaud → rejeté »). Les tests
 * ci-dessous assertent donc CONFIG_REASON_COLD_PARAM pour ces paramètres,
 * qui est le comportement spec-compliant. Conséquence : les kinds de
 * borne PARAM_BOUND_FOC_PERIOD et PARAM_BOUND_POSITIVE ne sont pas
 * atteignables via config_validate_value() (tous les paramètres qui les
 * portent sont froids) — voir rapport de test.
 */

#include "unity.h"
#include "test_common.h"
#include "app_config.h"
#include "config_validate.h"
#include "config_params.h"
#include "protocol.h"

#define TOL 1e-5f

void setUp(void) {}
void tearDown(void) {}

/* ------------------------------------------------------------------------- */
/* REQ-FONC-002 : sélection du backend HAL                                    */
/* ------------------------------------------------------------------------- */

void test_req_fonc_002_backend_from_string(void)
{
    TEST_ASSERT_EQUAL(APP_BACKEND_UDP, app_backend_from_string("udp"));
    TEST_ASSERT_EQUAL(APP_BACKEND_REAL, app_backend_from_string("real"));
    TEST_ASSERT_EQUAL(APP_BACKEND_UNKNOWN, app_backend_from_string("foo"));
    TEST_ASSERT_EQUAL(APP_BACKEND_UNKNOWN, app_backend_from_string(""));
    TEST_ASSERT_EQUAL(APP_BACKEND_UNKNOWN, app_backend_from_string(NULL));
}

void test_req_fonc_002_backend_to_string_roundtrip(void)
{
    TEST_ASSERT_EQUAL_STRING("udp", app_backend_to_string(APP_BACKEND_UDP));
    TEST_ASSERT_EQUAL_STRING("real", app_backend_to_string(APP_BACKEND_REAL));
    TEST_ASSERT_EQUAL(APP_BACKEND_UDP,
                      app_backend_from_string(app_backend_to_string(APP_BACKEND_UDP)));
    TEST_ASSERT_EQUAL(APP_BACKEND_REAL,
                      app_backend_from_string(app_backend_to_string(APP_BACKEND_REAL)));
}

/* ------------------------------------------------------------------------- */
/* config_find_spec                                                           */
/* ------------------------------------------------------------------------- */

void test_h_204_find_spec_connu_et_inconnu(void)
{
    const config_param_spec_t *spec = config_find_spec(PARAM_IQ_REFERENCE);
    TEST_ASSERT_NOT_NULL(spec);
    TEST_ASSERT_EQUAL(PARAM_IQ_REFERENCE, spec->id);
    TEST_ASSERT_EQUAL_STRING("control.Iq_reference", spec->name);
    TEST_ASSERT_NULL(config_find_spec(99));
}

/* ------------------------------------------------------------------------- */
/* TEST-H-204 / REQ-SAFE-005 : config_validate_value                          */
/* ------------------------------------------------------------------------- */

void test_h_204_req_safe_005_param_inconnu(void)
{
    app_config_t cfg = test_nominal_cfg();
    TEST_ASSERT_EQUAL(CONFIG_REASON_UNKNOWN_PARAM,
                      config_validate_value(&cfg, 99, 1.0f));
}

void test_h_204_req_safe_005_param_froid_rejete(void)
{
    app_config_t cfg = test_nominal_cfg();
    /* spec §2.4 : « paramètre froid, redémarrage requis » */
    TEST_ASSERT_EQUAL(CONFIG_REASON_COLD_PARAM,
                      config_validate_value(&cfg, PARAM_FOC_PERIOD_MS, 30.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_COLD_PARAM,
                      config_validate_value(&cfg, PARAM_DEADMAN_TIMEOUT_MS, 600.0f));
    /* PARAM_RECV_TIMEOUT_MS est FROID dans la table générée : le rejet
     * « froid »prime sur la borne dynamique foc_period (spec §2.4). */
    TEST_ASSERT_EQUAL(CONFIG_REASON_COLD_PARAM,
                      config_validate_value(&cfg, PARAM_RECV_TIMEOUT_MS, 9.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_COLD_PARAM,
                      config_validate_value(&cfg, PARAM_RECV_TIMEOUT_MS, 10.0f));
    /* PARAM_MOTOR_R est FROID (et cible simulateur) : idem. */
    TEST_ASSERT_EQUAL(CONFIG_REASON_COLD_PARAM,
                      config_validate_value(&cfg, PARAM_MOTOR_R, 0.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_COLD_PARAM,
                      config_validate_value(&cfg, PARAM_MOTOR_R, -1.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_COLD_PARAM,
                      config_validate_value(&cfg, PARAM_MOTOR_R, 7.0f));
}

void test_h_204_req_safe_005_param_simulateur_rejete(void)
{
    app_config_t cfg = test_nominal_cfg();
    /* chaud mais cible SIMULATEUR → non applicable au firmware */
    TEST_ASSERT_EQUAL(CONFIG_REASON_INVALID_TARGET,
                      config_validate_value(&cfg, PARAM_PHYSICS_DT, 11.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_INVALID_TARGET,
                      config_validate_value(&cfg, PARAM_PHYSICS_DT, 1e-4f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_INVALID_TARGET,
                      config_validate_value(&cfg, PARAM_LOAD_TORQUE, 1.0f));
}

void test_h_204_req_safe_005_horsbornes_statique(void)
{
    app_config_t cfg = test_nominal_cfg();
    /* PARAM_IQ_REFERENCE : borne dynamique ABS_IQ_REF = ±2 A (REQ-SAFE-003) */
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_IQ_REFERENCE, 10.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_IQ_REFERENCE, -2.5f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_IQ_REFERENCE, 2.0001f));
    /* bornes statiques : PARAM_PI_Q_KP ∈ [0, 500] */
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_PI_Q_KP, 600.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_PI_Q_KP, -1.0f));
    /* PARAM_STOP_RAMP_MS ∈ [0, 2000] */
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_STOP_RAMP_MS, 3000.0f));
    /* PARAM_SENSOR_OFFSET_ELEC ∈ [-2π, 2π] */
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_SENSOR_OFFSET_ELEC, 7.0f));
}

void test_h_204_req_safe_005_dans_les_bornes(void)
{
    app_config_t cfg = test_nominal_cfg();
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_IQ_REFERENCE, 1.5f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_IQ_REFERENCE, 2.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_IQ_REFERENCE, -2.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_IQ_REFERENCE, 0.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_PI_Q_KP, 2.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_PI_Q_KP, 500.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_STOP_RAMP_MS, 100.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_SENSOR_OFFSET_ELEC, 1.0f));
}

/* REQ-SAFE-003 : borne DYNAMIQUE liée à ABS_VMAX (compilée), atteinte via
 * les paramètres chauds firmware PI_D_VMAX / PI_Q_VMAX. */
void test_h_204_req_safe_005_borne_dynamique_abs_vmax(void)
{
    app_config_t cfg = test_nominal_cfg();
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_PI_Q_VMAX, 25.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_PI_Q_VMAX, 24.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_PI_Q_VMAX, 0.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_PI_Q_VMAX, -1.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_PI_D_VMAX, 100.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_PI_D_VMAX, 12.0f));
}

/* REQ-SAFE-003 : borne DYNAMIQUE liée à ABS_IQ_REF via ID_REFERENCE. */
void test_h_204_req_safe_005_borne_dynamique_abs_iq(void)
{
    app_config_t cfg = test_nominal_cfg();
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS,
                      config_validate_value(&cfg, PARAM_ID_REFERENCE, 3.0f));
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_value(&cfg, PARAM_ID_REFERENCE, -1.0f));
}

/* ------------------------------------------------------------------------- */
/* TEST-H-204 / REQ-SAFE-005 : config_validate_coherence                      */
/* ------------------------------------------------------------------------- */

void test_h_204_req_safe_005_coherence_nominale(void)
{
    app_config_t cfg = test_nominal_cfg();
    char err[128];
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_coherence(&cfg, err, sizeof(err)));
}

void test_h_204_req_safe_005_coherence_recv_timeout(void)
{
    app_config_t cfg = test_nominal_cfg();
    char err[128];
    /* recv_timeout_ms >= foc_period_ms → incohérent */
    cfg.recv_timeout_ms = 10;
    TEST_ASSERT_EQUAL(CONFIG_REASON_COHERENCE,
                      config_validate_coherence(&cfg, err, sizeof(err)));
    cfg.recv_timeout_ms = 25;
    TEST_ASSERT_EQUAL(CONFIG_REASON_COHERENCE,
                      config_validate_coherence(&cfg, err, sizeof(err)));
    /* juste en dessous : cohérent */
    cfg.recv_timeout_ms = 9;
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_coherence(&cfg, err, sizeof(err)));
}

void test_h_204_req_safe_005_coherence_deadman_et_sensor_loss(void)
{
    app_config_t cfg = test_nominal_cfg();
    char err[128];
    /* deadman_timeout_ms < foc_period_ms → incohérent */
    cfg.deadman_timeout_ms = 5;
    TEST_ASSERT_EQUAL(CONFIG_REASON_COHERENCE,
                      config_validate_coherence(&cfg, err, sizeof(err)));
    /* sensor_loss_fault_ms < foc_period_ms → incohérent */
    cfg = test_nominal_cfg();
    cfg.sensor_loss_fault_ms = 5;
    TEST_ASSERT_EQUAL(CONFIG_REASON_COHERENCE,
                      config_validate_coherence(&cfg, err, sizeof(err)));
    /* bornes exactes acceptées (>=) */
    cfg = test_nominal_cfg();
    cfg.deadman_timeout_ms = 10;
    cfg.sensor_loss_fault_ms = 10;
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE,
                      config_validate_coherence(&cfg, err, sizeof(err)));
}

/* ------------------------------------------------------------------------- */
/* TEST-H-204 / REQ-SAFE-005 : atomicité de config_apply_batch                */
/* ------------------------------------------------------------------------- */

void test_h_204_req_safe_005_batch_atomique_rejet(void)
{
    app_config_t cfg = test_nominal_cfg();
    config_batch_t batch;
    uint8_t reasons[CONFIG_BATCH_MAX];
    int applied = -1;

    /* 1ère entrée invalide (10 A > ABS_IQ_REF_MAX), 2ème valide :
     * → 1 rejet, RIEN n'est appliqué (atomicité). */
    batch.count = 2;
    batch.entries[0].param_id = PARAM_IQ_REFERENCE;
    batch.entries[0].value = 10.0f;
    batch.entries[1].param_id = PARAM_PI_Q_KP;
    batch.entries[1].value = 2.0f;

    int rejects = config_apply_batch(&cfg, &batch, reasons, &applied);
    TEST_ASSERT_EQUAL(1, rejects);
    TEST_ASSERT_EQUAL(0, applied);
    TEST_ASSERT_EQUAL(CONFIG_REASON_OUT_OF_BOUNDS, reasons[0]);
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE, reasons[1]);
    /* cfg INCHANGÉ */
    TEST_ASSERT_EQUAL_FLOAT(0.0f, cfg.iq_reference);
    TEST_ASSERT_EQUAL_FLOAT(1.0f, cfg.pi_q.Kp);
}

void test_h_204_req_safe_005_batch_valide_applique(void)
{
    app_config_t cfg = test_nominal_cfg();
    config_batch_t batch;
    uint8_t reasons[CONFIG_BATCH_MAX];
    int applied = -1;

    batch.count = 2;
    batch.entries[0].param_id = PARAM_IQ_REFERENCE;
    batch.entries[0].value = 1.5f;
    batch.entries[1].param_id = PARAM_PI_Q_KP;
    batch.entries[1].value = 2.0f;

    int rejects = config_apply_batch(&cfg, &batch, reasons, &applied);
    TEST_ASSERT_EQUAL(0, rejects);
    TEST_ASSERT_EQUAL(2, applied);
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE, reasons[0]);
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE, reasons[1]);
    TEST_ASSERT_EQUAL_FLOAT(1.5f, cfg.iq_reference);
    TEST_ASSERT_EQUAL_FLOAT(2.0f, cfg.pi_q.Kp);
    /* le reste de la config est inchangé */
    TEST_ASSERT_EQUAL_FLOAT(140.0f, cfg.pi_q.Ki);
    TEST_ASSERT_EQUAL(10, cfg.foc_period_ms);
}

void test_h_204_req_safe_005_batch_param_froid_rejete(void)
{
    app_config_t cfg = test_nominal_cfg();
    config_batch_t batch;
    uint8_t reasons[CONFIG_BATCH_MAX];
    int applied = -1;

    /* batch contenant un paramètre froid → rejet, rien appliqué */
    batch.count = 2;
    batch.entries[0].param_id = PARAM_PI_Q_KP;
    batch.entries[0].value = 2.0f;
    batch.entries[1].param_id = PARAM_FOC_PERIOD_MS;
    batch.entries[1].value = 20.0f;

    int rejects = config_apply_batch(&cfg, &batch, reasons, &applied);
    TEST_ASSERT_EQUAL(1, rejects);
    TEST_ASSERT_EQUAL(0, applied);
    TEST_ASSERT_EQUAL(CONFIG_REASON_NONE, reasons[0]);
    TEST_ASSERT_EQUAL(CONFIG_REASON_COLD_PARAM, reasons[1]);
    TEST_ASSERT_EQUAL_FLOAT(1.0f, cfg.pi_q.Kp);
    TEST_ASSERT_EQUAL(10, cfg.foc_period_ms);
}

void test_h_204_req_safe_005_batch_vide_invalide(void)
{
    app_config_t cfg = test_nominal_cfg();
    config_batch_t batch;
    uint8_t reasons[CONFIG_BATCH_MAX];
    int applied = -1;

    batch.count = 0;
    int rejects = config_apply_batch(&cfg, &batch, reasons, &applied);
    TEST_ASSERT_EQUAL(1, rejects);
    TEST_ASSERT_EQUAL(0, applied);
    TEST_ASSERT_EQUAL(CONFIG_REASON_INVALID, reasons[0]);
}

/* ------------------------------------------------------------------------- */
/* TEST-H-204 : roundtrip config_get_value / config_set_value pour chaque
 * paramètre firmware de la table générée (cible != SIMULATEUR, hors ENUM). */
/* ------------------------------------------------------------------------- */

void test_h_204_get_set_roundtrip_params_firmware(void)
{
    app_config_t cfg = test_nominal_cfg();

    /* valeurs nominales de référence */
    float nominal[CONFIG_PARAM_COUNT];
    bool in_scope[CONFIG_PARAM_COUNT];
    int count = 0;
    for (int i = 0; i < CONFIG_PARAM_COUNT; i++) {
        const config_param_spec_t *s = &config_param_table[i];
        in_scope[i] = (s->target != PARAM_TARGET_SIMULATOR) &&
                      (s->ptype != PARAM_TYPE_ENUM);
        nominal[i] = config_get_value(&cfg, s->id);
        if (in_scope[i]) count++;
    }
    TEST_ASSERT_GREATER_THAN_INT(10, count);

    for (int i = 0; i < CONFIG_PARAM_COUNT; i++) {
        if (!in_scope[i]) continue;
        uint8_t id = config_param_table[i].id;
        float sentinel = nominal[i] + 1.0f;

        config_set_value(&cfg, id, sentinel);
        TEST_ASSERT_EQUAL_FLOAT_MESSAGE(sentinel, config_get_value(&cfg, id),
                                        config_param_table[i].name);

        /* aucun autre paramètre ne doit avoir bougé (pas d'aliasing) */
        for (int j = 0; j < CONFIG_PARAM_COUNT; j++) {
            if (!in_scope[j] || j == i) continue;
            TEST_ASSERT_EQUAL_FLOAT_MESSAGE(nominal[j],
                                            config_get_value(&cfg, config_param_table[j].id),
                                            config_param_table[j].name);
        }

        /* restauration */
        config_set_value(&cfg, id, nominal[i]);
        TEST_ASSERT_EQUAL_FLOAT_MESSAGE(nominal[i], config_get_value(&cfg, id),
                                        config_param_table[i].name);
    }
}

/* Les paramètres moteur (cible simulateur dans la table) sont néanmoins
 * PORTÉS par app_config_t : config_get_value/config_set_value les gèrent.
 * On vérifie leur roundtrip séparément. */
void test_h_204_get_set_roundtrip_params_moteur(void)
{
    app_config_t cfg = test_nominal_cfg();
    const uint8_t ids[] = {
        PARAM_MOTOR_R, PARAM_MOTOR_L, PARAM_MOTOR_PHI_M,
        PARAM_MOTOR_J, PARAM_MOTOR_B,
    };
    for (unsigned i = 0; i < sizeof(ids) / sizeof(ids[0]); i++) {
        float v0 = config_get_value(&cfg, ids[i]);
        config_set_value(&cfg, ids[i], v0 + 1.0f);
        TEST_ASSERT_EQUAL_FLOAT(v0 + 1.0f, config_get_value(&cfg, ids[i]));
        config_set_value(&cfg, ids[i], v0);
        TEST_ASSERT_EQUAL_FLOAT(v0, config_get_value(&cfg, ids[i]));
    }
    /* paramètre non porté par le firmware : get retourne 0, set ignore */
    TEST_ASSERT_EQUAL_FLOAT(0.0f, config_get_value(&cfg, PARAM_PHYSICS_DT));
    config_set_value(&cfg, PARAM_PHYSICS_DT, 1e-4f);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, config_get_value(&cfg, PARAM_PHYSICS_DT));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_req_fonc_002_backend_from_string);
    RUN_TEST(test_req_fonc_002_backend_to_string_roundtrip);
    RUN_TEST(test_h_204_find_spec_connu_et_inconnu);
    RUN_TEST(test_h_204_req_safe_005_param_inconnu);
    RUN_TEST(test_h_204_req_safe_005_param_froid_rejete);
    RUN_TEST(test_h_204_req_safe_005_param_simulateur_rejete);
    RUN_TEST(test_h_204_req_safe_005_horsbornes_statique);
    RUN_TEST(test_h_204_req_safe_005_dans_les_bornes);
    RUN_TEST(test_h_204_req_safe_005_borne_dynamique_abs_vmax);
    RUN_TEST(test_h_204_req_safe_005_borne_dynamique_abs_iq);
    RUN_TEST(test_h_204_req_safe_005_coherence_nominale);
    RUN_TEST(test_h_204_req_safe_005_coherence_recv_timeout);
    RUN_TEST(test_h_204_req_safe_005_coherence_deadman_et_sensor_loss);
    RUN_TEST(test_h_204_req_safe_005_batch_atomique_rejet);
    RUN_TEST(test_h_204_req_safe_005_batch_valide_applique);
    RUN_TEST(test_h_204_req_safe_005_batch_param_froid_rejete);
    RUN_TEST(test_h_204_req_safe_005_batch_vide_invalide);
    RUN_TEST(test_h_204_get_set_roundtrip_params_firmware);
    RUN_TEST(test_h_204_get_set_roundtrip_params_moteur);
    return UNITY_END();
}
