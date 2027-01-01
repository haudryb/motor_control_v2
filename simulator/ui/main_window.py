# =============================================================================
# main_window.py — Fenêtre principale tout-en-un du simulateur
# =============================================================================
# Cette fenêtre intègre tous les aspects du système dans une seule interface :
#   - Visualisation 2D du moteur (plafonnée à 24 FPS)
#   - Télémétrie en temps réel (courants, vitesse, couple) + valeurs firmware
#   - Commandes simulation (start/stop/reset) et COMMANDES MOTEUR firmware
#     (ARM/DISARM/START/STOP/ACK — REQ-FONC-006)
#   - Machine à états du firmware en temps réel (REQ-FONC-007)
#   - Configuration à chaud firmware + simulateur (REQ-FONC-005)
#   - Historisation télémétrie + export CSV (REQ-FONC-004)
#   - Journal de configuration persistant (REQ-FONC-008)
#   - Contrôle de QEMU (lancer/arrêter le firmware ESP32)
#   - État de la liaison UDP
#   - Console de logs (sorties QEMU + messages système)
#   - Heartbeat périodique ~150 ms tant que la liaison UDP est active
#     (REQ-SAFE-004 : sans heartbeat, le deadman ramène le moteur en IDLE)
#
# Architecture de threads :
#   ┌─────────────────────────────────────────────────────────────┐
#   │  Thread UI (Qt)                                             │
#   │  - QTimer à 24 FPS pour rafraîchir l'affichage              │
#   │  - QTimer heartbeat 150 ms (REQ-SAFE-004)                   │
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
#   │  - Démultiplexe par taille : tensions (12o), StatusFrame    │
#   │    (48o), ConfigApplyResult (24o)                           │
#   │  - StatusFrame/ConfigApplyResult marshallés vers le thread  │
#   │    UI par signaux Qt                                        │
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
from typing import List, Optional, Tuple

from PyQt6 import QtWidgets, QtCore, QtGui

# Imports locaux — ajuster le path si nécessaire
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "shared"))

from config_loader import load_config, AppConfig
from motor_model import MotorModel, MotorSnapshot
from udp_link import UdpLink, LinkState
from physics_engine import PhysicsEngine
from qemu_manager import QemuManager
from command_client import CommandClient
from config_journal import ConfigJournal
from telemetry_logger import TelemetryLogger
from config_validator import set_path
from protocol import SensorFrame, VoltageFrame, ConfigStatus, StatusFrame, ConfigApplyResult
import config_params as cp

from motor_view import MotorView
from telemetry_panel import TelemetryPanel, LinkStatusPanel
from control_panel import ControlPanel
from state_panel import StateMachinePanel, config_reason_message
from config_panel import HotConfigPanel


