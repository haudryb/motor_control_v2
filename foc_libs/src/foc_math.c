#include "foc_math.h"
// Transformée de Clarke : (a, b) -> (alpha, beta)
foc_alphabeta_t foc_clarke(float ia, float ib){
    foc_alphabeta_t ab;
    ab.alpha = ia;
    ab.beta = ONE_BY_SQRT3 * (ia + 2.0f * ib);
    return ab;
}

// Transmormée de Park : (alpha, beta) -> (d,q)
foc_dq_t foc_park(foc_alphabeta_t ab, foc_sincosth_t sc){
    foc_dq_t dq;
    dq.d = sc.cos * ab.alpha + sc.sin * ab.beta;
    dq.q = sc.cos * ab.beta - sc.sin * ab.alpha; 
    return dq;
}

// Transformée de Park Inverse : (d, q) -> (alpha, beta)
foc_alphabeta_t foc_inv_park(foc_dq_t dq,  foc_sincosth_t sc){
    foc_alphabeta_t ab;
    ab.alpha = sc.cos * dq.d - sc.sin * dq.q;
    ab.beta = sc.sin * dq.d + sc.cos * dq.q;
    return ab;
}
// Transformée de Clarke Inverse : (alpha, beta) -> (a, b, c)
foc_abc_t foc_inv_clarke(foc_alphabeta_t ab){
    foc_abc_t abc;
    abc.a = ab.alpha;
    abc.b = SQRT3_BY_TWO * ab.beta - 0.5f * ab.alpha;
    abc.c = - (0.5f * ab.alpha + SQRT3_BY_TWO * ab.beta);
    return abc;
}
