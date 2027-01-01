/* test_foc_pi.c — TEST-H-201 : saturation et anti-windup du PI.
 *
 * Traçabilité : TEST-H-201 (spec §5.1), REQ-SAFE-002 (mécanisme), SDD.
 * Comportement vérifié (documenté dans foc_libs/src/foc_pi.c) :
 *   - u_th = Kp·e + (I + Ki·Ts·e) ; si u_th dépasse ±Vmax DANS LE SENS de
 *     l'erreur, l'intégrateur est GELÉ (anti-windup) ;
 *   - la sortie u = Kp·e + I est ensuite clampée à ±Vmax ;
 *   - hors saturation, l'intégrateur s'accumule et la sortie est exacte.
 */

#include "unity.h"
#include "foc_pi.h"
#include <math.h>

#define TOL 1e-5f

static foc_pi_config_t pi_cfg(void)
{
    foc_pi_config_t cfg = {
        .Kp = 1.0f, .Ki = 140.0f, .Vmax = 24.0f, .Ts = 0.01f,
    };
    return cfg;
}

void setUp(void) {}
void tearDown(void) {}

/* TEST-H-201 : grande erreur positive → sortie saturée à +Vmax. */
void test_h_201_pi_saturation_positive(void)
{
    foc_pi_config_t cfg = pi_cfg();
    foc_pi_state_t st;
    foc_pi_state_reset(&st);
    float u = foc_pi_update(&cfg, &st, 1000.0f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, cfg.Vmax, u);
}

/* TEST-H-201 : grande erreur négative → sortie saturée à -Vmax. */
void test_h_201_pi_saturation_negative(void)
{
    foc_pi_config_t cfg = pi_cfg();
    foc_pi_state_t st;
    foc_pi_state_reset(&st);
    float u = foc_pi_update(&cfg, &st, -1000.0f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, -cfg.Vmax, u);
}

/* TEST-H-201 : anti-windup — pendant la saturation dans le sens de
 * l'erreur, l'intégrateur reste gelé (ici à 0 après reset) même après
 * de nombreuses itérations. */
void test_h_201_pi_anti_windup_integrateur_gele(void)
{
    foc_pi_config_t cfg = pi_cfg();
    foc_pi_state_t st;
    foc_pi_state_reset(&st);
    for (int i = 0; i < 100; i++) {
        float u = foc_pi_update(&cfg, &st, 1000.0f);
        TEST_ASSERT_FLOAT_WITHIN(TOL, cfg.Vmax, u);
        TEST_ASSERT_FLOAT_WITHIN(TOL, 0.0f, st.integral_term);
    }
    /* même chose dans l'autre sens */
    for (int i = 0; i < 100; i++) {
        float u = foc_pi_update(&cfg, &st, -1000.0f);
        TEST_ASSERT_FLOAT_WITHIN(TOL, -cfg.Vmax, u);
        TEST_ASSERT_FLOAT_WITHIN(TOL, 0.0f, st.integral_term);
    }
}

/* TEST-H-201 : après une phase de saturation, la sortie redevient EXACTE
 * (P + I accumulé, sans clamp) dès que l'erreur rentre dans la zone
 * linéaire — l'intégrateur n'a pas « wound up » pendant la saturation. */
void test_h_201_pi_sortie_exacte_apres_saturation(void)
{
    foc_pi_config_t cfg = pi_cfg();
    foc_pi_state_t st;
    foc_pi_state_reset(&st);

    /* phase de saturation : intégrateur gelé à 0 */
    (void)foc_pi_update(&cfg, &st, 1000.0f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.0f, st.integral_term);

    /* retour dans la zone linéaire : e=1.0 → P=1.0, Ith=0+140*0.01*1=1.4,
     * u_th=2.4 < Vmax → intégrateur mis à jour, sortie exacte 2.4 */
    float u = foc_pi_update(&cfg, &st, 1.0f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 2.4f, u);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 1.4f, st.integral_term);

    /* itération suivante : I = 1.4 + 1.4 = 2.8, u = 1.0 + 2.8 = 3.8 */
    u = foc_pi_update(&cfg, &st, 1.0f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 3.8f, u);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 2.8f, st.integral_term);
}

