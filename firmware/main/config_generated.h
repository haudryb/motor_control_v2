/* config_generated.h — Généré automatiquement depuis default.yaml */
/* NE PAS ÉDITER À LA MAIN */

#ifndef CONFIG_GENERATED_H
#define CONFIG_GENERATED_H

// Network
#define CONFIG_ESP_PORT 5000
#define CONFIG_SIM_PORT 5001
#define CONFIG_RECV_TIMEOUT_MS 8

// Motor
#define CONFIG_MOTOR_POLE_PAIRS 12
#define CONFIG_MOTOR_R 7.0f
#define CONFIG_MOTOR_L 0.05f
#define CONFIG_MOTOR_PHI_M 0.15f
#define CONFIG_MOTOR_J 0.01f
#define CONFIG_MOTOR_B 0.01f

// Control
#define CONFIG_FOC_PERIOD_MS 10
#define CONFIG_SUPERVISOR_PERIOD_MS 1000
#define CONFIG_PI_D_KP 15.0f
#define CONFIG_PI_D_KI 1500.0f
#define CONFIG_PI_D_VMAX 24.0f
#define CONFIG_PI_Q_KP 15.0f
#define CONFIG_PI_Q_KI 1500.0f
#define CONFIG_PI_Q_VMAX 24.0f
#define CONFIG_IQ_REFERENCE 1.0f
#define CONFIG_ID_REFERENCE 0.0f

#endif // CONFIG_GENERATED_H
