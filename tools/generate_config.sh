#!/bin/bash
# =============================================================================
# generate_config.sh — Régénère les headers C depuis les sources Python
# =============================================================================
# Ce script met à jour les fichiers C générés après modification de
# config/default.yaml, shared/protocol.py ou shared/config_params.py :
#   - firmware/main/config_generated.h  (depuis config/default.yaml, validé
#     REQ-SAFE-005 : schéma, bornes §2.4, cohérence, clamp REQ-SAFE-003)
#   - shared/protocol.h                  (depuis shared/protocol.py)
#   - shared/config_params.h             (depuis shared/config_params.py,
#     table des paramètres §2.4 pour la validation C des SET_CONFIG)
#
# Usage :
#   ./tools/generate_config.sh
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

echo "Génération des headers C..."

# 1. Table des paramètres (source unique §2.4) -> shared/config_params.h
python3 shared/config_params.py

# 2. Header de configuration depuis YAML (validé) -> firmware/main/config_generated.h
python3 -c "
import sys
sys.path.insert(0, 'simulator/core')
sys.path.insert(0, 'shared')
from config_loader import load_config, config_to_c_defines

config = load_config()  # validation REQ-SAFE-005 + clamp REQ-SAFE-003 inclus
header = config_to_c_defines(config)

with open('firmware/main/config_generated.h', 'w') as f:
    f.write(header)
print('  OK: firmware/main/config_generated.h')
for w in config.warnings:
    print('  AVERTISSEMENT:', w)
"

# 3. Header de protocole
python3 shared/protocol.py

echo "Terminé."
