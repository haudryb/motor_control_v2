/* test_pmsm.c — TEST-H-208 : modèle PMSM en régime permanent analytique.
 *
 * Traçabilité : TEST-H-208 (spec §5.1), SDD.
 * Relation vérifiée : Te = 1.5 · p · Φm · Iq (relation algébrique dans
 * pmsm_sim_step) et régime permanent Iq → Vq/R à rotor bloqué (omega = 0,
 * theta_e fixe) avec Vd = 0, Vq = R·Iq_cible.
 *
 * Montage du test : rotor BLOQUÉ à theta_e = 0 (couple de charge égal au
 * couple électromagnétique à chaque pas → omega reste exactement 0, donc
 * theta_e reste exactement 0). Les tensions Va/Vb/Vc sont générées par
 * foc_inv_park/foc_inv_clarke depuis (Vd=0, Vq=R·Iq_cible) à theta_e=0.
 * Constante de temps électrique τ = L/R ≈ 7,1 ms ; 2 s simulées
 * (20000 pas de dt=1e-4) assurant le régime établi.
 */

#include "unity.h"
#include "pmsm_sim.h"
#include "foc_math.h"
#include <math.h>

#define TOL 1e-5f

static pmsm_params_t test_params(void)
{
    pmsm_params_t p = {
        .R = 7.0f, .L = 0.05f, .Phi_m = 0.15f,
        .p = 12, .J = 0.01f, .B = 0.01f,
    };
    return p;
}

void setUp(void) {}
void tearDown(void) {}

/* Un pas de simulation à rotor bloqué : T_load = Te courant (même
 * expression que le firmware → Te - T_load == 0 exactement, omega et
 * theta_e restent exactement nuls). */
static void step_rotor_bloque(pmsm_state_t *st, const pmsm_params_t *params,
                              float Va, float Vb, float Vc, float dt)
{
    float T_load = 1.5f * params->p * params->Phi_m * st->Iq;
    pmsm_sim_step(st, params, Va, Vb, Vc, T_load, dt);
}

/* Génère Va/Vb/Vc depuis (Vd, Vq) à theta_e fixe via les transformées
 * inverses de la library FOC. */
static void tensions_depuis_dq(float Vd, float Vq, float theta_e,
                               float *Va, float *Vb, float *Vc)
{
    foc_dq_t dq = { .d = Vd, .q = Vq };
    foc_sincosth_t sc = foc_get_sincos(theta_e);
    foc_alphabeta_t ab = foc_inv_park(dq, sc);
    foc_abc_t abc = foc_inv_clarke(ab);
    *Va = abc.a;
    *Vb = abc.b;
    *Vc = abc.c;
}

/* TEST-H-208 : pmsm_sim_init remet l'état à zéro. */
void test_h_208_init_etat_nul(void)
{
    pmsm_state_t st;
    st.Id = 1.0f; st.Iq = 1.0f; st.Ia = 1.0f; st.Ib = 1.0f; st.Ic = 1.0f;
    st.omega_m = 1.0f; st.theta_e = 1.0f; st.Te = 1.0f;
    pmsm_sim_init(&st);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.Id);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.Iq);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.Ia);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.Ib);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.omega_m);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.theta_e);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.Te);

    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.Ic);
}

/* TEST-H-208 (b) : relation algébrique exacte Te = 1.5·p·Φm·Iq dans
 * pmsm_sim_step (Te est calculé depuis l'Iq AVANT mise à jour du pas). */
void test_h_208_couple_relation_algebrique(void)
{
    pmsm_params_t params = test_params();
    pmsm_state_t st;
    pmsm_sim_init(&st);
    st.Id = 0.2f;
    st.Iq = 0.7f;

    float Va, Vb, Vc;
    tensions_depuis_dq(1.0f, 3.0f, 0.0f, &Va, &Vb, &Vc);
    pmsm_sim_step(&st, &params, Va, Vb, Vc, 0.0f, 1e-4f);

    /* Te calculé dans le pas depuis l'Iq d'avant mise à jour (0.7) */
    float attendu = 1.5f * params.p * params.Phi_m * 0.7f;
    TEST_ASSERT_FLOAT_WITHIN(1e-6f, attendu, st.Te);

    /* les courants de phase restitués sont équilibrés (somme nulle) */
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.0f, st.Ia + st.Ib + st.Ic);
}

