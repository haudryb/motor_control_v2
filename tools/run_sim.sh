#!/bin/bash
# =============================================================================
# run_sim.sh — Lance le simulateur Python
# =============================================================================
# Raccourci pour lancer l'interface graphique de simulation.
#
# Usage :
#   ./tools/run_sim.sh
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

# Vérifier que la bibliothèque C est compilée
if [ ! -f "simulator/build/libpmsm_sim_shared.so" ]; then
    echo "ERREUR: Bibliothèque C non compilée."
    echo "Exécutez d'abord: ./tools/build_all.sh --skip-firmware"
    exit 1
fi

# Lancer le simulateur
python3 simulator/app.py
