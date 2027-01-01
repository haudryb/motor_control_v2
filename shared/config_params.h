/**
 * config_params.h — Table des paramètres de configuration (GÉNÉRÉ)
 *
 * NE PAS ÉDITER CE FICHIER À LA MAIN !
 * Généré depuis shared/config_params.py (source unique, spec §2.4) :
 *   python3 shared/config_params.py
 *
 * Utilisé par firmware/main/config_validate.c pour valider les
 * configurations à chaud (REQ-SAFE-005) : schéma, bornes min/max,
 * classification chaud/froid, atomicité.
 */

#ifndef CONFIG_PARAMS_H
#define CONFIG_PARAMS_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// Identifiants de paramètres (stables, transmis sur le fil)
typedef enum {
    PARAM_PI_D_KP = 1,
    PARAM_PI_D_KI = 2,
    PARAM_PI_D_VMAX = 3,
    PARAM_PI_Q_KP = 4,
    PARAM_PI_Q_KI = 5,
    PARAM_PI_Q_VMAX = 6,
    PARAM_IQ_REFERENCE = 7,
    PARAM_ID_REFERENCE = 8,
    PARAM_STOP_RAMP_MS = 9,
    PARAM_SENSOR_OFFSET_ELEC = 10,
    PARAM_PHYSICS_DT = 11,
    PARAM_SUBSTEPS_PER_FRAME = 12,
    PARAM_LOAD_TORQUE = 13,
    PARAM_DISPLAY_FPS = 14,
    PARAM_RECV_TIMEOUT_MS = 20,
    PARAM_ESP_PORT = 21,
    PARAM_SIM_PORT = 22,
    PARAM_ESP_CMD_PORT = 23,
    PARAM_POLE_PAIRS = 24,
    PARAM_MOTOR_R = 25,
    PARAM_MOTOR_L = 26,
    PARAM_MOTOR_PHI_M = 27,
    PARAM_MOTOR_J = 28,
    PARAM_MOTOR_B = 29,
    PARAM_FOC_PERIOD_MS = 30,
    PARAM_SUPERVISOR_PERIOD_MS = 31,
    PARAM_DEADMAN_TIMEOUT_MS = 32,
    PARAM_SENSOR_LOSS_FAULT_MS = 33,
    PARAM_ARM_MAX_OMEGA = 34,
    PARAM_OVERCURRENT_A = 35,
    PARAM_ANGLE_DRIFT_WARN_RAD = 36,
    PARAM_HAL_BACKEND = 37
} config_param_id_t;

typedef enum {
    PARAM_CLASS_HOT = 0,
    PARAM_CLASS_COLD = 1
} config_param_class_t;

typedef enum {
    PARAM_TARGET_FIRMWARE = 0,
    PARAM_TARGET_SIMULATOR = 1,
    PARAM_TARGET_BOTH = 2
} config_param_target_t;

typedef enum {
    PARAM_TYPE_FLOAT = 0,
    PARAM_TYPE_INT = 1,
    PARAM_TYPE_ENUM = 2
} config_param_ptype_t;

typedef enum {
    PARAM_BOUND_STATIC = 0,
    PARAM_BOUND_ABS_VMAX = 1,
    PARAM_BOUND_ABS_IQ_REF = 2,
    PARAM_BOUND_ABS_OMEGA = 3,
    PARAM_BOUND_FOC_PERIOD = 4,
    PARAM_BOUND_POSITIVE = 5,
    PARAM_BOUND_ENUM = 6
} config_param_bound_t;

/** Descripteur d'un paramètre (spec §2.4). */
typedef struct {
    uint8_t id;            /**< Identifiant stable (sur le fil) */
    const char *name;      /**< Chemin YAML (ex: control.pi_d.Kp) */
    uint8_t cls;           /**< config_param_class_t : chaud/froid */
    uint8_t ptype;         /**< config_param_ptype_t */
    float min;             /**< Borne min littérale (0 si dynamique) */
    float max;             /**< Borne max littérale (0 si dynamique) */
    uint8_t bound_kind;    /**< config_param_bound_t : résolution des bornes */
    uint8_t target;        /**< config_param_target_t */
} config_param_spec_t;

#define CONFIG_PARAM_COUNT 32

