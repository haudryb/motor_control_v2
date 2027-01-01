#!/usr/bin/env python3
# =============================================================================
# app.py — Point d'entrée unique de l'application de simulation FOC
# =============================================================================
# Ce script lance l'interface graphique tout-en-un qui permet de :
#   - Visualiser le moteur en 2D (24 FPS max)
#   - Contrôler la simulation physique
#   - Lancer/arrêter QEMU avec le firmware ESP32
#   - Piloter les consignes moteur
#   - Surveiller la liaison UDP et la télémétrie
#
# Usage :
#   python3 simulator/app.py
#
# Ou depuis la racine du projet :
#   make run          # si Makefile présent
#   ./tools/run_sim.sh
#
# Prérequis :
#   - Python 3.8+ avec PyQt6, pyqtgraph, numpy, pyyaml
#   - Bibliothèque C compilée : cd simulator/build && cmake .. && make
#   - Firmware compilé (pour QEMU) : cd firmware && idf.py build
# =============================================================================

import os
import sys

# Ajouter les répertoires au path Python
script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(script_dir)

sys.path.insert(0, os.path.join(script_dir, "core"))
sys.path.insert(0, os.path.join(script_dir, "ui"))
sys.path.insert(0, os.path.join(project_root, "shared"))


def main() -> int:
    """Point d'entrée principal de l'application.

    Returns:
        int: Code de sortie (0 = succès)
    """
    # Importer PyQt6 ici pour permettre l'affichage d'erreurs propres
    try:
        from PyQt6 import QtWidgets
    except ImportError:
        print("ERREUR: PyQt6 n'est pas installé.")
        print("Installez-le avec: pip install PyQt6 pyqtgraph numpy pyyaml")
        return 1

    # Importer la fenêtre principale
    try:
        from main_window import MainWindow
        from config_loader import load_config
    except ImportError as e:
        print(f"ERREUR: Import impossible: {e}")
        print("Vérifiez que la bibliothèque C est compilée :")
        print("  cd simulator && mkdir -p build && cd build && cmake .. && make")
        return 1

    # Charger la configuration
    try:
        config = load_config()
        print(f"Configuration chargée:")
        print(f"  Moteur: {config.motor.type} ({config.motor.pole_pairs} paires de pôles)")
        print(f"  Ports: ESP={config.network.esp_port}, SIM={config.network.sim_port}")
        print(f"  Affichage: {config.simulation.display_fps} FPS max")
    except Exception as e:
        print(f"ERREUR: Impossible de charger la configuration: {e}")
        return 1

    # Créer l'application Qt
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("Simulation FOC ESP32")

    # Appliquer un style sombre (plus reposant pour les yeux)
    app.setStyle("Fusion")
    dark_palette = QtGui.QPalette()
    dark_palette.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor(53, 53, 53))
    dark_palette.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor(255, 255, 255))
    dark_palette.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor(35, 35, 35))
    dark_palette.setColor(QtGui.QPalette.ColorRole.AlternateBase, QtGui.QColor(53, 53, 53))
    dark_palette.setColor(QtGui.QPalette.ColorRole.ToolTipBase, QtGui.QColor(255, 255, 255))
    dark_palette.setColor(QtGui.QPalette.ColorRole.ToolTipText, QtGui.QColor(255, 255, 255))
    dark_palette.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor(255, 255, 255))
    dark_palette.setColor(QtGui.QPalette.ColorRole.Button, QtGui.QColor(53, 53, 53))
    dark_palette.setColor(QtGui.QPalette.ColorRole.ButtonText, QtGui.QColor(255, 255, 255))
    dark_palette.setColor(QtGui.QPalette.ColorRole.Link, QtGui.QColor(42, 130, 218))
    dark_palette.setColor(QtGui.QPalette.ColorRole.Highlight, QtGui.QColor(42, 130, 218))
    dark_palette.setColor(QtGui.QPalette.ColorRole.HighlightedText, QtGui.QColor(35, 35, 35))
    app.setPalette(dark_palette)

    # Créer et afficher la fenêtre principale
    window = MainWindow(config)
    window.show()

    # Lancer la boucle d'événements Qt
    return app.exec()


if __name__ == "__main__":
    # Import QtGui ici pour éviter une dépendance circulaire
    from PyQt6 import QtGui
    sys.exit(main())
