# =============================================================================
# CMakeLists.txt — Build de la bibliothèque partagée pour le simulateur PC
# =============================================================================
# Ce fichier compile les sources C de foc_libs en une bibliothèque partagée
# (.so) utilisable depuis Python via ctypes.
#
# Pour compiler :
#   cd simulator
#   mkdir -p build && cd build
#   cmake ..
#   make
#
# Le résultat est : build/libpmsm_sim_shared.so
# =============================================================================

cmake_minimum_required(VERSION 3.16)
project(pmsm_sim_shared C)

set(CMAKE_C_STANDARD 11)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)

# Accès aux headers partagés dans foc_libs
include_directories(../foc_libs/include)

# Génération de libpmsm_sim_shared.so
# On compile uniquement les sources nécessaires à la simulation PC :
#   - foc_math.c  : transformées de Clarke/Park
#   - pmsm_sim.c  : modèle physique du moteur
# (foc_pi.c n'est pas nécessaire côté simulateur car le PI tourne sur l'ESP32)
add_library(pmsm_sim_shared SHARED
    ../foc_libs/src/foc_math.c
    ../foc_libs/src/pmsm_sim.c
)

target_link_libraries(pmsm_sim_shared PRIVATE m)
