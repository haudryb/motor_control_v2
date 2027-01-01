# =============================================================================
# control_panel.py — Panel de commande du moteur
# =============================================================================
# Ce widget permet de piloter le moteur depuis l'interface :
#   - Démarrer / Arrêter la simulation physique
#   - Réinitialiser le moteur
#   - Ajuster la consigne de courant Iq (couple demandé)
#   - Ajuster le couple de charge
#   - Lancer / Arrêter QEMU
#
# Les actions sont émises sous forme de signaux Qt pour découpler
# le panel de la logique métier (gérée par MainWindow).
# =============================================================================

from PyQt6 import QtWidgets, QtCore


class ControlPanel(QtWidgets.QGroupBox):
    """Panel de commande et pilotage du moteur.

    Signaux émis :
        start_clicked: Demande de démarrage de la simulation
        stop_clicked: Demande d'arrêt de la simulation
        reset_clicked: Demande de réinitialisation du moteur
        iq_changed(float): Nouvelle consigne de courant Iq en A
        load_torque_changed(float): Nouveau couple de charge en N.m
        qemu_start_clicked: Demande de lancement de QEMU
        qemu_stop_clicked: Demande d'arrêt de QEMU
    """

    # Signaux Qt
    start_clicked = QtCore.pyqtSignal()
    stop_clicked = QtCore.pyqtSignal()
    reset_clicked = QtCore.pyqtSignal()
    iq_changed = QtCore.pyqtSignal(float)
    load_torque_changed = QtCore.pyqtSignal(float)
    qemu_start_clicked = QtCore.pyqtSignal()
    qemu_stop_clicked = QtCore.pyqtSignal()

    def __init__(self, iq_reference: float = 1.0, load_torque: float = 0.0,
                 parent=None):
        """Initialise le panel de contrôle.

        Args:
            iq_reference: Valeur initiale de la consigne Iq en A
            load_torque: Valeur initiale du couple de charge en N.m
            parent: Widget parent Qt
        """
        super().__init__("Commandes", parent)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(8)

        # --- Section Simulation ---
        sim_group = QtWidgets.QGroupBox("Simulation")
        sim_layout = QtWidgets.QHBoxLayout(sim_group)

        self.start_btn = QtWidgets.QPushButton("Démarrer")
        self.start_btn.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold;")
        self.start_btn.clicked.connect(self.start_clicked.emit)

        self.stop_btn = QtWidgets.QPushButton("Arrêter")
        self.stop_btn.setStyleSheet("background-color: #F44336; color: white; font-weight: bold;")
        self.stop_btn.clicked.connect(self.stop_clicked.emit)
        self.stop_btn.setEnabled(False)

        self.reset_btn = QtWidgets.QPushButton("Reset")
        self.reset_btn.clicked.connect(self.reset_clicked.emit)

        sim_layout.addWidget(self.start_btn)
        sim_layout.addWidget(self.stop_btn)
        sim_layout.addWidget(self.reset_btn)
        layout.addWidget(sim_group)

        # --- Section QEMU ---
        qemu_group = QtWidgets.QGroupBox("QEMU (firmware ESP32)")
        qemu_layout = QtWidgets.QHBoxLayout(qemu_group)

        self.qemu_start_btn = QtWidgets.QPushButton("Lancer QEMU")
        self.qemu_start_btn.setStyleSheet("background-color: #2196F3; color: white;")
        self.qemu_start_btn.clicked.connect(self.qemu_start_clicked.emit)

        self.qemu_stop_btn = QtWidgets.QPushButton("Arrêter QEMU")
        self.qemu_stop_btn.setStyleSheet("background-color: #FF5722; color: white;")
        self.qemu_stop_btn.clicked.connect(self.qemu_stop_clicked.emit)
        self.qemu_stop_btn.setEnabled(False)

        qemu_layout.addWidget(self.qemu_start_btn)
        qemu_layout.addWidget(self.qemu_stop_btn)
        layout.addWidget(qemu_group)

        # --- Section Consignes ---
        ref_group = QtWidgets.QGroupBox("Consignes")
        ref_layout = QtWidgets.QFormLayout(ref_group)

        # Consigne Iq (couple)
        self.iq_spinbox = QtWidgets.QDoubleSpinBox()
        self.iq_spinbox.setRange(-10.0, 10.0)
        self.iq_spinbox.setSingleStep(0.1)
        self.iq_spinbox.setValue(iq_reference)
        self.iq_spinbox.setSuffix(" A")
        self.iq_spinbox.valueChanged.connect(self.iq_changed.emit)
        ref_layout.addRow("Courant Iq (couple)", self.iq_spinbox)

        # Couple de charge
        self.load_spinbox = QtWidgets.QDoubleSpinBox()
        self.load_spinbox.setRange(0.0, 5.0)
        self.load_spinbox.setSingleStep(0.1)
        self.load_spinbox.setValue(load_torque)
        self.load_spinbox.setSuffix(" N.m")
        self.load_spinbox.valueChanged.connect(self.load_torque_changed.emit)
        ref_layout.addRow("Couple de charge", self.load_spinbox)

        layout.addWidget(ref_group)

        # Stretch pour pousser tout vers le haut
        layout.addStretch()

    # -------------------------------------------------------------------------
    # Methods pour mettre à jour l'état des boutons depuis l'extérieur
    # -------------------------------------------------------------------------

    def set_simulation_running(self, running: bool) -> None:
        """Met à jour l'état des boutons simulation.

        Args:
            running: True si la simulation est en cours
        """
        self.start_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)

    def set_qemu_running(self, running: bool) -> None:
        """Met à jour l'état des boutons QEMU.

        Args:
            running: True si QEMU est en cours d'exécution
        """
        self.qemu_start_btn.setEnabled(not running)
        self.qemu_stop_btn.setEnabled(running)

    def get_iq_reference(self) -> float:
        """Retourne la consigne Iq courante."""
        return self.iq_spinbox.value()

    def get_load_torque(self) -> float:
        """Retourne le couple de charge courant."""
        return self.load_spinbox.value()
