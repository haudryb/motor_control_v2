#ifndef PMSM_SIM_H
#define PMSM_SIM_H

typedef struct {
    float R;       // Résistance stator (Ohm)
    float L;       // Inductance (Henry)
    float Phi_m;   // Flux aimants (Weber)
    int p;         // Paires de pôles
    float J;       // Inertie (kg.m^2)
    float B;       // Frottements (N.m.s/rad)
} pmsm_params_t;

typedef struct {
    float Id;
    float Iq;
    float Ia;
    float Ib;
    float Ic;
    float omega_m;  // Vitesse mécanique (rad/s)
    float theta_e;  // Angle électrique (rad)
    float Te;       // Couple (N.m)
} pmsm_state_t;

void pmsm_sim_init(pmsm_state_t *state);
void pmsm_sim_step(pmsm_state_t *state, const pmsm_params_t *params, float Va, float Vb, float Vc, float T_load, float dt);

#endif