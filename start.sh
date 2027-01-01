#!/bin/bash
# =============================================================================
# start.sh — LANCE TOUT LE SYSTÈME EN UNE COMMANDE
# =============================================================================
#   1. Compile le simulateur et le firmware (incrémental si déjà compilé)
#   2. Lance QEMU avec le firmware ESP32 en arrière-plan (journal: qemu.log)
#   3. Ouvre l'interface de simulation (la simulation démarre toute seule
#      si QEMU vient d'être lancé ici)
#
# Usage :
#   ./start.sh              # compilation + QEMU + interface
#   ./start.sh --no-build   # sans recompiler (si rien n'a changé)
#
# Pour TOUT arrêter : fermer la fenêtre de l'interface (ou Ctrl+C ici).
# QEMU est alors arrêté automatiquement.
# =============================================================================

set -e

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_ROOT"

DO_BUILD=true
for arg in "$@"; do
    case $arg in
        --no-build) DO_BUILD=false ;;
        *) echo "Option inconnue: $arg (options: --no-build)"; exit 1 ;;
    esac
done

# Motif identifiant le QEMU de CE projet (son image flash dédiée)
QEMU_PATTERN="qemu-system-xtensa.*qemu_flash\\.bin"

# Arrêter QEMU à la sortie du script (fenêtre fermée, Ctrl+C, erreur...)
# Le piège INT/TERM fait passer par "exit" pour garantir l'exécution du
# piège EXIT (bash ne l'exécute pas sur un signal non trappé).
trap 'exit 0' INT TERM
trap 'pkill -TERM -f "$QEMU_PATTERN" 2>/dev/null || true' EXIT

# --- 1. Compilation ---------------------------------------------------------
if [ "$DO_BUILD" = true ]; then
    echo "=== [1/3] Compilation (simulateur + firmware) ==="
    ./tools/build_all.sh
    echo ""
else
    echo "=== [1/3] Compilation ignorée (--no-build) ==="
fi

if [ ! -f simulator/build/libpmsm_sim_shared.so ]; then
    echo "ERREUR: bibliothèque du simulateur manquante. Lancez: make build"
    exit 1
fi
if [ ! -f firmware/build/esp32-pmsm-foc.bin ]; then
    echo "ERREUR: firmware manquant. Lancez: make build"
    exit 1
fi

# --- 2. QEMU (firmware ESP32) ------------------------------------------------
if pgrep -f "$QEMU_PATTERN" > /dev/null 2>&1; then
    echo "=== [2/3] QEMU déjà en cours d'exécution ==="
else
    echo "=== [2/3] Lancement de QEMU (firmware ESP32) ==="
    nohup ./tools/run_qemu.sh > qemu.log 2>&1 &
    QEMU_JOB=$!
    echo "    Journal QEMU: $PROJECT_ROOT/qemu.log"

    # Attendre que le firmware ait fini de démarrer (boot + DHCP + HAL).
    # Note : idf.py qemu passe d'abord par une phase de build (~15 s) avant
    # de lancer QEMU — on surveille donc le job lui-même, pas encore le
    # processus qemu-system-xtensa.
    echo -n "    Démarrage du firmware"
    READY=false
    for _ in $(seq 1 60); do
        if grep -q "Système démarré" qemu.log 2>/dev/null; then
            READY=true
            break
        fi
        if ! kill -0 "$QEMU_JOB" 2>/dev/null; then
            echo ""
            echo "ERREUR: le lancement de QEMU a échoué. Voir qemu.log"
            exit 1
        fi
        echo -n "."
        sleep 1
    done
    if [ "$READY" = true ]; then
        echo " — prêt"
    else
        echo ""
        echo "ATTENTION: délai d'attente dépassé, le firmware continue de démarrer."
        echo "           Suivez qemu.log pour vérifier."
    fi
fi

# --- 3. Interface de simulation ----------------------------------------------
echo "=== [3/3] Ouverture de l'interface de simulation ==="
echo "    Fermer la fenêtre arrête tout (interface + QEMU)."
python3 simulator/app.py
