/* test_foc_math.c — TEST-H-207 : Clarke/Park/inverses sur cas connus.
 *
 * Traçabilité : TEST-H-207 (spec §5.1), SDD, REQ-FONC-004.
 * Couvre : foc_clarke, foc_park, foc_inv_park, foc_inv_clarke,
 *          foc_get_sincos (foc_libs/src/foc_math.c).
 *
 * Tolérance : 1e-5 (float simple précision).
 */

#include "unity.h"
#include "foc_math.h"
#include <math.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define TOL 1e-5f

void setUp(void) {}
void tearDown(void) {}

/* TEST-H-207 : Clarke sur cas connu ia=1, ib=0 → alpha=1, beta=1/√3. */
void test_h_207_clarke_cas_connu(void)
{
    foc_alphabeta_t ab = foc_clarke(1.0f, 0.0f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 1.0f, ab.alpha);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 1.0f / sqrtf(3.0f), ab.beta);
    TEST_ASSERT_FLOAT_WITHIN(TOL, ONE_BY_SQRT3, ab.beta);
}

/* TEST-H-207 : Clarke sur vecteur équilibré quelconque (ia, ib) */
void test_h_207_clarke_vecteur_eq(void)
{
    /* ia=0.5, ib=-0.25 → alpha=0.5, beta=(0.5-0.5)/√3=0 */
    foc_alphabeta_t ab = foc_clarke(0.5f, -0.25f);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.5f, ab.alpha);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.0f, ab.beta);
}

/* TEST-H-207 : Park à theta=0 → d=alpha, q=beta. */
void test_h_207_park_theta_zero(void)
{
    foc_alphabeta_t ab = { .alpha = 1.0f, .beta = 0.5f };
    foc_sincosth_t sc = foc_get_sincos(0.0f);
    foc_dq_t dq = foc_park(ab, sc);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 1.0f, dq.d);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.5f, dq.q);
}

/* TEST-H-207 : Park à theta=π/2 sur (alpha=1, beta=0) → d≈0, q=-1. */
void test_h_207_park_theta_pi_sur_2(void)
{
    foc_alphabeta_t ab = { .alpha = 1.0f, .beta = 0.0f };
    foc_sincosth_t sc = foc_get_sincos((float)(M_PI / 2.0));
    foc_dq_t dq = foc_park(ab, sc);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 0.0f, dq.d);
    TEST_ASSERT_FLOAT_WITHIN(TOL, -1.0f, dq.q);
}

/* TEST-H-207 : roundtrip Park → Park inverse restitue le vecteur initial. */
void test_h_207_roundtrip_park(void)
{
    const float thetas[] = { 0.0f, 0.3f, 1.1f, 2.7f, 5.9f };
    const foc_alphabeta_t vectors[] = {
        { .alpha = 1.0f, .beta = 0.0f },
        { .alpha = 0.3f, .beta = -0.8f },
        { .alpha = -1.2f, .beta = 0.4f },
    };
    for (unsigned t = 0; t < sizeof(thetas) / sizeof(thetas[0]); t++) {
        foc_sincosth_t sc = foc_get_sincos(thetas[t]);
        for (unsigned v = 0; v < sizeof(vectors) / sizeof(vectors[0]); v++) {
            foc_dq_t dq = foc_park(vectors[v], sc);
            foc_alphabeta_t back = foc_inv_park(dq, sc);
            TEST_ASSERT_FLOAT_WITHIN(TOL, vectors[v].alpha, back.alpha);
            TEST_ASSERT_FLOAT_WITHIN(TOL, vectors[v].beta, back.beta);
        }
    }
}

