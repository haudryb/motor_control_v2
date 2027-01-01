#ifndef FOC_MATH_H
#define FOC_MATH_H
#include <math.h>

#define ONE_BY_SQRT3 0.57735026919f
#define SQRT3_BY_TWO 0.86602540378f



typedef struct{
    float alpha;
    float beta;
} foc_alphabeta_t;

typedef struct{
    float d;
    float q;
} foc_dq_t;

typedef struct{
    float a;
    float b;
    float c;
} foc_abc_t;

typedef struct{
    float cos;
    float sin;
} foc_sincosth_t;

static inline foc_sincosth_t foc_get_sincos(float theta_e){
    foc_sincosth_t sc;
    sc.sin=sinf(theta_e);
    sc.cos=cosf(theta_e);
    return sc;
}

// Transformée de Clarke : (a, b) -> (alpha, beta)
// Transmormée de Park : (alpha, beta) -> (d,q)
foc_alphabeta_t foc_clarke(float ia, float ib);
foc_dq_t foc_park(foc_alphabeta_t ab, foc_sincosth_t sc);

// Transformée de Park Inverse : (d, q) -> (alpha, beta)
foc_alphabeta_t foc_inv_park(foc_dq_t dq,  foc_sincosth_t sc);
// Transformée de Clarke Inverse : (alpha, beta) -> (a, b, c)
foc_abc_t foc_inv_clarke(foc_alphabeta_t ab);




#endif // FOC_MATH_H