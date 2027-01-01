/**
 * foc_controller.c — Implémentation du contrôleur FOC
 *
 * Voir foc_controller.h pour la documentation de l'architecture.
 *
 * Ce fichier contient la logique mathématique du FOC :
 *   - Transformées de Clarke/Park (dans foc_math.c)
 *   - Régulateurs PI (dans foc_pi.c)
 *   - Séquencement de la boucle de contrôle
 *
 * Les maths pures sont dans foc_libs/ pour être réutilisables côté PC
 * (simulation) et côté ESP32 (firmware).
 */

#include "foc_controller.h"
#include "foc_math.h"
#include "esp_log.h"
#include <math.h>

// -----------------------------------------------------------------------------
// Constantes mathématiques
// -----------------------------------------------------------------------------

#ifndef M_PI_F
#define M_PI_F 3.14159265358979323846f
#endif

#define TWO_PI_F (2.0f * M_PI_F)

// -----------------------------------------------------------------------------
// Logs
// -----------------------------------------------------------------------------
static const char *TAG = "foc_ctrl";

// =============================================================================
// API Publique
// =============================================================================

void foc_controller_init(foc_state_t *state, const foc_config_t *config)
{
    // Réinitialiser les termes intégraux des PI
    foc_pi_state_reset(&state->pi_d_state);
    foc_pi_state_reset(&state->pi_q_state);

    // Initialiser les dernières mesures à zéro
    state->last_sensors.ia = 0.0f;
    state->last_sensors.ib = 0.0f;
    state->last_sensors.theta_m = 0.0f;

    state->last_voltage.a = 0.0f;
    state->last_voltage.b = 0.0f;
    state->last_voltage.c = 0.0f;

    state->read_error_count = 0;

    ESP_LOGI(TAG, "FOC initialisé: p=%d, Iq_ref=%.2f A, Id_ref=%.2f A",
             config->pole_pairs, config->iq_reference, config->id_reference);
}

esp_err_t foc_controller_step(foc_state_t *state, const foc_config_t *config)
{
    sensors_data_t sensors = {0};
    voltage_t voltage = {0, 0, 0};

    // -------------------------------------------------------------------------
    // Étape 1 : Lecture des capteurs
    // -------------------------------------------------------------------------
    // Sur hardware réel : lecture ADC + capteur de position
    // Dans le simulateur : réception UDP depuis Python
    // -------------------------------------------------------------------------
    esp_err_t read_err = motor_hal_read_sensors(&sensors);

    if (read_err != ESP_OK) {
        // -------------------------------------------------------------------------
        // Sécurité : en cas de perte de communication avec les capteurs,
        // on coupe les tensions pour éviter l'emballement du moteur.
        // -------------------------------------------------------------------------
        state->read_error_count++;
        voltage.a = 0.0f;
        voltage.b = 0.0f;
        voltage.c = 0.0f;
        motor_hal_write_voltage(voltage);

        // Log périodique (toutes les 100 erreurs pour ne pas flooder)
        if (state->read_error_count % 100 == 1) {
            ESP_LOGW(TAG, "Perte capteurs (#%lu) — tensions coupées",
                     (unsigned long)state->read_error_count);
        }
        return ESP_FAIL;
    }

    // Lecture réussie : réinitialiser le compteur d'erreurs
    state->read_error_count = 0;
    state->last_sensors = sensors;

    // -------------------------------------------------------------------------
    // Étape 2 : Calcul de l'angle électrique
    // -------------------------------------------------------------------------
    // theta_e = theta_m * nombre de paires de pôles
    // L'angle électrique est l'angle dans le repère tournant du FOC.
    // On le maintient dans [0, 2π] avec fmodf pour éviter les débordements.
    // -------------------------------------------------------------------------
    float theta_e = fmodf(sensors.theta_m * (float)config->pole_pairs, TWO_PI_F);
    if (theta_e < 0.0f) {
        theta_e += TWO_PI_F;
    }

    // -------------------------------------------------------------------------
    // Étape 3 : Transformée de Clarke (triphasé → biphasé stationnaire)
    // -------------------------------------------------------------------------
    // Projette les courants (ia, ib) dans le repère (alpha, beta).
    // Hypothèse : ia + ib + ic = 0 (pas de composante homopolaire)
    // -------------------------------------------------------------------------
    foc_alphabeta_t i_ab = foc_clarke(sensors.ia, sensors.ib);

    // -------------------------------------------------------------------------
    // Étape 4 : Transformée de Park (repère stationnaire → repère tournant)
    // -------------------------------------------------------------------------
    // Projette (alpha, beta) dans le repère (d, q) lié au rotor.
    // Après cette transformation, les grandeurs sont continues (DC) et
    // peuvent être régulées par de simples PI.
    // -------------------------------------------------------------------------
    foc_sincosth_t sc = foc_get_sincos(theta_e);
    foc_dq_t i_dq = foc_park(i_ab, sc);

    // -------------------------------------------------------------------------
    // Étape 5 : Régulation PI sur les axes D et Q
    // -------------------------------------------------------------------------
    // Axe D : contrôle du flux (généralement asservi à 0 pour PMSM de surface)
    // Axe Q : contrôle du couple (proportionnel à Iq)
    // -------------------------------------------------------------------------

    // --- Boucle D (flux) ---
    float error_d = config->id_reference - i_dq.d;
    float vd = foc_pi_update(&config->pi_d, &state->pi_d_state, error_d);

    // --- Boucle Q (couple) ---
    float error_q = config->iq_reference - i_dq.q;
    float vq = foc_pi_update(&config->pi_q, &state->pi_q_state, error_q);

    // Reconstituer le vecteur tension dans le repère (d, q)
    foc_dq_t v_dq = { .d = vd, .q = vq };

    // -------------------------------------------------------------------------
    // Étape 6 : Transformée de Park inverse (repère tournant → stationnaire)
    // -------------------------------------------------------------------------
    foc_alphabeta_t v_ab = foc_inv_park(v_dq, sc);

    // -------------------------------------------------------------------------
    // Étape 7 : Transformée de Clarke inverse (biphasé → triphasé)
    // -------------------------------------------------------------------------
    foc_abc_t v_abc = foc_inv_clarke(v_ab);

    // -------------------------------------------------------------------------
    // Étape 8 : Application des tensions au moteur
    // -------------------------------------------------------------------------
    voltage.a = v_abc.a;
    voltage.b = v_abc.b;
    voltage.c = v_abc.c;

    state->last_voltage = voltage;
    motor_hal_write_voltage(voltage);

    return ESP_OK;
}

void foc_controller_reset(foc_state_t *state)
{
    foc_pi_state_reset(&state->pi_d_state);
    foc_pi_state_reset(&state->pi_q_state);
    state->read_error_count = 0;
    ESP_LOGI(TAG, "FOC réinitialisé (intégrateurs PI à zéro)");
}
