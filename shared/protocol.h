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
// Trame SIMULATEUR → ESP32 : données capteurs (16 octets)
// -----------------------------------------------------------------------------
typedef struct __attribute__((packed)) {
    float ia;
    float ib;
    float ic;
    float theta_m;
} sensor_frame_t;

#define SENSOR_FRAME_SIZE 16

// -----------------------------------------------------------------------------
// Trame ESP32 → SIMULATEUR : consignes de tension (12 octets)
// -----------------------------------------------------------------------------
typedef struct __attribute__((packed)) {
    float va;
    float vb;
    float vc;
} voltage_frame_t;

#define VOLTAGE_FRAME_SIZE 12

#ifdef __cplusplus
}
#endif

#endif // PROTOCOL_H
