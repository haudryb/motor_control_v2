/**
 * command_link.c — Implémentation du décodage des commandes (C pur)
 *
 * Voir command_link.h.
 * Traçabilité : spec §2.5, REQ-FONC-006, REQ-SAFE-004/005.
 */

#include "command_link.h"
#include <string.h>

// -----------------------------------------------------------------------------
// CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF)
// -----------------------------------------------------------------------------
// Doit produire exactement les mêmes valeurs que shared/protocol.py
// (crc16_ccitt). Vecteur de référence testé côté hôte et côté Python :
//   crc16({0x00,0x01,0x02,0x03,0x04,0x05,0x06,0x07}) == 0x178D

uint16_t protocol_crc16(const uint8_t *data, uint32_t len)
{
    uint16_t crc = 0xFFFF;
    for (uint32_t i = 0; i < len; i++) {
        crc ^= (uint16_t)((uint16_t)data[i] << 8);
        for (int bit = 0; bit < 8; bit++) {
            if (crc & 0x8000) {
                crc = (uint16_t)((crc << 1) ^ 0x1021);
            } else {
                crc = (uint16_t)(crc << 1);
            }
        }
    }
    return crc;
}

// -----------------------------------------------------------------------------
// Décodage d'une CommandFrame
// -----------------------------------------------------------------------------
// Layout (little-endian, spec §2.5 / shared/protocol.py) :
//   [0]    cmd       uint8
//   [1]    param_id  uint8
//   [2..5] value     float32
//   [6..7] seq       uint16
//   [8..9] crc       uint16 (CRC-16/CCITT sur les octets 0..7)

mc_cmd_decode_result_t mc_command_decode(const uint8_t *buf, size_t len,
                                         mc_command_t *out)
{
    if (buf == NULL || out == NULL) {
        return MC_CMD_DECODE_ERR_SIZE;
    }
    if (len != COMMAND_FRAME_SIZE) {
        return MC_CMD_DECODE_ERR_SIZE;
    }

    uint16_t crc_received;
    memcpy(&crc_received, buf + 8, sizeof(uint16_t));
    uint16_t crc_computed = protocol_crc16(buf, 8);
    if (crc_received != crc_computed) {
        return MC_CMD_DECODE_ERR_CRC;
    }

    out->cmd = buf[0];
    out->param_id = buf[1];
    memcpy(&out->value, buf + 2, sizeof(float));
    memcpy(&out->seq, buf + 6, sizeof(uint16_t));
    return MC_CMD_DECODE_OK;
}

// -----------------------------------------------------------------------------
// File de commandes
// -----------------------------------------------------------------------------

void mc_cmd_queue_init(mc_cmd_queue_t *q)
{
    q->head = 0;
    q->tail = 0;
    q->count = 0;
}

bool mc_cmd_queue_push(mc_cmd_queue_t *q, const mc_command_t *cmd)
{
    if (q->count >= MC_CMD_QUEUE_SIZE) {
        return false;
    }
    q->items[q->head] = *cmd;
    q->head = (q->head + 1) % MC_CMD_QUEUE_SIZE;
    q->count++;
    return true;
}

bool mc_cmd_queue_pop(mc_cmd_queue_t *q, mc_command_t *out)
{
    if (q->count <= 0) {
        return false;
    }
    *out = q->items[q->tail];
    q->tail = (q->tail + 1) % MC_CMD_QUEUE_SIZE;
    q->count--;
    return true;
}
