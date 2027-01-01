/* test_command_link.c — protocole §2.5 : CRC-16, décodage CommandFrame,
 * file de commandes (command_link.c, C pur).
 *
 * Traçabilité : spec §2.5, REQ-FONC-006, REQ-SAFE-004 (HEARTBEAT),
 * REQ-SAFE-005 (SET_CONFIG). Vecteurs CRC et trames binaires produits par
 * le Python de référence (shared/protocol.py, CRC-16/CCITT-FALSE).
 */

#include "unity.h"
#include "command_link.h"
#include "protocol.h"
#include <string.h>

#define TOL 1e-5f

void setUp(void) {}
void tearDown(void) {}

/* ------------------------------------------------------------------------- */
/* CRC-16/CCITT-FALSE sur vecteurs CONNUS                                     */
/* ------------------------------------------------------------------------- */

/* Vecteur de référence documenté dans command_link.c :
 * crc16({0,1,2,3,4,5,6,7}) == 0x178D */
void test_protocol_crc16_vecteur_reference(void)
{
    const uint8_t data[8] = { 0, 1, 2, 3, 4, 5, 6, 7 };
    TEST_ASSERT_EQUAL_HEX16(0x178D, protocol_crc16(data, 8));
}

/* Vecteur de contrôle classique CRC-16/CCITT-FALSE : "123456789" → 0x29B1 */
void test_protocol_crc16_check_123456789(void)
{
    const uint8_t data[9] = { '1', '2', '3', '4', '5', '6', '7', '8', '9' };
    TEST_ASSERT_EQUAL_HEX16(0x29B1, protocol_crc16(data, 9));
}

void test_protocol_crc16_buffer_vide(void)
{
    /* init 0xFFFF, aucun octet → 0xFFFF */
    TEST_ASSERT_EQUAL_HEX16(0xFFFF, protocol_crc16((const uint8_t *)"", 0));
}

/* ------------------------------------------------------------------------- */
/* Décodage de trames binaires CONNUES (produites par le Python de référence) */
/* ------------------------------------------------------------------------- */

/* "03000000c03f2a00564a" → cmd=3 (CMD_SET_IQ), param_id=0, value=1.5f, seq=42 */
void test_mc_command_decode_set_iq(void)
{
    const uint8_t frame[COMMAND_FRAME_SIZE] = {
        0x03, 0x00, 0x00, 0x00, 0xc0, 0x3f, 0x2a, 0x00, 0x56, 0x4a
    };
    mc_command_t cmd;
    memset(&cmd, 0, sizeof(cmd));
    TEST_ASSERT_EQUAL(MC_CMD_DECODE_OK,
                      mc_command_decode(frame, sizeof(frame), &cmd));
    TEST_ASSERT_EQUAL(CMD_SET_IQ, cmd.cmd);
    TEST_ASSERT_EQUAL(0, cmd.param_id);
    TEST_ASSERT_EQUAL_FLOAT(1.5f, cmd.value);
    TEST_ASSERT_EQUAL(42, cmd.seq);
}

/* "0100000000000100dc45" → cmd=1 (CMD_ARM), seq=1 */
void test_mc_command_decode_arm(void)
{
    const uint8_t frame[COMMAND_FRAME_SIZE] = {
        0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0xdc, 0x45
    };
    mc_command_t cmd;
    memset(&cmd, 0, sizeof(cmd));
    TEST_ASSERT_EQUAL(MC_CMD_DECODE_OK,
                      mc_command_decode(frame, sizeof(frame), &cmd));
    TEST_ASSERT_EQUAL(CMD_ARM, cmd.cmd);
    TEST_ASSERT_EQUAL(0, cmd.param_id);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, cmd.value);
    TEST_ASSERT_EQUAL(1, cmd.seq);
}

/* "0707000020410700266b" → cmd=7 (CMD_SET_CONFIG), param_id=7, value=10.0f, seq=7 */
void test_mc_command_decode_set_config(void)
{
    const uint8_t frame[COMMAND_FRAME_SIZE] = {
        0x07, 0x07, 0x00, 0x00, 0x20, 0x41, 0x07, 0x00, 0x26, 0x6b
    };
    mc_command_t cmd;
    memset(&cmd, 0, sizeof(cmd));
    TEST_ASSERT_EQUAL(MC_CMD_DECODE_OK,
                      mc_command_decode(frame, sizeof(frame), &cmd));
    TEST_ASSERT_EQUAL(CMD_SET_CONFIG, cmd.cmd);
    TEST_ASSERT_EQUAL(7, cmd.param_id);
    TEST_ASSERT_EQUAL_FLOAT(10.0f, cmd.value);
    TEST_ASSERT_EQUAL(7, cmd.seq);
}

/* Même trame avec un octet corrompu → MC_CMD_DECODE_ERR_CRC */
void test_mc_command_decode_crc_corrompu(void)
{
    uint8_t frame[COMMAND_FRAME_SIZE] = {
        0x03, 0x00, 0x00, 0x00, 0xc0, 0x3f, 0x2a, 0x00, 0x56, 0x4a
    };
    mc_command_t cmd;
    /* corrompt la valeur (octet 4) sans mettre à jour le CRC */
    frame[4] ^= 0xFF;
    TEST_ASSERT_EQUAL(MC_CMD_DECODE_ERR_CRC,
                      mc_command_decode(frame, sizeof(frame), &cmd));
    /* corrompt le CRC lui-même */
    frame[4] ^= 0xFF; /* restauration */
    frame[9] ^= 0x01;
    TEST_ASSERT_EQUAL(MC_CMD_DECODE_ERR_CRC,
                      mc_command_decode(frame, sizeof(frame), &cmd));
}

