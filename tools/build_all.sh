#!/bin/bash
# =============================================================================
# build_all.sh — Script de build unifié pour tout le projet
# =============================================================================
# Ce script compile dans l'ordre :
#   1. La bibliothèque C partagée pour le simulateur PC (.so)
#   2. Le header de configuration C depuis le YAML
#   3. Le header de protocole C depuis protocol.py
#   4. Le firmware ESP32 (nécessite ESP-IDF)
#
# Usage :
#   ./tools/build_all.sh [--skip-firmware]
#
# Options :
#   --skip-firmware  Ne compile pas le firmware ESP32 (utile si ESP-IDF
#                    n'est pas installé ou si on ne travaille que sur le sim)
# =============================================================================

set -e  # Arrêter sur première erreur

# Couleurs pour les messages
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Répertoire racine du projet
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

cd "$PROJECT_ROOT"

echo -e "${GREEN}=== Build du projet motor_control v2 ===${NC}"
echo "Répertoire: $PROJECT_ROOT"
echo ""

# Parse des arguments
SKIP_FIRMWARE=false
for arg in "$@"; do
    case $arg in
        --skip-firmware)
            SKIP_FIRMWARE=true
            ;;
    esac
done

# -----------------------------------------------------------------------------
# Étape 1 : Bibliothèque C partagée pour le simulateur
# -----------------------------------------------------------------------------
echo -e "${YELLOW}[1/4] Compilation de la bibliothèque C pour le simulateur...${NC}"
cd "$PROJECT_ROOT/simulator"
mkdir -p build
cd build
cmake .. -DCMAKE_BUILD_TYPE=Release
make -j$(nproc)
echo -e "${GREEN}   OK: libpmsm_sim_shared.so générée${NC}"
echo ""

# -----------------------------------------------------------------------------
# Étape 2 : Header de configuration C depuis YAML
# -----------------------------------------------------------------------------
echo -e "${YELLOW}[2/4] Génération du header de configuration C...${NC}"
cd "$PROJECT_ROOT"
python3 -c "
import sys
sys.path.insert(0, 'simulator/core')
from config_loader import load_config, config_to_c_defines

config = load_config()
header = config_to_c_defines(config)

output_path = 'firmware/main/config_generated.h'
with open(output_path, 'w') as f:
    f.write(header)
print(f'   OK: {output_path} généré')
"
echo ""

# -----------------------------------------------------------------------------
# Étape 3 : Header de protocole C
# -----------------------------------------------------------------------------
echo -e "${YELLOW}[3/4] Génération du header de protocole C...${NC}"
cd "$PROJECT_ROOT"
python3 shared/protocol.py
echo ""

# -----------------------------------------------------------------------------
# Étape 4 : Firmware ESP32 (optionnel)
# -----------------------------------------------------------------------------
if [ "$SKIP_FIRMWARE" = false ]; then
    echo -e "${YELLOW}[4/4] Compilation du firmware ESP32...${NC}"

    # Charger l'environnement ESP-IDF si nécessaire (EIM ou installation
    # classique) et rendre idf.py utilisable en script non interactif.
    . "$SCRIPT_DIR/idf_env.sh"

    if [ -z "$IDF_PATH" ]; then
        echo -e "${RED}   ERREUR: ESP-IDF introuvable (IDF_PATH non défini).${NC}"
        echo "   Installez ESP-IDF (EIM ou installation classique), ou utilisez"
        echo "   --skip-firmware pour ignorer cette étape."
        exit 1
    fi

    cd "$PROJECT_ROOT/firmware"
    idf.py build
    echo -e "${GREEN}   OK: Firmware compilé${NC}"
else
    echo -e "${YELLOW}[4/4] Firmware ESP32 ignoré (--skip-firmware)${NC}"
fi

echo ""
echo -e "${GREEN}=== Build terminé avec succès ===${NC}"
echo ""
echo "Pour lancer le simulateur:"
echo "  python3 simulator/app.py"
echo ""
echo "Pour lancer QEMU manuellement:"
echo "  ./tools/run_qemu.sh"
