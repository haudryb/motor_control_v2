# =============================================================================
# state_panel.py — Panel de la machine à états du firmware (REQ-FONC-007)
# =============================================================================
# REQ-FONC-007 : « L'interface affiche la machine à états en temps réel
# (état, dernière transition, cause de FAULT). »
#
# StateMachinePanel affiche, à chaque StatusFrame reçue du firmware :
#   - l'état courant (coloré : IDLE gris, ARMED orange, RUNNING vert,
#     FAULT rouge, SELF_TEST bleu)
#   - la cause du dernier FAULT (message explicite via fault_message)
#   - la dernière transition (prev_state → state)
#   - les compteurs (fault_count, transition_count, itérations FOC)
#   - la dernière commande reçue et son résultat (message explicite via
#     cmd_result_message)
#   - les flags StatusFlags (sorties actives, alerte dérive d'angle,
#     rampe en cours, deadman déclenché)
#
# Les fonctions helpers fault_message / cmd_result_message /
# config_reason_message sont pures (sans Qt) : réutilisables par les tests
# headless (TEST-S-125).
#
# Traçabilité : REQ-FONC-007, TEST-S-125.
# =============================================================================

import os
import sys
from typing import Any

from PyQt6 import QtWidgets, QtCore

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "core"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "shared"))

from protocol import (CmdResult, CommandId, ConfigReason, FaultCause, McState,
                      StatusFlags, StatusFrame)


# -----------------------------------------------------------------------------
# Helpers purs (sans Qt) — réutilisables par les tests headless
# -----------------------------------------------------------------------------

_FAULT_MESSAGES = {
    FaultCause.NONE: "Aucun défaut",
    FaultCause.SELF_TEST: "Échec de l'auto-test au démarrage (REQ-SAFE-010)",
    FaultCause.SENSOR_LOSS: "Perte capteurs persistante (REQ-SAFE-002)",
    FaultCause.DEADMAN: "Deadman expiré — retour en IDLE (REQ-SAFE-004)",
    FaultCause.OVERCURRENT: "Surintensité logique (REQ-SAFE-008)",
    FaultCause.WATCHDOG: "Gel de la boucle FOC — watchdog (REQ-SAFE-009)",
    FaultCause.CONFIG: "Configuration invalide (REQ-SAFE-005)",
    FaultCause.OVERSPEED: "Survitesse détectée",
}

_CONFIG_REASON_MESSAGES = {
    ConfigReason.NONE: "aucune",
    ConfigReason.OUT_OF_BOUNDS: "hors bornes min/max (§2.4)",
    ConfigReason.COLD_PARAM: "paramètre froid, redémarrage requis",
    ConfigReason.UNKNOWN_PARAM: "paramètre inconnu",
    ConfigReason.COHERENCE: "cohérence inter-paramètres violée (§2.4)",
    ConfigReason.INVALID: "type/schéma invalide",
    ConfigReason.INVALID_TARGET: "paramètre simulateur, non applicable au firmware",
}


def fault_message(fault_cause: Any) -> str:
    """Traduit une cause de FAULT (FaultCause ou int) en message explicite.

    Args:
        fault_cause: FaultCause ou valeur entière brute de la StatusFrame

    Returns:
        Message français explicite (ex. « Surintensité logique (REQ-SAFE-008) »)
    """
    try:
        cause = FaultCause(int(fault_cause))
    except (ValueError, TypeError):
        return f"Cause de défaut inconnue ({fault_cause})"
    return _FAULT_MESSAGES.get(cause, f"Cause de défaut {cause.name}")


