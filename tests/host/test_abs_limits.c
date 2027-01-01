/* test_abs_limits.c — TEST-H-202 / TEST-H-203 / REQ-SAFE-003 :
 * limites absolues COMPILÉES (safety_limits.h), supérieures à toute
 * configuration (règle §0.3 du SPEC-MASTER).
 *
 * Les fonctions de clamp sont des static inline PURS : elles ne dépendent
 * d'AUCUNE config (aucun paramètre app_config_t en entrée). Les tests
 * ci-dessous le vérifient avec des valeurs extrêmes : aucune config ne
 * peut contourner ces bornes.
 */

#include "unity.h"
#include "safety_limits.h"
#include <float.h>

#define TOL 1e-5f

void setUp(void) {}
void tearDown(void) {}

/* REQ-SAFE-003 : les valeurs absolues compilées sont celles de la spec. */
void test_req_safe_003_valeurs_abs_compilees(void)
{
    TEST_ASSERT_EQUAL_FLOAT(2.0f, ABS_IQ_REF_MAX);
    TEST_ASSERT_EQUAL_FLOAT(24.0f, ABS_VMAX);
    TEST_ASSERT_EQUAL_FLOAT(314.0f, ABS_OMEGA_MAX);
}

/* TEST-H-202 / REQ-SAFE-003 : consigne Iq clampée à ±ABS_IQ_REF_MAX. */
void test_h_202_req_safe_003_iq_clamp(void)
{
    TEST_ASSERT_EQUAL_FLOAT(2.0f, safety_clamp_iq_ref(10.0f));
    TEST_ASSERT_EQUAL_FLOAT(-2.0f, safety_clamp_iq_ref(-10.0f));
    TEST_ASSERT_EQUAL_FLOAT(2.0f, safety_clamp_iq_ref(2.0f));
    TEST_ASSERT_EQUAL_FLOAT(-2.0f, safety_clamp_iq_ref(-2.0f));
    /* dans les bornes : inchangé */
    TEST_ASSERT_EQUAL_FLOAT(1.5f, safety_clamp_iq_ref(1.5f));
    TEST_ASSERT_EQUAL_FLOAT(0.0f, safety_clamp_iq_ref(0.0f));
    TEST_ASSERT_EQUAL_FLOAT(-0.75f, safety_clamp_iq_ref(-0.75f));
}

/* TEST-H-202 / REQ-SAFE-003 : consigne Id clampée à ±ABS_IQ_REF_MAX. */
void test_h_202_req_safe_003_id_clamp(void)
{
    TEST_ASSERT_EQUAL_FLOAT(2.0f, safety_clamp_id_ref(10.0f));
    TEST_ASSERT_EQUAL_FLOAT(-2.0f, safety_clamp_id_ref(-10.0f));
    TEST_ASSERT_EQUAL_FLOAT(0.3f, safety_clamp_id_ref(0.3f));
}

/* TEST-H-203 / REQ-SAFE-003 : tensions clampées à ±ABS_VMAX. */
void test_h_203_req_safe_003_tension_clamp(void)
{
    TEST_ASSERT_EQUAL_FLOAT(24.0f, safety_clamp_voltage(100.0f));
    TEST_ASSERT_EQUAL_FLOAT(-24.0f, safety_clamp_voltage(-100.0f));
    TEST_ASSERT_EQUAL_FLOAT(24.0f, safety_clamp_voltage(24.0f));
    TEST_ASSERT_EQUAL_FLOAT(-24.0f, safety_clamp_voltage(-24.0f));
    TEST_ASSERT_EQUAL_FLOAT(12.0f, safety_clamp_voltage(12.0f));
}

/* REQ-SAFE-003 : vitesse clampée à ±ABS_OMEGA_MAX. */
void test_req_safe_003_omega_clamp(void)
{
    TEST_ASSERT_EQUAL_FLOAT(314.0f, safety_clamp_omega(1000.0f));
    TEST_ASSERT_EQUAL_FLOAT(-314.0f, safety_clamp_omega(-1000.0f));
    TEST_ASSERT_EQUAL_FLOAT(100.0f, safety_clamp_omega(100.0f));
}

/* REQ-SAFE-003 / règle §0.3 : AUCUNE config ne peut contourner les bornes.
 * Les clamps ne prennent aucune config en entrée ; on les sollicite avec
 * des valeurs extrêmes (bien au-delà de toute config imaginable). */
void test_req_safe_003_aucun_contournement_par_config(void)
{
    /* valeurs extrêmes positives/négatives */
    TEST_ASSERT_EQUAL_FLOAT(ABS_IQ_REF_MAX, safety_clamp_iq_ref(1e30f));
    TEST_ASSERT_EQUAL_FLOAT(-ABS_IQ_REF_MAX, safety_clamp_iq_ref(-1e30f));
    TEST_ASSERT_EQUAL_FLOAT(ABS_IQ_REF_MAX, safety_clamp_iq_ref(FLT_MAX));
    TEST_ASSERT_EQUAL_FLOAT(-ABS_IQ_REF_MAX, safety_clamp_iq_ref(-FLT_MAX));

    TEST_ASSERT_EQUAL_FLOAT(ABS_IQ_REF_MAX, safety_clamp_id_ref(1e30f));
    TEST_ASSERT_EQUAL_FLOAT(-ABS_IQ_REF_MAX, safety_clamp_id_ref(-1e30f));

    TEST_ASSERT_EQUAL_FLOAT(ABS_VMAX, safety_clamp_voltage(1e30f));
    TEST_ASSERT_EQUAL_FLOAT(-ABS_VMAX, safety_clamp_voltage(-1e30f));
    TEST_ASSERT_EQUAL_FLOAT(ABS_VMAX, safety_clamp_voltage(FLT_MAX));
    TEST_ASSERT_EQUAL_FLOAT(-ABS_VMAX, safety_clamp_voltage(-FLT_MAX));

    TEST_ASSERT_EQUAL_FLOAT(ABS_OMEGA_MAX, safety_clamp_omega(1e30f));
    TEST_ASSERT_EQUAL_FLOAT(-ABS_OMEGA_MAX, safety_clamp_omega(-1e30f));

    /* l'infini est également borné (comparaisons IEEE) */
    TEST_ASSERT_EQUAL_FLOAT(ABS_VMAX, safety_clamp_voltage(1.0f / 0.0f));
    TEST_ASSERT_EQUAL_FLOAT(-ABS_IQ_REF_MAX, safety_clamp_iq_ref(-1.0f / 0.0f));
}

/* Clamp générique dans [lo, hi]. */
void test_req_safe_003_clampf_generique(void)
{
    TEST_ASSERT_EQUAL_FLOAT(5.0f, safety_clampf(10.0f, 0.0f, 5.0f));
    TEST_ASSERT_EQUAL_FLOAT(0.0f, safety_clampf(-10.0f, 0.0f, 5.0f));
    TEST_ASSERT_EQUAL_FLOAT(3.0f, safety_clampf(3.0f, 0.0f, 5.0f));
    TEST_ASSERT_EQUAL_FLOAT(-7.0f, safety_clampf(-7.0f, -7.0f, -7.0f));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_req_safe_003_valeurs_abs_compilees);
    RUN_TEST(test_h_202_req_safe_003_iq_clamp);
    RUN_TEST(test_h_202_req_safe_003_id_clamp);
    RUN_TEST(test_h_203_req_safe_003_tension_clamp);
    RUN_TEST(test_req_safe_003_omega_clamp);
    RUN_TEST(test_req_safe_003_aucun_contournement_par_config);
    RUN_TEST(test_req_safe_003_clampf_generique);
    return UNITY_END();
}
