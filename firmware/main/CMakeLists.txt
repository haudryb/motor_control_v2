# =============================================================================
# CMakeLists.txt — Configuration de build du composant principal firmware
# =============================================================================
# Ce fichier déclare les sources et dépendances du composant "main" pour
# ESP-IDF. Il référence :
#   - Les sources locales (main.c, motor_hal.c, foc_controller.c)
#   - Les bibliothèques partagées foc_libs (maths FOC)
#   - Le header de protocole partagé (shared/protocol.h)
# =============================================================================

idf_component_register(
    SRCS
        "main.c"
        "motor_hal.c"
        "foc_controller.c"
        # Bibliothèques FOC partagées (compilées pour ESP32)
        "../../foc_libs/src/foc_math.c"
        "../../foc_libs/src/foc_pi.c"
    INCLUDE_DIRS
        "."
        # Headers foc_libs partagés
        "../../foc_libs/include"
        # Header de protocole généré
        "../../shared"
)
