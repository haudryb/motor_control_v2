/**
 * protocol.h — Définition du protocole UDP (GÉNÉRÉ AUTOMATIQUEMENT)
 *
 * NE PAS ÉDITER CE FICHIER À LA MAIN !
 * Il est généré depuis shared/protocol.py.
 * Pour modifier le protocole, éditez protocol.py puis régénérez :
 *   python3 shared/protocol.py
 */

#ifndef PROTOCOL_H
#define PROTOCOL_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

// -----------------------------------------------------------------------------
// Énumérations du protocole (source : shared/protocol.py)
// -----------------------------------------------------------------------------

// Types de commandes interface -> ESP32 (spec §2.5)
typedef enum {
    CMD_ARM = 1,
    CMD_DISARM = 2,
    CMD_SET_IQ = 3,
    CMD_STOP = 4,
    CMD_ACK = 5,
    CMD_HEARTBEAT = 6,
    CMD_SET_CONFIG = 7,
    CMD_CONFIG_COMMIT = 8,
    CMD_TEST_HANG = 128
} cmd_t;

// Etats de la machine a etats (spec §2.1)
typedef enum {
    MC_STATE_SELF_TEST = 0,
    MC_STATE_IDLE = 1,
    MC_STATE_ARMED = 2,
    MC_STATE_RUNNING = 3,
    MC_STATE_FAULT = 4
} mc_state_t;

// Causes de FAULT (telemetrie)
typedef enum {
    MC_FAULT_NONE = 0,
    MC_FAULT_SELF_TEST = 1,
    MC_FAULT_SENSOR_LOSS = 2,
    MC_FAULT_DEADMAN = 3,
    MC_FAULT_OVERCURRENT = 4,
    MC_FAULT_WATCHDOG = 5,
    MC_FAULT_CONFIG = 6,
    MC_FAULT_OVERSPEED = 7
} mc_fault_t;

// Raisons de rejet de config (REQ-SAFE-005)
typedef enum {
    CONFIG_REASON_NONE = 0,
    CONFIG_REASON_OUT_OF_BOUNDS = 1,
    CONFIG_REASON_COLD_PARAM = 2,
    CONFIG_REASON_UNKNOWN_PARAM = 3,
    CONFIG_REASON_COHERENCE = 4,
    CONFIG_REASON_INVALID = 5,
    CONFIG_REASON_INVALID_TARGET = 6
} config_reason_t;

// Resultat global d application de config
typedef enum {
    CONFIG_STATUS_OK = 0,
    CONFIG_STATUS_REJECTED = 1
} config_status_t;

// Resultat de la derniere commande recue
typedef enum {
    CMD_RESULT_NONE = 0,
    CMD_RESULT_OK = 1,
    CMD_RESULT_REJECTED = 2,
    CMD_RESULT_ARM_REFUSED_OMEGA = 3,
    CMD_RESULT_ACK_REFUSED = 4,
    CMD_RESULT_UNKNOWN_CMD = 5
} cmd_result_t;

// Bits du champ flags de status_frame_t
#define STATUS_FLAG_OUTPUT_ENABLED   0x01
#define STATUS_FLAG_ANGLE_DRIFT_ALERT 0x02
#define STATUS_FLAG_RAMPING          0x04
#define STATUS_FLAG_DEADMAN_TRIGGERED 0x08

// CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF) — implémenté dans command_link.c
uint16_t protocol_crc16(const uint8_t *data, uint32_t len);

// -----------------------------------------------------------------------------
// Trame SIMULATEUR -> ESP32 : donnees capteurs (port esp_port)
// Taille : 16 octets
// -----------------------------------------------------------------------------
typedef struct __attribute__((packed)) {
    float ia;
    float ib;
    float ic;
    float theta_m;
} sensor_frame_t;

#define SENSOR_FRAME_SIZE 16

// -----------------------------------------------------------------------------
// Trame ESP32 -> SIMULATEUR : consignes de tension (port sim_port)
// Taille : 12 octets
// -----------------------------------------------------------------------------
typedef struct __attribute__((packed)) {
    float va;
    float vb;
    float vc;
} voltage_frame_t;

#define VOLTAGE_FRAME_SIZE 12

// -----------------------------------------------------------------------------
// Trame INTERFACE -> ESP32 : commandes (port esp_cmd_port)
// Taille : 10 octets
// -----------------------------------------------------------------------------
typedef struct __attribute__((packed)) {
    uint8_t cmd;
    uint8_t param_id;
    float value;
    uint16_t seq;
    uint16_t crc;
} command_frame_t;

#define COMMAND_FRAME_SIZE 10

// -----------------------------------------------------------------------------
// Trame ESP32 -> INTERFACE : telemetrie d etat (port sim_port)
// Taille : 48 octets
// -----------------------------------------------------------------------------
typedef struct __attribute__((packed)) {
    uint8_t state;
    uint8_t fault_cause;
    uint8_t flags;
    uint8_t last_cmd_id;
    uint8_t last_cmd_result;
    uint8_t reserved;
    float id_meas;
    float iq_meas;
    float omega_meas;
    float va;
    float vb;
    float vc;
    float iq_ref_eff;
    float id_ref_eff;
    uint16_t read_error_count;
    uint32_t foc_iterations;
    uint16_t config_rev;
    uint16_t consecutive_sensor_errors;
} status_frame_t;

#define STATUS_FRAME_SIZE 48

// -----------------------------------------------------------------------------
// Trame ESP32 -> INTERFACE : resultat config a chaud (port sim_port)
// Taille : 24 octets
// -----------------------------------------------------------------------------
typedef struct __attribute__((packed)) {
    uint8_t status;
    uint8_t num_rejects;
    uint16_t config_rev;
    uint8_t reject_param_id[8];
    uint8_t reject_reason[8];
    float value_echo;
} config_apply_result_t;

#define CONFIG_APPLY_RESULT_SIZE 24

#ifdef __cplusplus
}
#endif

#endif // PROTOCOL_H
