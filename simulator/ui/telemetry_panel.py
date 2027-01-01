# =============================================================================
# telemetry_panel.py — Panel d'affichage de la télémétrie moteur
# =============================================================================
# Ce widget affiche en temps réel les grandeurs physiques du moteur :
#   - Courants (Id, Iq, Ia, Ib, Ic) — snapshot simulateur
#   - Vitesse (rad/s et tr/min)
#   - Couple électromagnétique
#   - Angles (électrique et mécanique)
#   - Valeurs FIRMWARE (REQ-FONC-004) : id_meas, iq_meas, omega_meas
#     depuis les StatusFrame reçues du firmware
#   - Bouton « Export CSV » (signal export_csv_clicked) pour l'historisation
#     (REQ-FONC-004 / TEST-S-122, export réalisé par TelemetryLogger)
#   - État de la liaison UDP
#
# Les valeurs simulateur sont mises à jour à la fréquence d'affichage
# (24 FPS) depuis le thread UI, en lisant le buffer thread-safe du
# PhysicsEngine. Les valeurs firmware sont mises à jour à chaque StatusFrame
# reçue (marshalée vers le thread UI par MainWindow).
# =============================================================================

import os
import sys

from PyQt6 import QtWidgets, QtCore

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "core"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "shared"))

from motor_model import MotorSnapshot
from protocol import StatusFrame


class TelemetryPanel(QtWidgets.QGroupBox):
    """Panel d'affichage des grandeurs physiques du moteur.

    Affiche sous forme de tableau les valeurs instantanées :
      - Courants dans les repères (d,q) et (a,b,c) — snapshot simulateur
      - Vitesse mécanique en rad/s et tr/min
      - Couple électromagnétique
      - Position angulaire
      - Valeurs firmware (id_meas, iq_meas, omega_meas) — StatusFrame (REQ-FONC-004)

    Signaux émis :
        export_csv_clicked: Demande d'export CSV de l'historique télémétrie

    Example:
        >>> panel = TelemetryPanel()
        >>> panel.update_values(snapshot)
        >>> panel.update_firmware_values(status_frame)
    """

    export_csv_clicked = QtCore.pyqtSignal()

    def __init__(self, parent=None):
        """Initialise le panel de télémétrie."""
        super().__init__("Télémétrie moteur", parent)

        layout = QtWidgets.QFormLayout(self)
        layout.setSpacing(4)

        # --- Courants ---
        self.id_label = QtWidgets.QLabel("0.000 A")
        self.iq_label = QtWidgets.QLabel("0.000 A")
        self.ia_label = QtWidgets.QLabel("0.000 A")
        self.ib_label = QtWidgets.QLabel("0.000 A")
        self.ic_label = QtWidgets.QLabel("0.000 A")

        layout.addRow("<b>Courant Id (flux)</b>", self.id_label)
        layout.addRow("<b>Courant Iq (couple)</b>", self.iq_label)
        layout.addRow("Courant Ia", self.ia_label)
        layout.addRow("Courant Ib", self.ib_label)
        layout.addRow("Courant Ic", self.ic_label)

        # Séparateur
        line = QtWidgets.QFrame()
        line.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        layout.addRow(line)

        # --- Vitesse et couple ---
        self.omega_label = QtWidgets.QLabel("0.00 rad/s")
        self.rpm_label = QtWidgets.QLabel("0.0 tr/min")
        self.torque_label = QtWidgets.QLabel("0.000 N.m")

        layout.addRow("<b>Vitesse</b>", self.omega_label)
        layout.addRow("Vitesse", self.rpm_label)
        layout.addRow("<b>Couple</b>", self.torque_label)

        # Séparateur
        line2 = QtWidgets.QFrame()
        line2.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        layout.addRow(line2)

        # --- Angles ---
        self.theta_e_label = QtWidgets.QLabel("0.00 rad")
        self.theta_m_label = QtWidgets.QLabel("0.00 rad")

        layout.addRow("Angle électrique θe", self.theta_e_label)
        layout.addRow("Angle mécanique θm", self.theta_m_label)

        # Séparateur
        line3 = QtWidgets.QFrame()
        line3.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        layout.addRow(line3)

        # --- Valeurs firmware (StatusFrame, REQ-FONC-004) ---
        self.fw_id_label = QtWidgets.QLabel("—")
        self.fw_iq_label = QtWidgets.QLabel("—")
        self.fw_omega_label = QtWidgets.QLabel("—")

        layout.addRow("<b>Firmware — Id mesuré</b>", self.fw_id_label)
        layout.addRow("<b>Firmware — Iq mesuré</b>", self.fw_iq_label)
        layout.addRow("<b>Firmware — Vitesse mesurée</b>", self.fw_omega_label)

        # --- Bouton Export CSV (REQ-FONC-004 / TEST-S-122) ---
        self.export_btn = QtWidgets.QPushButton("Export CSV")
        self.export_btn.setToolTip(
            "Exporte l'historique télémétrie (snapshot + StatusFrame) en CSV")
        self.export_btn.clicked.connect(self.export_csv_clicked.emit)
        layout.addRow(self.export_btn)

    def update_values(self, snapshot: MotorSnapshot) -> None:
        """Met à jour toutes les valeurs affichées.

        Args:
            snapshot: Instantané de l'état du moteur
        """
        # Courants
        self.id_label.setText(f"{snapshot.id_current:+.3f} A")
        self.iq_label.setText(f"{snapshot.iq_current:+.3f} A")
        self.ia_label.setText(f"{snapshot.ia:+.3f} A")
        self.ib_label.setText(f"{snapshot.ib:+.3f} A")
        self.ic_label.setText(f"{snapshot.ic:+.3f} A")

        # Vitesse et couple
        self.omega_label.setText(f"{snapshot.omega_m:+.2f} rad/s")
        self.rpm_label.setText(f"{snapshot.omega_rpm:+.1f} tr/min")
        self.torque_label.setText(f"{snapshot.torque:+.3f} N.m")

        # Angles
        self.theta_e_label.setText(f"{snapshot.theta_e:.3f} rad")
        self.theta_m_label.setText(f"{snapshot.theta_m:.3f} rad")

    def update_firmware_values(self, status: StatusFrame) -> None:
        """Met à jour les valeurs mesurées par le firmware (REQ-FONC-004).

        Appelé à chaque StatusFrame reçue (marshalée vers le thread UI
        par MainWindow).

        Args:
            status: Trame de télémétrie d'état reçue du firmware
        """
        self.fw_id_label.setText(f"{status.id_meas:+.3f} A")
        self.fw_iq_label.setText(f"{status.iq_meas:+.3f} A")
        self.fw_omega_label.setText(f"{status.omega_meas:+.2f} rad/s")