/* Trame de mauvaise taille → MC_CMD_DECODE_ERR_SIZE */
void test_mc_command_decode_mauvaise_taille(void)
{
    const uint8_t frame[COMMAND_FRAME_SIZE] = {
        0x03, 0x00, 0x00, 0x00, 0xc0, 0x3f, 0x2a, 0x00, 0x56, 0x4a
    };
    mc_command_t cmd;
    TEST_ASSERT_EQUAL(MC_CMD_DECODE_ERR_SIZE,
                      mc_command_decode(frame, COMMAND_FRAME_SIZE - 1, &cmd));
    TEST_ASSERT_EQUAL(MC_CMD_DECODE_ERR_SIZE,
                      mc_command_decode(frame, COMMAND_FRAME_SIZE + 1, &cmd));
    TEST_ASSERT_EQUAL(MC_CMD_DECODE_ERR_SIZE,
                      mc_command_decode(frame, 0, &cmd));
    TEST_ASSERT_EQUAL(MC_CMD_DECODE_ERR_SIZE,
                      mc_command_decode(NULL, COMMAND_FRAME_SIZE, &cmd));
    TEST_ASSERT_EQUAL(MC_CMD_DECODE_ERR_SIZE,
                      mc_command_decode(frame, COMMAND_FRAME_SIZE, NULL));
}

/* ------------------------------------------------------------------------- */
/* File de commandes (ring buffer, MC_CMD_QUEUE_SIZE = 16)                    */
/* ------------------------------------------------------------------------- */

void test_cmd_queue_fifo_push_pop(void)
{
    mc_cmd_queue_t q;
    mc_cmd_queue_init(&q);

    /* vide → pop false */
    mc_command_t out;
    TEST_ASSERT_FALSE(mc_cmd_queue_pop(&q, &out));

    /* push/pop FIFO */
    for (int i = 0; i < 5; i++) {
        mc_command_t c = { .cmd = CMD_SET_IQ, .param_id = 0,
                           .value = (float)i, .seq = (uint16_t)i };
        TEST_ASSERT_TRUE(mc_cmd_queue_push(&q, &c));
    }
    for (int i = 0; i < 5; i++) {
        TEST_ASSERT_TRUE(mc_cmd_queue_pop(&q, &out));
        TEST_ASSERT_EQUAL(CMD_SET_IQ, out.cmd);
        TEST_ASSERT_EQUAL_FLOAT((float)i, out.value);
        TEST_ASSERT_EQUAL(i, out.seq);
    }
    TEST_ASSERT_FALSE(mc_cmd_queue_pop(&q, &out));
}

void test_cmd_queue_pleine_refuse_push(void)
{
    mc_cmd_queue_t q;
    mc_cmd_queue_init(&q);

    /* remplit la file (16) */
    for (int i = 0; i < MC_CMD_QUEUE_SIZE; i++) {
        mc_command_t c = { .cmd = CMD_HEARTBEAT, .param_id = 0,
                           .value = 0.0f, .seq = (uint16_t)i };
        TEST_ASSERT_TRUE(mc_cmd_queue_push(&q, &c));
    }
    /* pleine → push refuse */
    mc_command_t extra = { .cmd = CMD_ARM, .param_id = 0,
                           .value = 0.0f, .seq = 999 };
    TEST_ASSERT_FALSE(mc_cmd_queue_push(&q, &extra));

    /* les 16 commandes sont récupérées dans l'ordre FIFO */
    for (int i = 0; i < MC_CMD_QUEUE_SIZE; i++) {
        mc_command_t out;
        TEST_ASSERT_TRUE(mc_cmd_queue_pop(&q, &out));
        TEST_ASSERT_EQUAL(i, out.seq);
    }
    mc_command_t out;
    TEST_ASSERT_FALSE(mc_cmd_queue_pop(&q, &out));
}

void test_cmd_queue_wraparound(void)
{
    mc_cmd_queue_t q;
    mc_cmd_queue_init(&q);
    mc_command_t out;

    /* alterne push/pop pour forcer le wrap des index */
    for (int round = 0; round < 3 * MC_CMD_QUEUE_SIZE; round++) {
        mc_command_t c = { .cmd = CMD_SET_IQ, .param_id = 0,
                           .value = (float)round, .seq = (uint16_t)round };
        TEST_ASSERT_TRUE(mc_cmd_queue_push(&q, &c));
        TEST_ASSERT_TRUE(mc_cmd_queue_pop(&q, &out));
        TEST_ASSERT_EQUAL_FLOAT((float)round, out.value);
        TEST_ASSERT_EQUAL(round, out.seq);
    }
    TEST_ASSERT_FALSE(mc_cmd_queue_pop(&q, &out));
}

int main(void)
{
    UNITY_BEGIN();
    RUN_TEST(test_protocol_crc16_vecteur_reference);
    RUN_TEST(test_protocol_crc16_check_123456789);
    RUN_TEST(test_protocol_crc16_buffer_vide);
    RUN_TEST(test_mc_command_decode_set_iq);
    RUN_TEST(test_mc_command_decode_arm);
    RUN_TEST(test_mc_command_decode_set_config);
    RUN_TEST(test_mc_command_decode_crc_corrompu);
    RUN_TEST(test_mc_command_decode_mauvaise_taille);
    RUN_TEST(test_cmd_queue_fifo_push_pop);
    RUN_TEST(test_cmd_queue_pleine_refuse_push);
    RUN_TEST(test_cmd_queue_wraparound);
    return UNITY_END();
}
