#!/bin/bash
# =============================================================================
# generate_config.sh — Régénère les headers C depuis la configuration YAML
# =============================================================================
# Ce script met à jour les fichiers C générés après modification de
# config/default.yaml ou shared/protocol.py :
#   - firmware/main/config_generated.h  (depuis config/default.yaml)
#   - shared/protocol.h                  (depuis shared/protocol.py)
#
# Usage :
#   ./tools/generate_config.sh
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

echo "Génération des headers C..."

# 1. Header de configuration depuis YAML
python3 -c "
import sys
sys.path.insert(0, 'simulator/core')
from config_loader import load_config, config_to_c_defines

config = load_config()
header = config_to_c_defines(config)

with open('firmware/main/config_generated.h', 'w') as f:
    f.write(header)
print('  OK: firmware/main/config_generated.h')
"

# 2. Header de protocole
python3 shared/protocol.py

echo "Terminé."