/* TEST-H-208 : régime permanent analytique à rotor bloqué.
 * Vd = 0, Vq = R·Iq_cible, theta_e = 0 fixe → Iq → Vq/R = Iq_cible,
 * Id → 0, Te → 1.5·p·Φm·Iq_cible. */
void test_h_208_regime_permanent_analytique(void)
{
    pmsm_params_t params = test_params();
    pmsm_state_t st;
    pmsm_sim_init(&st);

    const float Iq_cible = 1.0f;
    const float Vq = params.R * Iq_cible; /* 7 V */
    float Va, Vb, Vc;
    tensions_depuis_dq(0.0f, Vq, 0.0f, &Va, &Vb, &Vc);

    /* 2 s simulées à dt = 1e-4 (τ = L/R ≈ 7 ms → régime largement établi) */
    const float dt = 1e-4f;
    for (int i = 0; i < 20000; i++) {
        step_rotor_bloque(&st, &params, Va, Vb, Vc, dt);
    }

    /* rotor resté bloqué à theta_e = 0 */
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.omega_m);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.theta_e);

    /* courant établi : Iq ≈ Iq_cible (exigence mission : 10 % ; on
     * vérifie bien plus serré, le régime analytique est quasi exact) */
    TEST_ASSERT_FLOAT_WITHIN(0.1f * Iq_cible, Iq_cible, st.Iq);
    TEST_ASSERT_FLOAT_WITHIN(1e-3f, Iq_cible, st.Iq);

    /* Id → 0 (Vd = 0, pas de couplage à omega = 0) */
    TEST_ASSERT_FLOAT_WITHIN(1e-3f, 0.0f, st.Id);

    /* couple : Te ≈ 1.5·p·Φm·Iq (relation algébrique + régime établi) */
    float Te_attendu = 1.5f * params.p * params.Phi_m * Iq_cible; /* 2.7 N.m */
    TEST_ASSERT_FLOAT_WITHIN(1e-3f, Te_attendu, st.Te);
    TEST_ASSERT_FLOAT_WITHIN(1e-4f,
                             1.5f * params.p * params.Phi_m * st.Iq, st.Te);
}

/* TEST-H-208 (a) : à l'équilibre (omega = 0, Vq = R·Iq), diq/dt ≈ 0 —
 * un pas supplémentaire ne change presque pas Iq (ni Id). */
void test_h_208_equilibre_diq_dt_nul(void)
{
    pmsm_params_t params = test_params();
    pmsm_state_t st;
    pmsm_sim_init(&st);

    const float Iq_cible = 1.0f;
    const float Vq = params.R * Iq_cible;
    float Va, Vb, Vc;
    tensions_depuis_dq(0.0f, Vq, 0.0f, &Va, &Vb, &Vc);

    const float dt = 1e-4f;
    for (int i = 0; i < 20000; i++) {
        step_rotor_bloque(&st, &params, Va, Vb, Vc, dt);
    }

    float Iq_avant = st.Iq;
    float Id_avant = st.Id;
    step_rotor_bloque(&st, &params, Va, Vb, Vc, dt);

    /* un pas ne change presque pas les courants : dérivées quasi nulles */
    TEST_ASSERT_FLOAT_WITHIN(1e-4f, Iq_avant, st.Iq);
    TEST_ASSERT_FLOAT_WITHIN(1e-4f, Id_avant, st.Id);
}

/* TEST-H-208 : sans tension, les courants restent nuls et le couple aussi. */
void test_h_208_sans_tension_repos(void)
{
    pmsm_params_t params = test_params();
    pmsm_state_t st;
    pmsm_sim_init(&st);

    for (int i = 0; i < 1000; i++) {
        step_rotor_bloque(&st, &params, 0.0f, 0.0f, 0.0f, 1e-4f);
    }
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.Id);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.Iq);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.Te);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, st.omega_m);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_h_208_init_etat_nul);
    RUN_TEST(test_h_208_couple_relation_algebrique);
    RUN_TEST(test_h_208_regime_permanent_analytique);
    RUN_TEST(test_h_208_equilibre_diq_dt_nul);
    RUN_TEST(test_h_208_sans_tension_repos);
    return UNITY_END();
}
