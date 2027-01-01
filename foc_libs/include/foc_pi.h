#ifndef FOC_PI_H
#define FOC_PI_H

typedef struct{ 
    float Kp; // Gain proportionnal en V/A
    float Ki; // Gain intégral V/(A.s)
    float Vmax; // Limite de tension pour terme intégral
    float Ts; // Pas de temps de calcul
}foc_pi_config_t;

// État interne (Variables d'exécution, doit être en RAM)
typedef struct {
    float integral_term; // Mémoire de l'action intégrale
} foc_pi_state_t;

static inline void foc_pi_state_reset(foc_pi_state_t *state) {
    state->integral_term = 0.0f;
}

float foc_pi_update(const foc_pi_config_t *cfg, foc_pi_state_t *state, float error);

#endif