def cmd_result_message(cmd_id: Any, result: Any) -> str:
    """Traduit le résultat de la dernière commande en message explicite.

    Args:
        cmd_id: CommandId (ou int) de la dernière commande reçue
        result: CmdResult (ou int) de la StatusFrame

    Returns:
        Message français explicite (ex. « ARM refusé : vitesse trop élevée »)
    """
    try:
        cmd_name = CommandId(int(cmd_id)).name
    except (ValueError, TypeError):
        cmd_name = f"commande {cmd_id}"
    try:
        res = CmdResult(int(result))
    except (ValueError, TypeError):
        return f"{cmd_name} : résultat inconnu ({result})"

    if res == CmdResult.NONE:
        return "Aucune commande reçue"
    if res == CmdResult.OK:
        return f"{cmd_name} : accepté"
    if res == CmdResult.REJECTED:
        return f"{cmd_name} : refusé"
    if res == CmdResult.ARM_REFUSED_OMEGA:
        return "ARM refusé : vitesse trop élevée (REQ-SAFE-006)"
    if res == CmdResult.ACK_REFUSED:
        return "ACK refusé : cause du défaut encore présente (REQ-SAFE-001)"
    if res == CmdResult.UNKNOWN_CMD:
        return "Commande inconnue rejetée"
    return f"{cmd_name} : résultat {res.name}"


def config_reason_message(reason: Any) -> str:
    """Traduit une raison de rejet de config (ConfigReason ou int) en message.

    Args:
        reason: ConfigReason ou valeur entière brute

    Returns:
        Message français explicite (ex. « paramètre froid, redémarrage requis »)
    """
    try:
        r = ConfigReason(int(reason))
    except (ValueError, TypeError):
        return f"Raison inconnue ({reason})"
    return _CONFIG_REASON_MESSAGES.get(r, f"Raison {r.name}")


def _state_name(value: Any) -> str:
    """Nom de l'état machine (McState) ou chaîne brute si inconnu."""
    try:
        return McState(int(value)).name
    except (ValueError, TypeError):
        return str(value)


# -----------------------------------------------------------------------------
# Panel Qt
# -----------------------------------------------------------------------------