static const config_param_spec_t config_param_table[CONFIG_PARAM_COUNT] = {
    { PARAM_PI_D_KP, "control.pi_d.Kp", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, 0.0f, 500.0f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_PI_D_KI, "control.pi_d.Ki", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, 0.0f, 50000.0f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_PI_D_VMAX, "control.pi_d.Vmax", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, 0.0f, 0.0f, PARAM_BOUND_ABS_VMAX, PARAM_TARGET_FIRMWARE },
    { PARAM_PI_Q_KP, "control.pi_q.Kp", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, 0.0f, 500.0f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_PI_Q_KI, "control.pi_q.Ki", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, 0.0f, 50000.0f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_PI_Q_VMAX, "control.pi_q.Vmax", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, 0.0f, 0.0f, PARAM_BOUND_ABS_VMAX, PARAM_TARGET_FIRMWARE },
    { PARAM_IQ_REFERENCE, "control.Iq_reference", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, 0.0f, 0.0f, PARAM_BOUND_ABS_IQ_REF, PARAM_TARGET_FIRMWARE },
    { PARAM_ID_REFERENCE, "control.Id_reference", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, 0.0f, 0.0f, PARAM_BOUND_ABS_IQ_REF, PARAM_TARGET_FIRMWARE },
    { PARAM_STOP_RAMP_MS, "control.stop_ramp_ms", PARAM_CLASS_HOT, PARAM_TYPE_INT, 0.0f, 2000.0f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_SENSOR_OFFSET_ELEC, "motor.sensor_offset_elec", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, -6.283185307179586f, 6.283185307179586f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_PHYSICS_DT, "simulation.physics_dt", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, 1e-05f, 0.001f, PARAM_BOUND_STATIC, PARAM_TARGET_SIMULATOR },
    { PARAM_SUBSTEPS_PER_FRAME, "simulation.substeps_per_frame", PARAM_CLASS_HOT, PARAM_TYPE_INT, 1.0f, 500.0f, PARAM_BOUND_STATIC, PARAM_TARGET_SIMULATOR },
    { PARAM_LOAD_TORQUE, "simulation.load_torque", PARAM_CLASS_HOT, PARAM_TYPE_FLOAT, -10.0f, 10.0f, PARAM_BOUND_STATIC, PARAM_TARGET_SIMULATOR },
    { PARAM_DISPLAY_FPS, "simulation.display_fps", PARAM_CLASS_HOT, PARAM_TYPE_INT, 1.0f, 60.0f, PARAM_BOUND_STATIC, PARAM_TARGET_SIMULATOR },
    { PARAM_RECV_TIMEOUT_MS, "network.recv_timeout_ms", PARAM_CLASS_COLD, PARAM_TYPE_INT, 1.0f, 0.0f, PARAM_BOUND_FOC_PERIOD, PARAM_TARGET_BOTH },
    { PARAM_ESP_PORT, "network.esp_port", PARAM_CLASS_COLD, PARAM_TYPE_INT, 1024.0f, 65535.0f, PARAM_BOUND_STATIC, PARAM_TARGET_BOTH },
    { PARAM_SIM_PORT, "network.sim_port", PARAM_CLASS_COLD, PARAM_TYPE_INT, 1024.0f, 65535.0f, PARAM_BOUND_STATIC, PARAM_TARGET_BOTH },
    { PARAM_ESP_CMD_PORT, "network.esp_cmd_port", PARAM_CLASS_COLD, PARAM_TYPE_INT, 1024.0f, 65535.0f, PARAM_BOUND_STATIC, PARAM_TARGET_BOTH },
    { PARAM_POLE_PAIRS, "motor.pole_pairs", PARAM_CLASS_COLD, PARAM_TYPE_INT, 1.0f, 48.0f, PARAM_BOUND_STATIC, PARAM_TARGET_BOTH },
    { PARAM_MOTOR_R, "motor.R", PARAM_CLASS_COLD, PARAM_TYPE_FLOAT, 0.0f, 1000000000.0f, PARAM_BOUND_POSITIVE, PARAM_TARGET_SIMULATOR },
    { PARAM_MOTOR_L, "motor.L", PARAM_CLASS_COLD, PARAM_TYPE_FLOAT, 0.0f, 1000000000.0f, PARAM_BOUND_POSITIVE, PARAM_TARGET_SIMULATOR },
    { PARAM_MOTOR_PHI_M, "motor.Phi_m", PARAM_CLASS_COLD, PARAM_TYPE_FLOAT, 0.0f, 1000000000.0f, PARAM_BOUND_POSITIVE, PARAM_TARGET_SIMULATOR },
    { PARAM_MOTOR_J, "motor.J", PARAM_CLASS_COLD, PARAM_TYPE_FLOAT, 0.0f, 1000000000.0f, PARAM_BOUND_POSITIVE, PARAM_TARGET_SIMULATOR },
    { PARAM_MOTOR_B, "motor.B", PARAM_CLASS_COLD, PARAM_TYPE_FLOAT, 0.0f, 1000000000.0f, PARAM_BOUND_POSITIVE, PARAM_TARGET_SIMULATOR },
    { PARAM_FOC_PERIOD_MS, "control.foc_period_ms", PARAM_CLASS_COLD, PARAM_TYPE_INT, 1.0f, 100.0f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_SUPERVISOR_PERIOD_MS, "control.supervisor_period_ms", PARAM_CLASS_COLD, PARAM_TYPE_INT, 10.0f, 60000.0f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_DEADMAN_TIMEOUT_MS, "control.deadman_timeout_ms", PARAM_CLASS_COLD, PARAM_TYPE_INT, 50.0f, 10000.0f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_SENSOR_LOSS_FAULT_MS, "control.sensor_loss_fault_ms", PARAM_CLASS_COLD, PARAM_TYPE_INT, 10.0f, 5000.0f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_ARM_MAX_OMEGA, "control.arm_max_omega", PARAM_CLASS_COLD, PARAM_TYPE_FLOAT, 0.0f, 0.0f, PARAM_BOUND_ABS_OMEGA, PARAM_TARGET_FIRMWARE },
    { PARAM_OVERCURRENT_A, "control.overcurrent_a", PARAM_CLASS_COLD, PARAM_TYPE_FLOAT, 0.1f, 50.0f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_ANGLE_DRIFT_WARN_RAD, "control.angle_drift_warn_rad", PARAM_CLASS_COLD, PARAM_TYPE_FLOAT, 0.01f, 1.5f, PARAM_BOUND_STATIC, PARAM_TARGET_FIRMWARE },
    { PARAM_HAL_BACKEND, "hal.backend", PARAM_CLASS_COLD, PARAM_TYPE_ENUM, 0.0f, 0.0f, PARAM_BOUND_ENUM, PARAM_TARGET_FIRMWARE },
};

#ifdef __cplusplus
}
#endif

#endif // CONFIG_PARAMS_H
