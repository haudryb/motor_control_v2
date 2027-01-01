# =============================================================================
# main_window.py — Fenêtre principale tout-en-un du simulateur
# =============================================================================
# Cette fenêtre intègre tous les aspects du système dans une seule interface :
#   - Visualisation 2D du moteur (plafonnée à 24 FPS)
#   - Télémétrie en temps réel (courants, vitesse, couple)
#   - Commandes (start/stop/reset, consignes Iq, couple de charge)
#   - Contrôle de QEMU (lancer/arrêter le firmware ESP32)
#   - État de la liaison UDP
#   - Console de logs (sorties QEMU + messages système)
#
# Architecture de threads :
#   ┌─────────────────────────────────────────────────────────────┐
#   │  Thread UI (Qt)                                             │
#   │  - QTimer à 24 FPS pour rafraîchir l'affichage              │
#   │  - Lit le buffer thread-safe du PhysicsEngine               │
#   └─────────────────────────────────────────────────────────────┘
#                            │
#                            ▼
#   ┌─────────────────────────────────────────────────────────────┐
#   │  Thread Physique (PhysicsEngine)                            │
#   │  - Boucle à haute fréquence (10 kHz)                        │
#   │  - Intègre le modèle moteur C                               │
#   │  - Envoie les sensors via UDP                               │
#   └─────────────────────────────────────────────────────────────┘
#                            │
#                            ▼
#   ┌─────────────────────────────────────────────────────────────┐
#   │  Thread Réception UDP (UdpLink)                             │
#   │  - Écoute les tensions de l'ESP32                           │
#   │  - Met à jour les tensions courantes                        │
#   └─────────────────────────────────────────────────────────────┘
#                            │
#                            ▼
#   ┌─────────────────────────────────────────────────────────────┐
#   │  Processus QEMU (QemuManager)                               │
#   │  - Fait tourner le firmware ESP32                           │
#   │  - Communique en UDP avec le simulateur                     │
#   └─────────────────────────────────────────────────────────────┘
# =============================================================================

import os
import sys
import time
from typing import Optional

from PyQt6 import QtWidgets, QtCore, QtGui

# Imports locaux — ajuster le path si nécessaire
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "shared"))

from config_loader import load_config, AppConfig
from motor_model import MotorModel, MotorSnapshot
from udp_link import UdpLink, LinkState
from physics_engine import PhysicsEngine
from qemu_manager import QemuManager
from protocol import SensorFrame, VoltageFrame

from motor_view import MotorView
from telemetry_panel import TelemetryPanel, LinkStatusPanel
from control_panel import ControlPanel


