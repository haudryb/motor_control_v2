/**
 * command_link.h — Réception et décodage des commandes interface (spec §2.5)
 *
 * Ce module est le cœur LOGIQUE de command_link : CRC-16, décodage des
 * CommandFrame (taille + CRC), file de commandes. Il est volontairement
 * sans sockets ni dépendance ESP-IDF :
 *   - la réception réseau (socket non bloquant, poll à chaque itération FOC,
 *     spec §3.2) est dans motor_hal.c (motor_hal_poll_commands)
 *   - la consommation des commandes est dans safety_manager.c
 *
 * C pur : compilé et testé côté hôte (tests/host).
 *
 * Traçabilité : REQ-FONC-006, REQ-SAFE-004 (HEARTBEAT), REQ-SAFE-005
 * (SET_CONFIG), spec §2.5, §3.2.
 */

#ifndef COMMAND_LINK_H
#define COMMAND_LINK_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "protocol.h"

#ifdef __cplusplus
extern "C" {
#endif

/** Commande décodée (contenu logique d'une CommandFrame). */
typedef struct {
    uint8_t cmd;       /**< cmd_t : ARM/DISARM/SET_IQ/STOP/ACK/HEARTBEAT/SET_CONFIG/... */
    uint8_t param_id;  /**< identifiant paramètre pour SET_CONFIG (0 sinon) */
    float value;       /**< valeur associée (consigne Iq, valeur de config) */
    uint16_t seq;      /**< compteur de séquence de l'émetteur */
} mc_command_t;

/** Résultat du décodage d'un datagramme. */
typedef enum {
    MC_CMD_DECODE_OK = 0,      /**< commande valide */
    MC_CMD_DECODE_ERR_SIZE,    /**< taille de trame incorrecte */
    MC_CMD_DECODE_ERR_CRC      /**< CRC invalide (trame corrompue) */
} mc_cmd_decode_result_t;

/**
 * Décode un datagramme reçu en commande (vérifie taille + CRC-16).
 *
 * Le décodage se fait champ par champ (memcpy) et non par cast de structure
 * packed : évite tout accès non aligné (portabilité Xtensa/x86).
 * Little-endian des deux côtés (spec protocol.py).
 *
 * @param buf  datagramme reçu
 * @param len  taille du datagramme
 * @param out  commande décodée (si OK)
 * @return MC_CMD_DECODE_OK si valide
 */
mc_cmd_decode_result_t mc_command_decode(const uint8_t *buf, size_t len,
                                         mc_command_t *out);

// -----------------------------------------------------------------------------
// File de commandes (ring buffer simple producteur/consommateur)
// -----------------------------------------------------------------------------
// Producteur : motor_hal_poll_commands() (tâche FOC, contexte itération)
// Consommateur : safety_manager (même tâche FOC) — pas de concurrence en
// fonctionnement nominal ; les index sont volatile par prudence (§3.2).

#define MC_CMD_QUEUE_SIZE 16

typedef struct {
    mc_command_t items[MC_CMD_QUEUE_SIZE];
    volatile int head;   /**< index d'écriture */
    volatile int tail;   /**< index de lecture */
    volatile int count;  /**< nombre d'éléments */
} mc_cmd_queue_t;

void mc_cmd_queue_init(mc_cmd_queue_t *q);

/**
 * Empile une commande. @return false si la file est pleine (commande perdue,
 * comptée comme telle par l'appelant).
 */
bool mc_cmd_queue_push(mc_cmd_queue_t *q, const mc_command_t *cmd);

/** Dépile une commande. @return false si la file est vide. */
bool mc_cmd_queue_pop(mc_cmd_queue_t *q, mc_command_t *out);

#ifdef __cplusplus
}
#endif

#endif // COMMAND_LINK_H
