/* config_generated.h — Généré automatiquement depuis default.yaml */
/* NE PAS ÉDITER À LA MAIN — régénérez avec : make generate */
/* Validation REQ-SAFE-005 appliquée au chargement (schéma, bornes §2.4, */
/* cohérence). Limites absolues : safety_limits.h (compilées, REQ-SAFE-003). */

#ifndef CONFIG_GENERATED_H
#define CONFIG_GENERATED_H

// Network
#define CONFIG_QEMU_HOST_IP "10.0.2.2"
#define CONFIG_ESP_PORT 5000
#define CONFIG_SIM_PORT 5001
#define CONFIG_ESP_CMD_PORT 5002
#define CONFIG_RECV_TIMEOUT_MS 8

// Motor
#define CONFIG_MOTOR_POLE_PAIRS 12
#define CONFIG_MOTOR_R 7.0f
#define CONFIG_MOTOR_L 0.05f
#define CONFIG_MOTOR_PHI_M 0.15f
#define CONFIG_MOTOR_J 0.01f
#define CONFIG_MOTOR_B 0.01f
#define CONFIG_SENSOR_OFFSET_ELEC 0.0f

// Control
#define CONFIG_FOC_PERIOD_MS 10
#define CONFIG_SUPERVISOR_PERIOD_MS 1000
#define CONFIG_PI_D_KP 1.0f
#define CONFIG_PI_D_KI 140.0f
#define CONFIG_PI_D_VMAX 24.0f
#define CONFIG_PI_Q_KP 1.0f
#define CONFIG_PI_Q_KI 140.0f
#define CONFIG_PI_Q_VMAX 24.0f
#define CONFIG_IQ_REFERENCE 0.0f
#define CONFIG_ID_REFERENCE 0.0f
#define CONFIG_STOP_RAMP_MS 50
#define CONFIG_DEADMAN_TIMEOUT_MS 500
#define CONFIG_SENSOR_LOSS_FAULT_MS 100
#define CONFIG_ARM_MAX_OMEGA 5.0f
#define CONFIG_OVERCURRENT_A 4.0f
#define CONFIG_ANGLE_DRIFT_WARN_RAD 0.3f

// HAL (REQ-FONC-002 : backend sélectionné par le YAML)
#define CONFIG_HAL_BACKEND "udp"

#endif // CONFIG_GENERATED_H