class MainWindow(QtWidgets.QMainWindow):
    """Fenêtre principale de l'application de simulation FOC.

    Cette fenêtre orchestre tous les composants :
      - MotorView : visualisation 2D du moteur
      - TelemetryPanel : affichage des grandeurs physiques
      - ControlPanel : boutons et consignes
      - LinkStatusPanel : état de la connexion UDP
      - QemuManager : contrôle du processus QEMU
      - PhysicsEngine : simulation physique en thread dédié
      - UdpLink : communication avec le firmware

    Le rafraîchissement de l'affichage est géré par un QTimer à la
    fréquence configurée (24 FPS par défaut), découplé de la physique
    qui tourne dans son propre thread à haute fréquence.
    """

    # Signaux internes : marshaller les logs et états venant des threads
    # (QEMU, UDP) vers le thread UI — les widgets Qt ne sont pas thread-safe.
    _log_signal = QtCore.pyqtSignal(str)
    _qemu_state_signal = QtCore.pyqtSignal(bool)

    def __init__(self, config: Optional[AppConfig] = None):
        """Initialise la fenêtre principale.

        Args:
            config: Configuration de l'application.
                    Si None, charge config/default.yaml automatiquement.
        """
        super().__init__()

        # Charger la configuration
        self.config = config or load_config()

        # --- Initialiser les composants métier ---
        self._init_components()

        # --- Construire l'interface graphique ---
        self._init_ui()

        # --- Connecter les signaux ---
        self._connect_signals()

        # --- QEMU déjà lancé (par ./start.sh) ? L'adopter et démarrer la
        # simulation automatiquement pour un lancement en zéro clic.
        if self.qemu_manager.adopt_existing():
            self.log("[QEMU] Firmware déjà en cours d'exécution (lancé par start.sh)")
            self._on_start_simulation()

        # --- Timer d'affichage (découplé de la physique) ---
        # L'affichage est plafonné à display_fps (24 par défaut) car
        # l'œil humain ne perçoit pas au-delà. Cela économise du CPU.
        self._display_timer = QtCore.QTimer(self)
        self._display_timer.timeout.connect(self._on_display_tick)
        display_interval_ms = int(1000 / self.config.simulation.display_fps)
        self._display_timer.start(display_interval_ms)

        self.setWindowTitle("Simulation FOC — ESP32 PMSM")
        self.resize(1200, 800)

    # -------------------------------------------------------------------------
    # Initialisation des composants métier
    # -------------------------------------------------------------------------

    def _init_components(self) -> None:
        """Crée et initialise les composants métier (modèle, UDP, physique, QEMU)."""
        cfg = self.config

        # --- Modèle moteur ---
        # Paramètres issus de config/default.yaml
        self.motor_model = MotorModel(
            R=cfg.motor.R,
            L=cfg.motor.L,
            Phi_m=cfg.motor.Phi_m,
            pole_pairs=cfg.motor.pole_pairs,
            J=cfg.motor.J,
            B=cfg.motor.B,
        )

        # --- Liaison UDP ---
        # Le simulateur écoute sur sim_port et envoie vers esp_port
        # L'adresse distante dépend du mode :
        #   - QEMU local : 127.0.0.1 (QEMU redirige les ports)
        #   - ESP32 réel : l'IP de l'ESP32 sur le réseau
        self.udp_link = UdpLink(
            local_port=cfg.network.sim_port,
            remote_host="127.0.0.1",  # QEMU sur la même machine
            remote_port=cfg.network.esp_port,
            timeout_seconds=2.0,
        )

        # --- Moteur physique ---
        self.physics_engine = PhysicsEngine(
            model=self.motor_model,
            link=self.udp_link,
            physics_dt=cfg.simulation.physics_dt,
            substeps_per_frame=cfg.simulation.substeps_per_frame,
            load_torque=cfg.simulation.load_torque,
        )

        # --- Gestionnaire QEMU ---
        # Construire le chemin absolu vers le firmware
        project_root = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)
        )))
        firmware_path = os.path.join(project_root, cfg.qemu.firmware_path)

        self.qemu_manager = QemuManager(
            executable=cfg.qemu.executable,
            firmware_path=firmware_path,
            machine=cfg.qemu.machine,
            extra_args=cfg.qemu.extra_args,
        )

    # -------------------------------------------------------------------------
    # Construction de l'interface graphique
    # -------------------------------------------------------------------------

    def _init_ui(self) -> None:
        """Construit l'arborescence des widgets."""
        # Widget central avec layout principal
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        main_layout = QtWidgets.QHBoxLayout(central)

        # --- Colonne gauche : visualisation + télémétrie ---
        left_panel = QtWidgets.QWidget()
        left_layout = QtWidgets.QVBoxLayout(left_panel)

        # Vue moteur (prendre l'espace disponible)
        self.motor_view = MotorView()
        left_layout.addWidget(self.motor_view, stretch=3)

        # Panel télémétrie
        self.telemetry_panel = TelemetryPanel()
        left_layout.addWidget(self.telemetry_panel, stretch=1)

        main_layout.addWidget(left_panel, stretch=2)

        # --- Colonne droite : commandes + état + logs ---
        right_panel = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right_panel)
        right_panel.setMaximumWidth(350)

        # Panel de commandes
        self.control_panel = ControlPanel(
            iq_reference=self.config.control.Iq_reference,
            load_torque=self.config.simulation.load_torque,
        )
        right_layout.addWidget(self.control_panel)

        # Panel état liaison
        self.link_status_panel = LinkStatusPanel()
        right_layout.addWidget(self.link_status_panel)

        # Console de logs
        log_group = QtWidgets.QGroupBox("Console")
        log_layout = QtWidgets.QVBoxLayout(log_group)
        self.log_output = QtWidgets.QPlainTextEdit()
        self.log_output.setReadOnly(True)
        self.log_output.setMaximumBlockCount(1000)  # Limiter la mémoire
        self.log_output.setStyleSheet(
            "background-color: #1e1e1e; color: #d4d4d4; "
            "font-family: monospace; font-size: 11px;"
        )
        log_layout.addWidget(self.log_output)
        right_layout.addWidget(log_group, stretch=1)

        main_layout.addWidget(right_panel, stretch=1)

        # --- Barre de statut ---
        self.statusBar().showMessage("Prêt")

    # -------------------------------------------------------------------------
    # Connexion des signaux
    # -------------------------------------------------------------------------

    def _connect_signals(self) -> None:
        """Connecte les signaux Qt aux slots correspondants."""
        # --- Boutons simulation ---
        self.control_panel.start_clicked.connect(self._on_start_simulation)
        self.control_panel.stop_clicked.connect(self._on_stop_simulation)
        self.control_panel.reset_clicked.connect(self._on_reset_simulation)

        # --- Consignes ---
        self.control_panel.iq_changed.connect(self._on_iq_changed)
        self.control_panel.load_torque_changed.connect(self._on_load_torque_changed)

        # --- Boutons QEMU ---
        self.control_panel.qemu_start_clicked.connect(self._on_qemu_start)
        self.control_panel.qemu_stop_clicked.connect(self._on_qemu_stop)

        # --- Marshaller logs/états des threads vers le thread UI ---
        self._log_signal.connect(self._append_log_ui)
        self._qemu_state_signal.connect(self._on_qemu_state_ui)

        # --- Callbacks UDP ---
        # UdpLink expose des callbacks Python simples (pas des signaux Qt) :
        # on les affecte directement, comme le fait PhysicsEngine.
        self.udp_link.on_state_changed = self._on_link_state_changed

        # --- Callbacks QEMU ---
        self.qemu_manager.on_output = self._on_qemu_output
        self.qemu_manager.on_state_changed = self._on_qemu_state_changed

    # -------------------------------------------------------------------------
    # Timer d'affichage (thread UI, 24 FPS)
    # -------------------------------------------------------------------------

    def _on_display_tick(self) -> None:
        """Appelé périodiquement par le QTimer pour rafraîchir l'affichage.

        Cette méthode s'exécute dans le thread UI à la fréquence configurée
        (24 FPS par défaut). Elle :
          1. Lit l'état courant du moteur depuis le buffer thread-safe
          2. Met à jour la vue 2D (angle rotor)
          3. Met à jour le panel de télémétrie
          4. Met à jour l'état de la liaison UDP

        Le découplage avec la physique (qui tourne à 10 kHz dans un thread
        séparé) garantit que l'affichage ne ralenti jamais la simulation.
        """
        # Lire l'état courant (thread-safe)
        snapshot = self.physics_engine.get_snapshot()
        theta_m = self.physics_engine.get_theta_m_display()

        # Mettre à jour la vue 2D
        self.motor_view.set_rotor_angle(theta_m)

        # Mettre à jour la télémétrie
        self.telemetry_panel.update_values(snapshot)

        # Mettre à jour l'état de la liaison
        link_state = self.udp_link.state
        remote_info = f"{self.udp_link.remote_host}:{self.udp_link.remote_port}"
        self.link_status_panel.update_state(link_state, remote_info)

        # Mettre à jour la barre de statut
        if self.physics_engine.is_running:
            sim_time = self.physics_engine.simulated_time
            step_count = self.physics_engine.step_count
            self.statusBar().showMessage(
                f"Simulation: {sim_time:.2f}s simulées | "
                f"{step_count} pas | "
                f"Vitesse: {snapshot.omega_rpm:.1f} tr/min"
            )

    # -------------------------------------------------------------------------
    # Slots — Commandes simulation
    # -------------------------------------------------------------------------

    def _on_start_simulation(self) -> None:
        """Démarre la simulation physique et la liaison UDP."""
        self.log("[SIM] Démarrage de la simulation...")

        # Démarrer la liaison UDP si ce n'est pas déjà fait
        if self.udp_link.state == LinkState.DISCONNECTED:
            try:
                self.udp_link.start()
                self.log(f"[UDP] Écoute sur le port {self.config.network.sim_port}")
            except OSError as e:
                self.log(f"[UDP] Erreur: {e}")
                return

        # Démarrer le moteur physique
        self.physics_engine.start()
        self.control_panel.set_simulation_running(True)
        self.log("[SIM] Simulation démarrée")

    def _on_stop_simulation(self) -> None:
        """Arrête la simulation physique."""
        self.log("[SIM] Arrêt de la simulation...")
        self.physics_engine.stop()
        self.control_panel.set_simulation_running(False)
        self.log("[SIM] Simulation arrêtée")

    def _on_reset_simulation(self) -> None:
        """Réinitialise le moteur (arrêt + remise à zéro)."""
        self.log("[SIM] Réinitialisation du moteur...")
        self.physics_engine.reset()
        self.log("[SIM] Moteur réinitialisé")

    def _on_iq_changed(self, value: float) -> None:
        """Appelé quand la consigne Iq est modifiée.

        Note:
            Dans cette version, la consigne Iq est côté firmware ESP32.
            Pour la modifier à chaud, il faudrait un canal de communication
            dédié (non implémenté). Ce signal est donc journalisé mais
            n'a pas d'effet direct sur le firmware en cours d'exécution.

        Args:
            value: Nouvelle consigne Iq en A
        """
        self.log(f"[CFG] Consigne Iq: {value:.2f} A (à appliquer côté firmware)")

    def _on_load_torque_changed(self, value: float) -> None:
        """Appelé quand le couple de charge est modifié.

        Args:
            value: Nouveau couple de charge en N.m
        """
        self.physics_engine.load_torque = value
        self.log(f"[CFG] Couple de charge: {value:.2f} N.m")

    # -------------------------------------------------------------------------
    # Slots — Contrôle QEMU
    # -------------------------------------------------------------------------

    def _on_qemu_start(self) -> None:
        """Lance le processus QEMU avec le firmware."""
        self.log("[QEMU] Lancement de QEMU...")

        if not os.path.isfile(self.qemu_manager.firmware_path):
            self.log(f"[QEMU] ERREUR: Firmware introuvable: {self.qemu_manager.firmware_path}")
            self.log("[QEMU] Compilez d'abord le firmware avec: cd firmware && idf.py build")
            return

        if self.qemu_manager.start():
            self.control_panel.set_qemu_running(True)
        else:
            self.log("[QEMU] Échec du lancement")

    def _on_qemu_stop(self) -> None:
        """Arrête le processus QEMU."""
        self.log("[QEMU] Arrêt de QEMU...")
        self.qemu_manager.stop()
        self.control_panel.set_qemu_running(False)

    def _on_qemu_output(self, line: str) -> None:
        """Appelé pour chaque ligne de sortie de QEMU.

        Args:
            line: Ligne de texte provenant de QEMU
        """
        # Les appels depuis le thread QEMU doivent être marshallés vers le thread UI
        # via un signal Qt (thread-safe)
        self._append_log_safe(line)

    def _on_qemu_state_changed(self, running: bool) -> None:
        """Appelé quand l'état de QEMU change (depuis le thread QEMU).

        Args:
            running: True si QEMU vient de démarrer, False s'il s'est arrêté
        """
        # Marshaller vers le thread UI (les widgets Qt ne sont pas thread-safe)
        self._qemu_state_signal.emit(running)

    def _on_qemu_state_ui(self, running: bool) -> None:
        """Met à jour le panel de contrôle (exécuté dans le thread UI).

        Args:
            running: True si QEMU est en cours, False sinon
        """
        self.control_panel.set_qemu_running(running)

    # -------------------------------------------------------------------------
    # Slots — État liaison UDP
    # -------------------------------------------------------------------------

    def _on_link_state_changed(self, state: str) -> None:
        """Appelé quand l'état de la liaison UDP change.

        Args:
            state: Nouvel état (LinkState.*)
        """
        self._append_log_safe(f"[UDP] État: {state}")

    # -------------------------------------------------------------------------
    # Utilitaires de logging
    # -------------------------------------------------------------------------

    def log(self, message: str) -> None:
        """Ajoute un message à la console (depuis le thread UI).

        Args:
            message: Message à afficher
        """
        timestamp = time.strftime("%H:%M:%S")
        self.log_output.appendPlainText(f"[{timestamp}] {message}")

    def _append_log_safe(self, message: str) -> None:
        """Ajoute un message à la console depuis n'importe quel thread.

        Émet un signal Qt : la connexion est mise en file d'attente et
        l'ajout effectif est exécuté dans le thread UI (thread-safe).

        Args:
            message: Message à afficher
        """
        self._log_signal.emit(message)

    def _append_log_ui(self, message: str) -> None:
        """Ajoute un message à la console (exécuté dans le thread UI).

        Args:
            message: Message à afficher
        """
        timestamp = time.strftime("%H:%M:%S")
        self.log_output.appendPlainText(f"[{timestamp}] {message}")

    # -------------------------------------------------------------------------
    # Cycle de vie de la fenêtre
    # -------------------------------------------------------------------------

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        """Appelé à la fermeture de la fenêtre.

        Arrête proprement tous les composants (physique, UDP, QEMU).

        Args:
            event: Événement de fermeture Qt
        """
        self.log("[APP] Fermeture de l'application...")

        # Arrêter la simulation
        self.physics_engine.stop()

        # Arrêter la liaison UDP
        self.udp_link.stop()

        # Arrêter QEMU
        self.qemu_manager.stop()

        self.log("[APP] Au revoir !")
        event.accept()
