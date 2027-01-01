/**
 * safety_limits.h — Limites absolues de sécurité COMPILÉES (REQ-SAFE-003)
 *
 * Ces bornes sont supérieurs à toute configuration : elles s'appliquent
 * même si config/default.yaml demande autre chose (règle §0.3 du SPEC-MASTER).
 * Elles ne sont JAMAIS lues dans le YAML (directive §5.4) : toute tentative
 * de contournement par la configuration est clampée par les fonctions ci-dessous.
 *
 * Source unique côté Python : shared/config_params.py::load_abs_limits()
 * parse ce fichier pour le validateur de démarrage (clamp + avertissement,
 * TEST-S-104). Ne pas déplacer ni renommer les #define ABS_* sans mettre à
 * jour ce parseur.
 *
 * Traçabilité : REQ-SAFE-003, TEST-H-202, TEST-H-203, TEST-S-104.
 */

#ifndef SAFETY_LIMITS_H
#define SAFETY_LIMITS_H

#ifdef __cplusplus
extern "C" {
#endif

// -----------------------------------------------------------------------------
// Limites absolues (défauts imposés par la spec §1.6 REQ-SAFE-003)
// -----------------------------------------------------------------------------

/** Consigne de courant Q absolue max en Ampères (défaut spec : 2 A) */
#define ABS_IQ_REF_MAX 2.0f

/** Vitesse mécanique absolue max en rad/s (défaut spec : 314 rad/s) */
#define ABS_OMEGA_MAX 314.0f

/** Tension de commande absolue max en Volts (défaut spec : 24 V) */
#define ABS_VMAX 24.0f

// -----------------------------------------------------------------------------
// Fonctions de clamp — SEUL chemin de sortie pour consignes et tensions.
// Toute consigne ou sortie passe par ces fonctions quoi que dise le YAML.
// -----------------------------------------------------------------------------

/** Clamp générique dans [lo, hi]. */
static inline float safety_clampf(float v, float lo, float hi)
{
    if (v > hi) return hi;
    if (v < lo) return lo;
    return v;
}

/** REQ-SAFE-003 / TEST-H-202 : toute consigne Iq est clampée à ±ABS_IQ_REF_MAX. */
static inline float safety_clamp_iq_ref(float iq)
{
    return safety_clampf(iq, -ABS_IQ_REF_MAX, ABS_IQ_REF_MAX);
}

/** REQ-SAFE-003 / TEST-H-202 : toute consigne Id est clampée à ±ABS_IQ_REF_MAX. */
static inline float safety_clamp_id_ref(float id)
{
    return safety_clampf(id, -ABS_IQ_REF_MAX, ABS_IQ_REF_MAX);
}

/** REQ-SAFE-003 / TEST-H-203 : toute tension de sortie est clampée à ±ABS_VMAX. */
static inline float safety_clamp_voltage(float v)
{
    return safety_clampf(v, -ABS_VMAX, ABS_VMAX);
}

/** REQ-SAFE-003 : toute vitesse utilisée par le contrôle est clampée à ±ABS_OMEGA_MAX. */
static inline float safety_clamp_omega(float omega)
{
    return safety_clampf(omega, -ABS_OMEGA_MAX, ABS_OMEGA_MAX);
}

#ifdef __cplusplus
}
#endif

#endif // SAFETY_LIMITS_H