/* TEST-H-207 : roundtrip Clarke → Clarke inverse → Clarke. */
void test_h_207_roundtrip_clarke(void)
{
    const float cases[][2] = {
        { 1.0f, 0.0f }, { 0.5f, -0.25f }, { -0.7f, 1.1f }, { 0.0f, 0.0f },
    };
    for (unsigned i = 0; i < sizeof(cases) / sizeof(cases[0]); i++) {
        foc_alphabeta_t ab = foc_clarke(cases[i][0], cases[i][1]);
        foc_abc_t abc = foc_inv_clarke(ab);
        foc_alphabeta_t back = foc_clarke(abc.a, abc.b);
        TEST_ASSERT_FLOAT_WITHIN(TOL, ab.alpha, back.alpha);
        TEST_ASSERT_FLOAT_WITHIN(TOL, ab.beta, back.beta);
    }
}

/* TEST-H-207 : conservation d'amplitude — système triphasé équilibré
d * A·cos(θ), A·cos(θ-2π/3) → |(alpha,beta)| = A. */
void test_h_207_conservation_amplitude(void)
{
    const float A = 1.5f;
    const float thetas[] = { 0.0f, 0.7f, 2.1f, 4.0f };
    for (unsigned i = 0; i < sizeof(thetas) / sizeof(thetas[0]); i++) {
        double th = (double)thetas[i];
        float ia = (float)(A * cos(th));
        float ib = (float)(A * cos(th - 2.0 * M_PI / 3.0));
        foc_alphabeta_t ab = foc_clarke(ia, ib);
        float amplitude = sqrtf(ab.alpha * ab.alpha + ab.beta * ab.beta);
        TEST_ASSERT_FLOAT_WITHIN(TOL, A, amplitude);
        /* et l'angle du vecteur tournant est bien theta */
        float angle = atan2f(ab.beta, ab.alpha);
        float expected = (float)th;
        while (expected > (float)M_PI) expected -= (float)(2.0 * M_PI);
        while (expected < -(float)M_PI) expected += (float)(2.0 * M_PI);
        while (angle > (float)M_PI) angle -= (float)(2.0 * M_PI);
        while (angle < -(float)M_PI) angle += (float)(2.0 * M_PI);
        TEST_ASSERT_FLOAT_WITHIN(TOL, expected, angle);
    }
}

/* TEST-H-207 : somme des phases nulle après Clarke inverse (système
 * sans composante homopolaire). */
void test_h_207_somme_phases_nulle(void)
{
    const foc_alphabeta_t vectors[] = {
        { .alpha = 1.0f, .beta = 0.0f },
        { .alpha = 0.3f, .beta = -0.8f },
        { .alpha = -1.2f, .beta = 0.4f },
        { .alpha = 0.0f, .beta = 0.0f },
    };
    for (unsigned i = 0; i < sizeof(vectors) / sizeof(vectors[0]); i++) {
        foc_abc_t abc = foc_inv_clarke(vectors[i]);
        TEST_ASSERT_FLOAT_WITHIN(TOL, 0.0f, abc.a + abc.b + abc.c);
    }
}

/* TEST-H-207 : Clarke inverse sur cas connu (alpha=1, beta=0)
 * → a=1, b=-0.5, c=-0.5. */
void test_h_207_inv_clarke_cas_connu(void)
{
    foc_alphabeta_t ab = { .alpha = 1.0f, .beta = 0.0f };
    foc_abc_t abc = foc_inv_clarke(ab);
    TEST_ASSERT_FLOAT_WITHIN(TOL, 1.0f, abc.a);
    TEST_ASSERT_FLOAT_WITHIN(TOL, -0.5f, abc.b);
    TEST_ASSERT_FLOAT_WITHIN(TOL, -0.5f, abc.c);
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_h_207_clarke_cas_connu);
    RUN_TEST(test_h_207_clarke_vecteur_eq);
    RUN_TEST(test_h_207_park_theta_zero);
    RUN_TEST(test_h_207_park_theta_pi_sur_2);
    RUN_TEST(test_h_207_roundtrip_park);
    RUN_TEST(test_h_207_roundtrip_clarke);
    RUN_TEST(test_h_207_conservation_amplitude);
    RUN_TEST(test_h_207_somme_phases_nulle);
    RUN_TEST(test_h_207_inv_clarke_cas_connu);
    return UNITY_END();
}
