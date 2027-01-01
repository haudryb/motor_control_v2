#!/bin/bash
# =============================================================================
# run_sim_tests.sh — Lance les scénarios simulation (make test-sim)
# =============================================================================
# Exécute tests/sim/run_sim_tests.py : scénarios Python-level puis scénarios
# QEMU contre le firmware réel, puis génère le rapport consolidé
# build/test_report.md et docs/TRACEABILITY.md.
#
# Prérequis : firmware et bibliothèque simulateur compilés (make build).
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

# Environnement propre (LD_LIBRARY_PATH de l'IDE peut casser python/gcc)
unset LD_LIBRARY_PATH

if [ ! -f firmware/build/esp32-pmsm-foc.bin ]; then
    echo "ERREUR: firmware non compilé. Lancez: make build"
    exit 1
fi
if [ ! -f simulator/build/libpmsm_sim_shared.so ]; then
    echo "ERREUR: bibliothèque simulateur non compilée. Lancez: make build-sim"
    exit 1
fi

python3 tests/sim/run_sim_tests.py
