# =============================================================================
# CMakeLists.txt — Composant ESP-IDF pour le protocole partagé
# =============================================================================
# Ce composant expose uniquement le header protocol.h (généré depuis
# shared/protocol.py). Il n'a pas de sources C à compiler.
# =============================================================================

idf_component_register(
    INCLUDE_DIRS
        "."
)
