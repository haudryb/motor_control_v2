# =============================================================================
# Makefile — Raccourcis pour les tâches courantes
# =============================================================================
# Usage :
#   make start          Compile puis LANCE TOUT (QEMU + interface)
#   make build          Compile tout (simulateur + firmware)
#   make build-sim      Compile uniquement le simulateur
#   make run            Lance le simulateur
#   make qemu           Lance QEMU manuellement
#   make test           Tests host Unity (C pur) + rapport
#   make test-sim       Scénarios simulation QEMU + rapport consolidé
#   make clean          Nettoie les fichiers de build
#   make generate       Régénère les headers C depuis la config
# =============================================================================

.PHONY: all start build build-sim run qemu test test-sim clean generate help

# Cible par défaut
all: build

# -----------------------------------------------------------------------------
# Lancement complet (recommandé)
# -----------------------------------------------------------------------------

start:
	./start.sh

# -----------------------------------------------------------------------------
# Build
# -----------------------------------------------------------------------------

build:
	./tools/build_all.sh

build-sim:
	./tools/build_all.sh --skip-firmware

# -----------------------------------------------------------------------------
# Exécution
# -----------------------------------------------------------------------------

run:
	./tools/run_sim.sh

qemu:
	./tools/run_qemu.sh

# -----------------------------------------------------------------------------
# Tests (REQ-FONC-010)
# -----------------------------------------------------------------------------
# make test     : tests host Unity (C pur, environnement HOST spec §4.0)
# make test-sim : scénarios simulation contre le firmware réel sous QEMU
#                 (environnement SIM) + rapport consolidé build/test_report.md
#                 et matrice docs/TRACEABILITY.md (toute REQ sans ligne =
#                 échec, spec §4.4)

test:
	./tools/run_tests.sh

test-sim:
	./tools/run_sim_tests.sh

# -----------------------------------------------------------------------------
# Génération de code
# -----------------------------------------------------------------------------

generate:
	./tools/generate_config.sh

# -----------------------------------------------------------------------------
# Nettoyage
# -----------------------------------------------------------------------------

clean:
	rm -rf simulator/build/
	rm -rf firmware/build/
	rm -rf firmware/managed_components/
	rm -rf build/
	rm -f firmware/dependencies.lock
	find . -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
	find . -name "*.pyc" -delete 2>/dev/null || true

# -----------------------------------------------------------------------------
# Aide
# -----------------------------------------------------------------------------

help:
	@echo "Cibles disponibles:"
	@echo "  make start       - Compile puis lance TOUT (QEMU + interface) — recommandé"
	@echo "  make build       - Compile tout (simulateur + firmware ESP32)"
	@echo "  make build-sim   - Compile uniquement le simulateur PC"
	@echo "  make run         - Lance l'interface graphique"
	@echo "  make qemu        - Lance QEMU avec le firmware"
	@echo "  make test        - Tests host Unity (C pur) + rapport"
	@echo "  make test-sim    - Scénarios simulation QEMU + rapport consolidé"
	@echo "  make generate    - Régénère les headers C depuis config/default.yaml"
	@echo "  make clean       - Supprime tous les fichiers de build"
	@echo "  make help        - Affiche cette aide"
