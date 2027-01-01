#!/bin/bash
# =============================================================================
# run_qemu.sh — Lance QEMU avec le firmware ESP32 (au premier plan)
# =============================================================================
# Délègue à "idf.py qemu" qui s'occupe de tout :
#   - génère l'image flash fusionnée (bootloader + table de partitions + app)
#   - génère l'image eFuse nécessaire au démarrage
#   - configure la carte réseau OpenEth émulée avec redirection UDP :
#       simulateur -> 127.0.0.1:5000 -> ESP32:5000   (trames capteurs)
#       ESP32 -> 10.0.2.2:5001 -> simulateur          (trames tensions,
#       10.0.2.2 étant la passerelle hôte de QEMU, aucune redirection requise)
#
# Usage :
#   ./tools/run_qemu.sh
#
# Pour quitter : Ctrl+A puis X (ou Ctrl+C)
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# Environnement ESP-IDF (installation EIM ou classique) + commande idf.py
. "$SCRIPT_DIR/idf_env.sh"
if [ -z "$IDF_PATH" ]; then
    echo "ERREUR: ESP-IDF introuvable (IDF_PATH non défini)."
    exit 1
fi

# Vérifier que le firmware est compilé
if [ ! -f "$PROJECT_ROOT/firmware/build/esp32-pmsm-foc.bin" ]; then
    echo "ERREUR: Firmware introuvable. Compilez d'abord avec: make build"
    exit 1
fi

cd "$PROJECT_ROOT/firmware"

echo "Lancement de QEMU (Ctrl+A puis X pour quitter)..."
# -nic user,model=open_eth : carte réseau OpenCores émulée. On la redéfinit
# (idf.py qemu en met une par défaut) pour y ajouter les redirections de port.
# hostfwd=udp:127.0.0.1:5000-:5000 : les trames capteurs envoyées par le
# simulateur sur 127.0.0.1:5000 sont redirigées vers le port 5000 de l'ESP32.
# hostfwd=udp:127.0.0.1:5002-:5002 : les trames de commande (CommandFrame)
# envoyées par l'interface sur 127.0.0.1:5002 sont redirigées vers le port
# 5002 de l'ESP32 (spec §2.5).
# Note : pas de "exec" ici — idf.py est une fonction shell (définie par
# idf_env.sh), et exec ne sait lancer que des programmes externes.
idf.py qemu --qemu-extra-args="-nic user,model=open_eth,hostfwd=udp:127.0.0.1:5000-:5000,hostfwd=udp:127.0.0.1:5002-:5002"