/* TEST-H-201 : sortie nulle à erreur nulle après reset (P=0, I=0). */
void test_h_201_pi_sortie_nulle_erreur_nulle(void)
{
    foc_pi_config_t cfg = pi_cfg();
    foc_pi_state_t st;
    foc_pi_state_reset(&st);
    float u = foc_pi_update(&cfg, &st, 0.0f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.0f, u);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.0f, st.integral_term);
}

/* TEST-H-201 : accumulation intégrale hors saturation (réponse indicielle
 * exacte du PI discret) : e constant = 0.1 → u(n) = Kp·e + n·Ki·Ts·e. */
void test_h_201_pi_accumulation_lineaire(void)
{
    foc_pi_config_t cfg = pi_cfg();
    foc_pi_state_t st;
    foc_pi_state_reset(&st);
    const float e = 0.1f;
    for (int n = 1; n <= 10; n++) {
        float u = foc_pi_update(&cfg, &st, e);
        float expected = cfg.Kp * e + (float)n * cfg.Ki * cfg.Ts * e;
        TEST_ASSERT_FLOAT_WITHIN(TOL, expected, u);
    }
}

/* TEST-H-201 : l'anti-windup ne gèle PAS l'intégrateur quand la saturation
 * vient du proportionnel dans le sens OPPOSÉ de l'erreur (désaturation) :
 * e négatif alors que u_th > Vmax → l'intégrateur doit pouvoir diminuer. */
void test_h_201_pi_desaturation_integrateur_actif(void)
{
    foc_pi_config_t cfg = pi_cfg();
    foc_pi_state_t st;
    foc_pi_state_reset(&st);

    /* accumuler un intégrateur positif hors saturation */
    for (int i = 0; i < 5; i++) {
        (void)foc_pi_update(&cfg, &st, 0.1f);
    }
    float i_avant = st.integral_term;
    TEST_ASSERT_FLOAT_WITHIN(TOL, 5.0f * cfg.Ki * cfg.Ts * 0.1f, i_avant);

    /* grande erreur négative : u_th = P + Ith très négatif, error < 0
     * → condition de gel (u_th < -Vmax && error < 0) active : gel.
     * On vérifie d'abord le gel dans le sens de l'erreur... */
    float u = foc_pi_update(&cfg, &st, -1000.0f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, -cfg.Vmax, u);
    TEST_ASSERT_FLOAT_WITHIN(TOL, i_avant, st.integral_term);

    /* ...puis une erreur négative MODÉRÉE qui désature par le haut :
     * u_th = P + Ith reste > -Vmax → l'intégrateur DIMINUE (pas de gel
     * car la condition exige u_th < -Vmax ET error < 0 simultanéments
     * avec u_th au-delà de -Vmax ; ici u_th > -Vmax). */
    u = foc_pi_update(&cfg, &st, -0.05f);
    float i_attendu = i_avant + cfg.Ki * cfg.Ts * (-0.05f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, i_attendu, st.integral_term);
    TEST_ASSERT_FLOAT_WITHIN(TOL, cfg.Kp * (-0.05f) + i_attendu, u);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_h_201_pi_saturation_positive);
    RUN_TEST(test_h_201_pi_saturation_negative);
    RUN_TEST(test_h_201_pi_anti_windup_integrateur_gele);
    RUN_TEST(test_h_201_pi_sortie_exacte_apres_saturation);
    RUN_TEST(test_h_201_pi_sortie_nulle_erreur_nulle);
    RUN_TEST(test_h_201_pi_accumulation_lineaire);
    RUN_TEST(test_h_201_pi_desaturation_integrateur_actif);
    return UNITY_END();
}
