#include "foc_pi.h"

float foc_pi_update(const foc_pi_config_t *cfg, foc_pi_state_t *state, float error){
    float u_command;

    // Proportionnal
    float P = cfg->Kp * error;

    // Integral theo
    float Ith = state->integral_term + cfg->Ki * cfg->Ts * error;

    float u_th = P + Ith;

    if ((u_th > cfg->Vmax && error > 0) || (u_th < -cfg->Vmax && error < 0)){
        // Freeze integrator 
    }else{
        // Update integrator 
        state->integral_term = Ith;
    }

    u_command  = P + state->integral_term;
    if (u_command > cfg->Vmax){
        u_command = cfg->Vmax;
    }else if (u_command < -cfg->Vmax){
        u_command = -cfg->Vmax;
    }
   
    
    return u_command;
     
}
