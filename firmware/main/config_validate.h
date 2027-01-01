/**
 * config_validate.h — Validation de configuration côté firmware (REQ-SAFE-005)
 *
 * Valide toute configuration à chaud AVANT application :
 *   - schéma : param_id connu (table générée shared/config_params.h)
 *   - classification chaud/froid (§2.4) : un paramètre froid est rejeté avec
 *     la raison « paramètre froid, redémarrage requis »
 *   - bornes min/max par paramètre (§2.4), y compris les bornes dynamiques
 *     liées aux limites absolues compilées (REQ-SAFE-003, safety_limits.h)
 *   - cohérence inter-paramètres (sous-ensemble vérifiable côté firmware)
 *   - application ATOMIQUE : si une seule valeur est invalide, rien n'est
 *     appliqué et un rapport détaillé est renvoyé à l'interface
 *
 * C pur sans dépendance ESP-IDF : compilé et testé côté hôte (TEST-H-204).
 * Mirror Python : simulator/core/config_validator.py (même table source
 * shared/config_params.py).
 *
 * Traçabilité : REQ-SAFE-005, REQ-SAFE-003, TEST-H-204, TEST-S-107.
 */

#ifndef CONFIG_VALIDATE_H
#define CONFIG_VALIDATE_H

#include <stdint.h>
#include <stddef.h>
#include "app_config.h"
#include "protocol.h"       /* config_reason_t */
#include "config_params.h"  /* table des paramètres (générée) */

#ifdef __cplusplus
extern "C" {
#endif

/** Nombre max de paramètres dans un batch SET_CONFIG. */
#define CONFIG_BATCH_MAX 16

/** Entrée d'un batch de configuration à chaud. */
typedef struct {
    uint8_t param_id;
    float value;
} config_batch_entry_t;

/** Batch de configuration à chaud (accumulé puis commité atomiquement). */
typedef struct {
    config_batch_entry_t entries[CONFIG_BATCH_MAX];
    int count;
} config_batch_t;

/**
 * Recherche le descripteur d'un paramètre par son id.
 * @return NULL si l'id est inconnu.
 */
const config_param_spec_t *config_find_spec(uint8_t param_id);

/**
 * Valide une valeur pour un paramètre SANS rien modifier.
 *
 * @param cfg       configuration courante (bornes dynamiques)
 * @param param_id  identifiant du paramètre (config_param_id_t)
 * @param value     valeur proposée
 * @return CONFIG_REASON_NONE si valide, sinon la raison du rejet
 *         (config_reason_t : OUT_OF_BOUNDS, COLD_PARAM, UNKNOWN_PARAM,
 *          INVALID_TARGET, INVALID)
 */
uint8_t config_validate_value(const app_config_t *cfg, uint8_t param_id, float value);

/**
 * Valide la cohérence inter-paramètres de la configuration complète.
 *
 * Sous-ensemble vérifiable côté firmware (la cohérence « période trame sim <
 * timeout » est vérifiée côté Python au chargement, les paramètres sim étant
 * hors cible firmware) :
 *   - recv_timeout_ms < foc_period_ms
 *   - deadman_timeout_ms >= foc_period_ms
 *   - sensor_loss_fault_ms >= foc_period_ms
 *
 * @param cfg      configuration à vérifier
 * @param err_buf  buffer recevant un message explicite (peut être NULL)
 * @param err_len  taille du buffer
 * @return CONFIG_REASON_NONE si cohérent, CONFIG_REASON_COHERENCE sinon
 */
uint8_t config_validate_coherence(const app_config_t *cfg, char *err_buf, size_t err_len);

/**
 * Applique un batch de configuration ATOMIQUEMENT (REQ-SAFE-005).
 *
 * Si une seule valeur est invalide (ou si la cohérence résultante est
 * violée), RIEN n'est appliqué : cfg est inchangé.
 *
 * @param cfg           configuration à modifier (inchangée si rejet)
 * @param batch         batch à appliquer
 * @param reasons       tableau de CONFIG_BATCH_MAX octets recevant la raison
 *                      de rejet de chaque entrée (config_reason_t)
 * @param applied_count recevant le nombre de paramètres appliqués (0 si rejet)
 * @return nombre de rejets (0 = succès, batch appliqué)
 */
int config_apply_batch(app_config_t *cfg, const config_batch_t *batch,
                       uint8_t *reasons, int *applied_count);

/**
 * Lit la valeur courante d'un paramètre (télémétrie, journal AVANT/APRÈS).
 * @return la valeur, ou 0.0f si le paramètre n'est pas porté par le firmware.
 */
float config_get_value(const app_config_t *cfg, uint8_t param_id);

/**
 * Écrit la valeur d'un paramètre SANS validation (l'appelant doit avoir
 * validé au préalable via config_validate_value / config_apply_batch).
 */
void config_set_value(app_config_t *cfg, uint8_t param_id, float value);

#ifdef __cplusplus
}
#endif

#endif // CONFIG_VALIDATE_H