class MainWindow(QtWidgets.QMainWindow):
    """Fenêtre principale de l'application de simulation FOC.

    Cette fenêtre orchestre tous les composants :
      - MotorView : visualisation 2D du moteur
      - TelemetryPanel : affichage des grandeurs physiques (+ firmware)
      - ControlPanel : boutons simulation + commandes moteur firmware
      - StateMachinePanel : machine à états du firmware (REQ-FONC-007)
      - HotConfigPanel : configuration à chaud (REQ-FONC-005)
      - LinkStatusPanel : état de la connexion UDP
      - QemuManager : contrôle du processus QEMU
      - PhysicsEngine : simulation physique en thread dédié
      - UdpLink : communication avec le firmware (capteurs + télémétrie)
      - CommandClient : envoi des commandes vers le port esp_cmd_port
      - ConfigJournal : journal persistant des configs (REQ-FONC-008)
      - TelemetryLogger : historisation + export CSV (REQ-FONC-004)

    Le rafraîchissement de l'affichage est géré par un QTimer à la
    fréquence configurée (24 FPS par défaut), découplé de la physique
    qui tourne dans son propre thread à haute fréquence.
    """

    # Signaux internes : marshaller les logs, états et trames venant des
    # threads (QEMU, UDP) vers le thread UI — les widgets Qt ne sont pas
    # thread-safe.
    _log_signal = QtCore.pyqtSignal(str)
    _qemu_state_signal = QtCore.pyqtSignal(bool)
    _status_signal = QtCore.pyqtSignal(object)        # StatusFrame
    _config_result_signal = QtCore.pyqtSignal(object)  # ConfigApplyResult

    # Période du heartbeat interface → firmware (REQ-SAFE-004 : doit rester
    # bien en dessous de control.deadman_timeout_ms, 500 ms par défaut)
    HEARTBEAT_PERIOD_MS = 150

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

        # --- Timer heartbeat (REQ-SAFE-004) : démarré avec la liaison UDP,
        # créé AVANT l'adoption QEMU car _on_start_simulation peut être
        # appelé immédiatement ci-dessous.
        self._heartbeat_timer = QtCore.QTimer(self)
        self._heartbeat_timer.timeout.connect(self._on_heartbeat_tick)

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

        # --- Journaliser l'application initiale de la config (REQ-FONC-008) ---
        self.config_journal.log_startup(self.config)
        self.log(f"[CFG] Configuration initiale journalisée dans "
                 f"{self.config_journal.filepath}")

        # --- Afficher les warnings de validation de config au démarrage ---
        for warning in self.config.warnings:
            self.log(f"[CFG] AVERTISSEMENT validation : {warning}")

        self.setWindowTitle("Simulation FOC — ESP32 PMSM")
        self.resize(1200, 800)

    # -------------------------------------------------------------------------
    # Initialisation des composants métier
    # -------------------------------------------------------------------------

    def _init_components(self) -> None:
        """Crée et initialise les composants métier (modèle, UDP, physique, QEMU)."""
        cfg = self.config

        # Racine du projet (pour les fichiers persistants : journal, CSV)
        self._project_root = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))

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
            remote_cmd_port=cfg.network.esp_cmd_port,  # port commandes (5002)
        )

        # --- Moteur physique ---
        self.physics_engine = PhysicsEngine(
            model=self.motor_model,
            link=self.udp_link,
            physics_dt=cfg.simulation.physics_dt,
            substeps_per_frame=cfg.simulation.substeps_per_frame,
            load_torque=cfg.simulation.load_torque,
        )

        # --- Client de commandes vers le firmware (REQ-FONC-006) ---
        # Socket UDP d'émission dédié vers 127.0.0.1:esp_cmd_port
        self.command_client = CommandClient(
            remote_host="127.0.0.1",
            remote_port=cfg.network.esp_cmd_port,
        )

        # --- Journal de configuration persistant (REQ-FONC-008) ---
        self.config_journal = ConfigJournal(
            os.path.join(self._project_root, "config_journal.log"))

        # --- Historisation télémétrie + export CSV (REQ-FONC-004) ---
        self.telemetry_logger = TelemetryLogger()

        # Changements firmware envoyés, en attente du ConfigApplyResult
        # (pour journaliser AVANT/APRÈS à la confirmation, REQ-FONC-008)
        self._pending_fw_changes: List[Tuple[str, object, object, str]] = []

        # --- Gestionnaire QEMU ---
        # Construire le chemin absolu vers le firmware
        firmware_path = os.path.join(self._project_root, cfg.qemu.firmware_path)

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

        # --- Colonne droite : commandes + état + config + logs ---
        right_panel = QtWidgets.QWidget()
        right_layout = QtWidgets.QVBoxLayout(right_panel)
        right_panel.setMaximumWidth(430)

        # Panel de commandes (simulation + moteur firmware)
        self.control_panel = ControlPanel(
            iq_reference=self.config.control.Iq_reference,
            load_torque=self.config.simulation.load_torque,
        )
        right_layout.addWidget(self.control_panel)

        # Panel machine à états firmware (REQ-FONC-007)
        self.state_panel = StateMachinePanel()
        right_layout.addWidget(self.state_panel)

        # Panel état liaison
        self.link_status_panel = LinkStatusPanel()
        right_layout.addWidget(self.link_status_panel)

        # Panel configuration à chaud (REQ-FONC-005) dans une zone défilante
        self.config_panel = HotConfigPanel(
            current_raw=self.config.raw,
            send_batch=self.command_client.set_config_batch,
            apply_local=self._apply_simulator_params,
        )
        config_scroll = QtWidgets.QScrollArea()
        config_scroll.setWidgetResizable(True)
        config_scroll.setWidget(self.config_panel)
        right_layout.addWidget(config_scroll, stretch=1)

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
        # --- Boutons simulation (signaux préfixés simulation_) ---
        self.control_panel.simulation_start_clicked.connect(self._on_start_simulation)
        self.control_panel.simulation_stop_clicked.connect(self._on_stop_simulation)
        self.control_panel.simulation_reset_clicked.connect(self._on_reset_simulation)

        # --- Boutons COMMANDE MOTEUR firmware (REQ-FONC-006) ---
        self.control_panel.arm_clicked.connect(self._on_arm)
        self.control_panel.disarm_clicked.connect(self._on_disarm)
        self.control_panel.start_clicked.connect(self._on_motor_start)
        self.control_panel.stop_clicked.connect(self._on_motor_stop)
        self.control_panel.ack_clicked.connect(self._on_ack)

        # --- Consignes ---
        self.control_panel.iq_changed.connect(self._on_iq_changed)
        self.control_panel.load_torque_changed.connect(self._on_load_torque_changed)

        # --- Boutons QEMU ---
        self.control_panel.qemu_start_clicked.connect(self._on_qemu_start)
        self.control_panel.qemu_stop_clicked.connect(self._on_qemu_stop)

        # --- Configuration à chaud et export CSV ---
        self.config_panel.config_applied.connect(self._on_config_applied)
        self.telemetry_panel.export_csv_clicked.connect(self._on_export_csv)

        # --- Marshaller logs/états/trames des threads vers le thread UI ---
        self._log_signal.connect(self._append_log_ui)
        self._qemu_state_signal.connect(self._on_qemu_state_ui)
        self._status_signal.connect(self._on_status_ui)
        self._config_result_signal.connect(self._on_config_result_ui)

        # --- Callbacks UDP ---
        # UdpLink expose des callbacks Python simples (pas des signaux Qt) :
        # on les affecte directement, comme le fait PhysicsEngine.
        # NOTE : on_voltage_received appartient à PhysicsEngine (Ne PAS
        # l'écraser ici) ; on ne prend que les NOUVEAUX callbacks.
        self.udp_link.on_state_changed = self._on_link_state_changed
        self.udp_link.on_status_received = self._on_status_received
        self.udp_link.on_config_result = self._on_config_result_received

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
    # Heartbeat périodique (REQ-SAFE-004)
    # -------------------------------------------------------------------------

    def _on_heartbeat_tick(self) -> None:
        """Émet un heartbeat vers le firmware tant que la liaison UDP est active.

        REQ-SAFE-004 : sans trame de commande valide (consigne ou heartbeat)
        pendant deadman_timeout_ms, le firmware ramène le moteur en IDLE.
        """
        if self.udp_link.state == LinkState.DISCONNECTED:
            self._heartbeat_timer.stop()
            return
        self.command_client.heartbeat()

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

        # Heartbeat périodique tant que la liaison UDP est active (REQ-SAFE-004)
        if not self._heartbeat_timer.isActive():
            self._heartbeat_timer.start(self.HEARTBEAT_PERIOD_MS)
            self.log(f"[CMD] Heartbeat activé ({self.HEARTBEAT_PERIOD_MS} ms, REQ-SAFE-004)")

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
            La consigne Iq est côté firmware ESP32 : elle est envoyée par
            SET_IQ via le bouton « START (Iq) » du groupe Commande moteur
            (REQ-FONC-006), ou à chaud par SET_CONFIG (panneau config).

        Args:
            value: Nouvelle consigne Iq en A
        """
        self.log(f"[CFG] Consigne Iq: {value:.2f} A "
                 f"(envoyée au firmware via START / SET_CONFIG)")

    def _on_load_torque_changed(self, value: float) -> None:
        """Appelé quand le couple de charge est modifié.

        Args:
            value: Nouveau couple de charge en N.m
        """
        self.physics_engine.load_torque = value
        self.log(f"[CFG] Couple de charge: {value:.2f} N.m")

    # -------------------------------------------------------------------------
    # Slots — Commandes moteur firmware (REQ-FONC-006)
    # -------------------------------------------------------------------------

    def _send_motor_cmd(self, name: str, sent: bool) -> None:
        """Journalise le résultat d'envoi d'une commande moteur."""
        if sent:
            self.log(f"[CMD] {name} envoyé au firmware")
        else:
            self.log(f"[CMD] ERREUR : envoi {name} impossible (liaison non active ?)")

    def _on_arm(self) -> None:
        """Bouton ARM : IDLE → ARMED (refusé si omega > arm_max_omega)."""
        self._send_motor_cmd("ARM", self.command_client.arm())

    def _on_disarm(self) -> None:
        """Bouton DISARM : ARMED/RUNNING → IDLE."""
        self._send_motor_cmd("DISARM", self.command_client.disarm())

    def _on_motor_start(self) -> None:
        """Bouton START : envoie SET_IQ avec la consigne du spinbox Iq."""
        iq = self.control_panel.get_iq_reference()
        self._send_motor_cmd(f"START (SET_IQ={iq:.2f} A)",
                             self.command_client.set_iq(iq))

    def _on_motor_stop(self) -> None:
        """Bouton STOP : rampe à zéro en stop_ramp_ms puis IDLE."""
        self._send_motor_cmd("STOP", self.command_client.stop())

    def _on_ack(self) -> None:
        """Bouton ACK FAULT : acquittement manuel d'un FAULT."""
        self._send_motor_cmd("ACK", self.command_client.ack())

    # -------------------------------------------------------------------------
    # Slots — Télémétrie firmware (StatusFrame, REQ-FONC-004/007)
    # -------------------------------------------------------------------------

    def _on_status_received(self, status: StatusFrame) -> None:
        """Callback UdpLink (thread RX UDP) : marshalle vers le thread UI."""
        self._status_signal.emit(status)

    def _on_status_ui(self, status: StatusFrame) -> None:
        """Traite une StatusFrame dans le thread UI.

        Met à jour le panel machine à états (REQ-FONC-007), les valeurs
        firmware du panel télémétrie et l'historique (REQ-FONC-004).
        """
        self.state_panel.update_from_status(status)
        self.telemetry_panel.update_firmware_values(status)
        self.telemetry_logger.record(
            snapshot=self.physics_engine.get_snapshot(), status=status)

    # -------------------------------------------------------------------------
    # Slots — Résultat de configuration firmware (ConfigApplyResult)
    # -------------------------------------------------------------------------

    def _on_config_result_received(self, result: ConfigApplyResult) -> None:
        """Callback UdpLink (thread RX UDP) : marshalle vers le thread UI."""
        self._config_result_signal.emit(result)

    def _on_config_result_ui(self, result: ConfigApplyResult) -> None:
        """Traite un ConfigApplyResult dans le thread UI.

        Affiche le résultat dans le panel config et, en cas de succès,
        journalise les changements firmware confirmés (REQ-FONC-008) avec
        leurs valeurs AVANT/APRÈS et met à jour la config courante.
        """
        self.config_panel.show_config_result(result)

        if int(result.status) == int(ConfigStatus.OK):
            if self._pending_fw_changes:
                self.config_journal.log_apply(
                    "interface",
                    [(path, avant, apres)
                     for path, avant, apres, _cible in self._pending_fw_changes])
                for path, _avant, apres, _cible in self._pending_fw_changes:
                    set_path(self.config.raw, path, apres)
                self.log(f"[CFG] Config firmware APPLIQUÉE (rév. {result.config_rev}) "
                         f"— {len(self._pending_fw_changes)} changement(s) journalisé(s)")
                self._pending_fw_changes = []
        else:
            details = []
            for param_id, reason in zip(result.reject_param_ids,
                                        result.reject_reasons):
                spec = cp.BY_ID.get(param_id)
                path = spec.yaml_path if spec else f"param_id {param_id}"
                details.append(f"{path}: {config_reason_message(reason)}")
            self.log(f"[CFG] Config firmware REJETÉE "
                     f"({result.num_rejects} rejet(s)) : {'; '.join(details)}")
            self._pending_fw_changes = []

    # -------------------------------------------------------------------------
    # Slots — Configuration à chaud (REQ-FONC-005 / REQ-FONC-008)
    # -------------------------------------------------------------------------

    def _on_config_applied(self, changes: list) -> None:
        """Reçoit les changements acceptés du HotConfigPanel.

        Args:
            changes: Liste de (chemin_yaml, avant, après, cible) avec
                     cible = "firmware" | "simulator" | "both"
        """
        # Changements simulateur : appliqués localement → journaliser tout de suite
        sim = [(path, avant, apres) for path, avant, apres, cible in changes
               if cible in ("simulator", "both")]
        if sim:
            self.config_journal.log_apply("interface", sim)
            for path, _avant, apres in sim:
                self.log(f"[CFG] {path} = {apres} (local, journalisé REQ-FONC-008)")

        # Changements firmware : journalisés à la confirmation (ConfigApplyResult)
        fw = [c for c in changes if c[3] in ("firmware", "both")]
        if fw:
            self._pending_fw_changes.extend(fw)
            self.log(f"[CFG] {len(fw)} changement(s) firmware envoyé(s), "
                     f"en attente de confirmation…")

    def _apply_simulator_params(self, pairs: List[Tuple[str, float]]) -> None:
        """Applique LOCALEMENT les paramètres chauds « simulator » (simulation.*).

        Callback passé au HotConfigPanel. Le dict config.raw est déjà mis à
        jour par le panel ; ici on répercute sur les composants vivants.

        Args:
            pairs: Liste de (chemin_yaml, valeur)
        """
        for path, value in pairs:
            if path == "simulation.physics_dt":
                self.physics_engine.physics_dt = float(value)
                self.config.simulation.physics_dt = float(value)
            elif path == "simulation.substeps_per_frame":
                n = int(round(value))
                self.physics_engine.substeps_per_frame = n
                self.config.simulation.substeps_per_frame = n
            elif path == "simulation.load_torque":
                self.physics_engine.load_torque = float(value)
                self.config.simulation.load_torque = float(value)
                # Répercuter sur le spinbox sans réémettre load_torque_changed
                self.control_panel.load_spinbox.blockSignals(True)
                self.control_panel.load_spinbox.setValue(float(value))
                self.control_panel.load_spinbox.blockSignals(False)
            elif path == "simulation.display_fps":
                fps = max(1, int(round(value)))
                self.config.simulation.display_fps = fps
                if getattr(self, "_display_timer", None) is not None:
                    self._display_timer.start(int(1000 / fps))
            self.log(f"[CFG] Paramètre simulateur appliqué : {path} = {value:g}")

    # -------------------------------------------------------------------------
    # Slots — Export CSV (REQ-FONC-004)
    # -------------------------------------------------------------------------

    def _on_export_csv(self) -> None:
        """Exporte l'historique télémétrie vers telemetry_log.csv."""
        path = os.path.join(self._project_root, "telemetry_log.csv")
        try:
            n = self.telemetry_logger.export_csv(path)
            self.log(f"[CSV] {n} échantillon(s) exporté(s) vers {path}")
        except OSError as e:
            self.log(f"[CSV] ERREUR d'export : {e}")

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

        Arrête proprement tous les composants (physique, UDP, QEMU,
        heartbeat, client de commandes).

        Args:
            event: Événement de fermeture Qt
        """
        self.log("[APP] Fermeture de l'application...")

        # Arrêter le heartbeat (REQ-SAFE-004)
        self._heartbeat_timer.stop()

        # Arrêter la simulation
        self.physics_engine.stop()

        # Arrêter la liaison UDP
        self.udp_link.stop()

        # Fermer le client de commandes
        self.command_client.close()

        # Arrêter QEMU
        self.qemu_manager.stop()

        self.log("[APP] Au revoir !")
        event.accept()