class StateMachinePanel(QtWidgets.QGroupBox):
    """Panel d'affichage temps réel de la machine à états du firmware.

    Mis à jour à chaque StatusFrame via update_from_status() (REQ-FONC-007).
    Les compteurs de transitions et de FAULT sont dérivés localement des
    StatusFrames successives ; les itérations FOC viennent du firmware.
    """

    # Couleurs par état (REQ-FONC-007)
    STATE_COLORS = {
        McState.IDLE: "#9E9E9E",       # gris
        McState.ARMED: "#FF9800",      # orange
        McState.RUNNING: "#4CAF50",    # vert
        McState.FAULT: "#F44336",      # rouge
        McState.SELF_TEST: "#2196F3",  # bleu
    }

    def __init__(self, parent=None):
        """Initialise le panel machine à états."""
        super().__init__("Machine à états firmware", parent)

        layout = QtWidgets.QFormLayout(self)
        layout.setSpacing(4)

        # --- État courant (coloré) ---
        self.state_label = QtWidgets.QLabel("—")
        self.state_label.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addRow("<b>État courant</b>", self.state_label)

        # --- Cause du dernier FAULT ---
        self.fault_label = QtWidgets.QLabel("Aucun défaut")
        self.fault_label.setWordWrap(True)
        layout.addRow("Cause du dernier FAULT", self.fault_label)

        # --- Dernière transition ---
        self.transition_label = QtWidgets.QLabel("—")
        layout.addRow("Dernière transition", self.transition_label)

        # --- Compteurs ---
        self.counters_label = QtWidgets.QLabel(
            "faults: 0 | transitions: 0 | itérations FOC: 0")
        layout.addRow("Compteurs", self.counters_label)

        # --- Dernière commande + résultat ---
        self.last_cmd_label = QtWidgets.QLabel("Aucune commande reçue")
        self.last_cmd_label.setWordWrap(True)
        layout.addRow("Dernière commande", self.last_cmd_label)

        # --- Flags (StatusFlags) ---
        self.flag_output_label = QtWidgets.QLabel("NON")
        self.flag_drift_label = QtWidgets.QLabel("NON")
        self.flag_ramp_label = QtWidgets.QLabel("NON")
        self.flag_deadman_label = QtWidgets.QLabel("NON")
        layout.addRow("Sorties actives", self.flag_output_label)
        layout.addRow("Alerte dérive d'angle", self.flag_drift_label)
        layout.addRow("Rampe en cours", self.flag_ramp_label)
        layout.addRow("Deadman déclenché", self.flag_deadman_label)

        # Compteurs locaux dérivés des StatusFrames successives
        self._prev_state: Any = None
        self._last_transition = "—"
        self._transition_count = 0
        self._fault_count = 0

    # -------------------------------------------------------------------------
    # Propriétés (pour les tests)
    # -------------------------------------------------------------------------

    @property
    def fault_count(self) -> int:
        """Nombre de passages en FAULT observés."""
        return self._fault_count

    @property
    def transition_count(self) -> int:
        """Nombre de transitions d'état observées."""
        return self._transition_count

    @property
    def last_transition(self) -> str:
        """Dernière transition observée (« PREV → NEW »)."""
        return self._last_transition

    # -------------------------------------------------------------------------
    # Mise à jour depuis une StatusFrame (REQ-FONC-007)
    # -------------------------------------------------------------------------

    def update_from_status(self, status: StatusFrame) -> None:
        """Met à jour l'affichage depuis une StatusFrame firmware.

        Args:
            status: Trame de télémétrie d'état reçue du firmware
        """
        # --- État courant + couleur ---
        try:
            state = McState(int(status.state))
        except ValueError:
            state = None
        color = self.STATE_COLORS.get(state, "#9E9E9E")
        self.state_label.setText(_state_name(status.state))
        self.state_label.setStyleSheet(
            f"font-weight: bold; font-size: 14px; color: {color};")

        # --- Transitions / compteurs locaux ---
        if self._prev_state is not None and status.state != self._prev_state:
            self._transition_count += 1
            self._last_transition = (f"{_state_name(self._prev_state)} → "
                                     f"{_state_name(status.state)}")
            if state == McState.FAULT:
                self._fault_count += 1
        if self._prev_state is None:
            self._last_transition = f"(init) → {_state_name(status.state)}"
        self._prev_state = status.state
        self.transition_label.setText(self._last_transition)

        # --- Cause du dernier FAULT ---
        self.fault_label.setText(fault_message(status.fault_cause))

        # --- Compteurs (locaux + firmware) ---
        self.counters_label.setText(
            f"faults: {self._fault_count} | "
            f"transitions: {self._transition_count} | "
            f"itérations FOC: {status.foc_iterations}")

        # --- Dernière commande + résultat ---
        self.last_cmd_label.setText(
            cmd_result_message(status.last_cmd_id, status.last_cmd_result))

        # --- Flags ---
        flags = int(status.flags)
        self._set_flag(self.flag_output_label,
                       bool(flags & StatusFlags.OUTPUT_ENABLED))
        self._set_flag(self.flag_drift_label,
                       bool(flags & StatusFlags.ANGLE_DRIFT_ALERT))
        self._set_flag(self.flag_ramp_label,
                       bool(flags & StatusFlags.RAMPING))
        self._set_flag(self.flag_deadman_label,
                       bool(flags & StatusFlags.DEADMAN_TRIGGERED))

    # -------------------------------------------------------------------------
    # Utilitaires internes
    # -------------------------------------------------------------------------

    @staticmethod
    def _set_flag(label: QtWidgets.QLabel, active: bool) -> None:
        """Affiche un flag OUI (vert) / NON (gris)."""
        if active:
            label.setText("OUI")
            label.setStyleSheet("color: #4CAF50; font-weight: bold;")
        else:
            label.setText("NON")
            label.setStyleSheet("color: #9E9E9E;")
