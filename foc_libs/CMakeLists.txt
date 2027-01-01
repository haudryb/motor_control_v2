# =============================================================================
# CMakeLists.txt — Composant ESP-IDF pour les bibliothèques FOC partagées
# =============================================================================
# Ce fichier permet à ESP-IDF de compiler foc_libs comme un composant
# réutilisable. Les mêmes sources sont aussi compilées pour PC (simulateur)
# via simulator/CMakeLists.txt.
#
# Contenu :
#   - foc_math.c  : transformées de Clarke/Park
#   - foc_pi.c    : régulateur PI avec anti-windup
#   - pmsm_sim.c  : modèle physique du moteur (utilisé côté PC uniquement,
#                   mais déclaré ici pour cohérence)
# =============================================================================

idf_component_register(
    SRCS
        "src/foc_math.c"
        "src/foc_pi.c"
        "src/pmsm_sim.c"
    INCLUDE_DIRS
        "include"
)
