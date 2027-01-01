#include "pmsm_sim.h"
#include <stdio.h>

#include <math.h>
#include "foc_math.h"



#ifndef M_PI_F
#define M_PI_F 3.14159265358979323846f
#endif

#define DEUX_PI_F (2.0f * M_PI_F)

void pmsm_sim_init(pmsm_state_t *state){
    state->Id=0;
    state->Iq=0;
    state->Ia=0;
    state->Ib=0;
    state->Ic=0;
    state->omega_m=0;
    state->Te=0;
    state->theta_e=0;

}

void pmsm_sim_step(pmsm_state_t *state, const pmsm_params_t *params, float Va, float Vb, float Vc, float T_load, float dt){
    foc_alphabeta_t ab = foc_clarke(Va,Vb);

    
    foc_sincosth_t sc = foc_get_sincos(state->theta_e);
    foc_dq_t dq = foc_park(ab, sc);
    
    //Compute derivatess
    float did_dt = (dq.d - params->R * state->Id + params->p * state->omega_m * params->L * state->Iq) / params->L;
    float diq_dt = (dq.q - params->R * state->Iq - (params->p * state->omega_m) * (params->L * state->Id + params->Phi_m)) / params->L;
    state->Te =  1.5f * params->p * params->Phi_m * state->Iq;
    float domegam_dt = (state->Te - T_load - params->B * state->omega_m)/params->J;
    float dtheta_e_dt = params->p*state->omega_m;
    
    //printf("[C] Vd: %.3f, Vq: %.3f | did_dt: %.3f, diq_dt: %.3f | Iq: %.3f\n", 
     //      dq.d, dq.q, did_dt, diq_dt, state->Iq);
    // compute next 
     state->Id += did_dt * dt;
     state->Iq += diq_dt * dt;
     state->omega_m += domegam_dt * dt;
     state->theta_e += (dtheta_e_dt * dt);

    if (state->theta_e >= DEUX_PI_F) {
        state->theta_e -= DEUX_PI_F;
    } else if (state->theta_e < 0.0f) {
        state->theta_e += DEUX_PI_F;
    }

    
    // Courants dans le repère statorique
    foc_dq_t i_dq = { .d = state->Id, .q = state->Iq };
    foc_alphabeta_t i_ab = foc_inv_park(i_dq, sc);
    
    foc_abc_t i_abc = foc_inv_clarke(i_ab);
    state->Ia = i_abc.a;
    state->Ib = i_abc.b;
    state->Ic = i_abc.c;

     
} 