class LinkStatusPanel(QtWidgets.QGroupBox):
    """Panel d'affichage de l'état de la liaison UDP.

    Affiche :
      - L'état de la connexion (connecté, écoute, timeout, déconnecté)
      - L'adresse et le port distants
      - Un indicateur visuel coloré
    """

    # Couleurs selon l'état
    STATE_COLORS = {
        "connected": "#4CAF50",     # Vert
        "listening": "#FFC107",     # Orange
        "timeout": "#F44336",       # Rouge
        "disconnected": "#9E9E9E",  # Gris
    }

    STATE_LABELS = {
        "connected": "Connecté",
        "listening": "En écoute...",
        "timeout": "Timeout",
        "disconnected": "Déconnecté",
    }

    def __init__(self, parent=None):
        """Initialise le panel d'état de liaison."""
        super().__init__("Liaison UDP", parent)

        layout = QtWidgets.QVBoxLayout(self)

        # Indicateur visuel (rond coloré)
        self.status_indicator = QtWidgets.QLabel()
        self.status_indicator.setFixedSize(20, 20)
        self.status_indicator.setStyleSheet(
            "background-color: #9E9E9E; border-radius: 10px;"
        )

        # Label d'état textuel
        self.status_label = QtWidgets.QLabel("Déconnecté")
        self.status_label.setStyleSheet("font-weight: bold;")

        # Layout horizontal pour l'indicateur + label
        status_layout = QtWidgets.QHBoxLayout()
        status_layout.addWidget(self.status_indicator)
        status_layout.addWidget(self.status_label)
        status_layout.addStretch()
        layout.addLayout(status_layout)

        # Informations de connexion
        self.info_label = QtWidgets.QLabel("")
        self.info_label.setStyleSheet("color: #666; font-size: 11px;")
        layout.addWidget(self.info_label)

    def update_state(self, state: str, remote_info: str = "") -> None:
        """Met à jour l'affichage de l'état.

        Args:
            state: État de la liaison (LinkState.*)
            remote_info: Informations sur la connexion distante (optionnel)
        """
        color = self.STATE_COLORS.get(state, "#9E9E9E")
        label = self.STATE_LABELS.get(state, state)

        self.status_indicator.setStyleSheet(
            f"background-color: {color}; border-radius: 10px;"
        )
        self.status_label.setText(label)
        self.info_label.setText(remote_info)
