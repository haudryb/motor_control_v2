# =============================================================================
# CMakeLists.txt — Configuration de build du composant principal firmware
# =============================================================================
# Ce fichier déclare les sources et dépendances du composant "main" pour
# ESP-IDF. Il référence :
#   - Les sources locales (main.c, motor_hal.c, foc_controller.c,
#     safety_manager.c, command_link.c, config_validate.c, app_config.c)
#   - Les bibliothèques partagées foc_libs (maths FOC)
#   - Les headers partagés (shared/protocol.h, shared/config_params.h)
#
# Les modules C purs (app_config, config_validate, command_link,
# safety_manager) sont sans dépendance ESP-IDF : ils sont aussi compilés
# côté hôte pour les tests Unity (tests/host, spec §4.0).
# =============================================================================

idf_component_register(
    SRCS
        "main.c"
        "motor_hal.c"
        "foc_controller.c"
        "safety_manager.c"
        "command_link.c"
        "config_validate.c"
        "app_config.c"
        # Bibliothèques FOC partagées (compilées pour ESP32)
        "../../foc_libs/src/foc_math.c"
        "../../foc_libs/src/foc_pi.c"
    INCLUDE_DIRS
        "."
        # Headers foc_libs partagés
        "../../foc_libs/include"
        # Headers partagés générés (protocol.h, config_params.h)
        "../../shared"
)
