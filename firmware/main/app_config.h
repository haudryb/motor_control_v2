/**
 * app_config.h — Configuration runtime de l'application (C pur, sans ESP-IDF)
 *
 * Miroir C de config/default.yaml. Les valeurs initiales proviennent de
 * config_generated.h (généré, validé REQ-SAFE-005) ; les paramètres CHAUDS
 * (§2.4) sont modifiables à runtime via SET_CONFIG (validés par
 * config_validate.c, REQ-SAFE-005).
 *
 * Ce module est volontairement sans dépendance ESP-IDF pour être compilé
 * et testé côté hôte (tests/host, spec §4.0 environnement HOST).
 *
 * Traçabilité : REQ-SAFE-005, REQ-FONC-002, REQ-FONC-005.
 */

#ifndef APP_CONFIG_H
#define APP_CONFIG_H

#include <stdint.h>
#include "foc_pi.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Backends HAL (REQ-FONC-002 : sélectionné par hal.backend dans le YAML). */
typedef enum {
    APP_BACKEND_UDP = 0,     /**< Communication UDP avec le simulateur */
    APP_BACKEND_REAL = 1,    /**< Hardware réel (stub, évolution §6) */
    APP_BACKEND_UNKNOWN = 255
} app_backend_t;

/**
 * Configuration complète de l'application.
 * Les paramètres marqués « chaud » (§2.4) sont modifiables à chaud ;
 * les autres sont « froids » (redémarrage requis).
 */
typedef struct {
    /* --- network (froid) --- */
    int esp_port;
    int sim_port;
    int esp_cmd_port;
    int recv_timeout_ms;

    /* --- motor --- */
    int pole_pairs;               /* froid */
    float motor_r;                /* froid (simulateur) */
    float motor_l;                /* froid (simulateur) */
    float motor_phi_m;            /* froid (simulateur) */
    float motor_j;                /* froid (simulateur) */
    float motor_b;                /* froid (simulateur) */
    float sensor_offset_elec;     /* CHAUD (REQ-SAFE-007) */

    /* --- control --- */
    int foc_period_ms;            /* froid */
    int supervisor_period_ms;     /* froid */
    foc_pi_config_t pi_d;         /* CHAUD (Kp, Ki, Vmax) */
    foc_pi_config_t pi_q;         /* CHAUD (Kp, Ki, Vmax) */
    float id_reference;           /* CHAUD */
    float iq_reference;           /* CHAUD */
    int stop_ramp_ms;             /* CHAUD (REQ-SAFE-004) */
    int deadman_timeout_ms;       /* froid (REQ-SAFE-004) */
    int sensor_loss_fault_ms;     /* froid (REQ-SAFE-002) */
    float arm_max_omega;          /* froid (REQ-SAFE-006) */
    float overcurrent_a;          /* froid (REQ-SAFE-008) */
    float angle_drift_warn_rad;   /* froid (REQ-SAFE-007) */

    /* --- hal --- */
    app_backend_t backend;        /* froid (REQ-FONC-002) */
} app_config_t;

/**
 * Mappe une chaîne (CONFIG_HAL_BACKEND) vers le backend.
 * REQ-FONC-002 : un backend inconnu retourne APP_BACKEND_UNKNOWN pour
 * provoquer un échec propre au démarrage avec message explicite.
 */
app_backend_t app_backend_from_string(const char *s);

/** Nom lisible du backend (logs). */
const char *app_backend_to_string(app_backend_t backend);

#ifdef __cplusplus
}
#endif

#endif // APP_CONFIG_H
