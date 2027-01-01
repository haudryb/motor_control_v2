# =============================================================================
# config_panel.py — Panel de configuration à chaud (REQ-FONC-005)
# =============================================================================
# REQ-FONC-005 : « L'interface permet de modifier à chaud tout paramètre
# classé "chaud" (§2.4), avec retour visuel : appliqué (valeur effective)
# ou rejeté (liste des rejets avec raisons). »
#
# HotConfigPanel liste les paramètres CHAUDS de shared/config_params.py :
#   - cible "firmware"   (control.*, motor.sensor_offset_elec) : envoyés par
#     SET_CONFIG + CONFIG_COMMIT via le callback send_batch (CommandClient)
#   - cible "simulator"  (simulation.*) : appliqués LOCALEMENT via le
#     callback apply_local
#
# Le bouton « Appliquer » :
#   1. pré-valide chaque batch avec validate_hot_batch (miroir Python de
#      firmware/main/config_validate.c, REQ-SAFE-005)
#   2. envoie le batch firmware (send_batch) et applique le batch simulateur
#      localement (apply_local) — atomicité par batch
#   3. affiche le résultat : valeurs appliquées (vert) ou rejets avec
#      raisons (rouge)
#
# Le résultat firmware arrive ensuite par une trame ConfigApplyResult
# (callback on_config_result de UdpLink) → show_config_result().
#
# Le signal config_applied(changes) porte la liste des changements acceptés
# (chemin_yaml, avant, après, cible) pour que MainWindow journalise
# (ConfigJournal, REQ-FONC-008).
#
# Traçabilité : REQ-FONC-005, REQ-FONC-008, REQ-SAFE-005, TEST-S-107,
# TEST-S-123.
# =============================================================================

import os
import sys
from typing import Callable, List, Optional, Tuple

from PyQt6 import QtWidgets, QtCore

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "core"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "shared"))

import config_params as cp
from config_validator import get_path, set_path, validate_hot_batch
from protocol import ConfigApplyResult, ConfigStatus
from state_panel import config_reason_message

# Un changement accepté : (chemin_yaml, valeur_avant, valeur_après, cible)
# cible = "firmware" | "simulator" | "both"
Change = Tuple[str, object, object, str]


class HotConfigPanel(QtWidgets.QGroupBox):
    """Panel d'édition des paramètres CHAUDS (firmware + simulateur).

    Signaux émis :
        config_applied(list): changements acceptés, liste de
            (chemin_yaml, avant, après, cible) — pour la journalisation
            (REQ-FONC-008). Les changements "firmware" ne sont confirmés
            (et journalisés comme appliqués) qu'à la réception du
            ConfigApplyResult OK.
    """

    config_applied = QtCore.pyqtSignal(list)

    def __init__(self, current_raw: dict,
                 send_batch: Optional[Callable[[List[Tuple[int, float]]], bool]] = None,
                 apply_local: Optional[Callable[[List[Tuple[str, float]]], None]] = None,
                 parent=None):
        """Initialise le panel de configuration à chaud.

        Args:
            current_raw: Dict YAML courant (config.raw). Modifié EN PLACE
                         lors des applications locales simulateur et par
                         MainWindow à la confirmation firmware — partagé par
                         référence pour rester cohérent.
            send_batch: Callback d'envoi d'un batch firmware
                        ([(param_id, value)]) → bool, typiquement
                        CommandClient.set_config_batch. None = pas d'envoi.
            apply_local: Callback d'application locale des paramètres
                         simulateur ([(chemin_yaml, value)]). None = ignore.
            parent: Widget parent Qt
        """
        super().__init__("Configuration à chaud", parent)

        self._raw = current_raw
        self._send_batch = send_batch
        self._apply_local = apply_local
        self._abs_limits = cp.load_abs_limits()

        # Entrées : (spec, spinbox, cible)
        self._entries: List[Tuple[cp.ParamSpec, QtWidgets.QDoubleSpinBox, str]] = []

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(6)

        # --- Paramètres chauds FIRMWARE (envoyés par SET_CONFIG) ---
        fw_group = QtWidgets.QGroupBox("Firmware (SET_CONFIG)")
        fw_layout = QtWidgets.QFormLayout(fw_group)
        for spec in cp.hot_specs_for_target(cp.TARGET_FIRMWARE):
            spin = self._make_spinbox(spec)
            fw_layout.addRow(self._make_label(spec), spin)
            self._entries.append((spec, spin, "firmware"))
        layout.addWidget(fw_group)

        # --- Paramètres chauds SIMULATEUR (appliqués localement) ---
        sim_group = QtWidgets.QGroupBox("Simulateur (local)")
        sim_layout = QtWidgets.QFormLayout(sim_group)
        known_ids = {spec.id for spec, _spin, _tag in self._entries}
        for spec in cp.hot_specs_for_target(cp.TARGET_SIMULATOR):
            spin = self._make_spinbox(spec)
            sim_layout.addRow(self._make_label(spec), spin)
            if spec.id in known_ids:
                # Paramètre chaud des DEUX cibles : envoyé ET appliqué localement
                for i, (s, sp, tag) in enumerate(self._entries):
                    if s.id == spec.id:
                        self._entries[i] = (s, sp, "both")
            else:
                self._entries.append((spec, spin, "simulator"))
        layout.addWidget(sim_group)

        # --- Bouton Appliquer + zone de résultat ---
        self.apply_btn = QtWidgets.QPushButton("Appliquer")
        self.apply_btn.setStyleSheet(
            "background-color: #2196F3; color: white; font-weight: bold;")
        self.apply_btn.clicked.connect(self._on_apply_clicked)
        layout.addWidget(self.apply_btn)

        self.result_label = QtWidgets.QLabel(
            "Modifiez une valeur puis cliquez sur « Appliquer ».")
        self.result_label.setWordWrap(True)
        self.result_label.setStyleSheet("font-size: 11px;")
        layout.addWidget(self.result_label)

    # -------------------------------------------------------------------------
    # Construction des widgets
    # -------------------------------------------------------------------------

    def _make_label(self, spec: cp.ParamSpec) -> QtWidgets.QLabel:
        """Label d'un paramètre (chemin YAML, infobulle = description)."""
        label = QtWidgets.QLabel(spec.yaml_path)
        label.setToolTip(f"{spec.description}\n"
                         f"(id {spec.id}, défaut {spec.default})")
        return label

    def _make_spinbox(self, spec: cp.ParamSpec) -> QtWidgets.QDoubleSpinBox:
        """Crée le QDoubleSpinBox d'un paramètre (bornes de la table §2.4)."""
        spin = QtWidgets.QDoubleSpinBox()
        try:
            lo = cp.resolve_bound(spec.min, self._raw, self._abs_limits)
            hi = cp.resolve_bound(spec.max, self._raw, self._abs_limits)
        except ValueError:
            lo, hi = -1e9, 1e9  # borne dynamic non résoluble : plage large
        if hi <= lo:
            hi = lo + 1.0
        spin.setRange(lo, hi)
        if spec.ptype == cp.TYPE_INT:
            spin.setDecimals(0)
            spin.setSingleStep(1.0)
        else:
            # 6 décimales : couvre physics_dt (1e-4) et les gains PI
            spin.setDecimals(6)
            spin.setSingleStep(max((hi - lo) / 100.0, 1e-6))
        value = get_path(self._raw, spec.yaml_path)
        if value is None:
            value = spec.default
        spin.setValue(float(value))
        spin.setToolTip(spec.description)
        return spin

    # -------------------------------------------------------------------------
    # Application à chaud (REQ-FONC-005)
    # -------------------------------------------------------------------------

    def _on_apply_clicked(self) -> None:
        """Pré-valide, envoie (firmware) / applique (simulateur) les changements."""
        # 1. Collecter les valeurs modifiées par rapport à la config courante
        fw_changes: List[Tuple[cp.ParamSpec, float]] = []
        sim_changes: List[Tuple[cp.ParamSpec, float]] = []
        for spec, spin, tag in self._entries:
            value = spin.value()
            current = get_path(self._raw, spec.yaml_path)
            if current is None:
                current = spec.default
            try:
                if abs(float(value) - float(current)) <= 1e-12:
                    continue  # inchangé
            except (TypeError, ValueError):
                pass
            if tag in ("firmware", "both"):
                fw_changes.append((spec, value))
            if tag in ("simulator", "both"):
                sim_changes.append((spec, value))

        if not fw_changes and not sim_changes:
            self._show_messages([("Aucun changement à appliquer.", "info")])
            return

        messages: List[Tuple[str, str]] = []  # (texte, niveau info/ok/warn/erreur)
        applied: List[Change] = []

        # 2. Batch SIMULATEUR : pré-validation puis application locale
        if sim_changes:
            res = validate_hot_batch(
                self._raw, [(s.id, v) for s, v in sim_changes])
            if res.ok:
                local_pairs: List[Tuple[str, float]] = []
                for spec, value in res.accepted:
                    before = get_path(self._raw, spec.yaml_path)
                    set_path(self._raw, spec.yaml_path, value)  # raw partagé
                    applied.append((spec.yaml_path, before, value, "simulator"))
                    local_pairs.append((spec.yaml_path, value))
                    messages.append(
                        (f"Appliqué localement : {spec.yaml_path} = {value:g}", "ok"))
                if self._apply_local is not None:
                    self._apply_local(local_pairs)
            else:
                for r in res.rejects:
                    messages.append((f"REJETÉ (simulateur) : {r.message}", "erreur"))

        # 3. Batch FIRMWARE : pré-validation puis envoi SET_CONFIG + COMMIT
        if fw_changes:
            res = validate_hot_batch(
                self._raw, [(s.id, v) for s, v in fw_changes])
            if res.ok:
                batch = [(spec.id, value) for spec, value in res.accepted]
                sent = self._send_batch(batch) if self._send_batch else False
                if sent:
                    for spec, value in res.accepted:
                        before = get_path(self._raw, spec.yaml_path)
                        applied.append((spec.yaml_path, before, value, "firmware"))
                    messages.append(
                        (f"Envoyé au firmware ({len(batch)} paramètre(s)) — "
                         f"en attente de confirmation (ConfigApplyResult)…", "warn"))
                else:
                    messages.append(
                        ("ERREUR : envoi firmware impossible "
                         "(liaison UDP non active ?)", "erreur"))
            else:
                for r in res.rejects:
                    messages.append((f"REJETÉ (firmware) : {r.message}", "erreur"))

        self._show_messages(messages)

        # 4. Notifier MainWindow pour la journalisation (REQ-FONC-008)
        if applied:
            self.config_applied.emit(applied)

    # -------------------------------------------------------------------------
    # Affichage du résultat firmware (ConfigApplyResult)
    # -------------------------------------------------------------------------

    def show_config_result(self, result: ConfigApplyResult) -> None:
        """Affiche le résultat d'application firmware reçu par UDP.

        Args:
            result: ConfigApplyResult reçue du firmware (OK ou rejets détaillés)
        """
        if int(result.status) == int(ConfigStatus.OK):
            self._show_messages([(
                f"Configuration firmware APPLIQUÉE (révision "
                f"{result.config_rev}, valeur effective {result.value_echo:g})",
                "ok")])
        else:
            messages = [("Configuration firmware REJETÉE :", "erreur")]
            for param_id, reason in zip(result.reject_param_ids,
                                        result.reject_reasons):
                spec = cp.BY_ID.get(param_id)
                path = spec.yaml_path if spec else f"param_id {param_id}"
                messages.append((f"  {path} : {config_reason_message(reason)}",
                                 "erreur"))
            self._show_messages(messages)

    # -------------------------------------------------------------------------
    # Utilitaires d'affichage
    # -------------------------------------------------------------------------

    _COLORS = {
        "ok": "#4CAF50",      # vert : appliqué
        "erreur": "#F44336",  # rouge : rejeté
        "warn": "#FF9800",   # orange : en attente
        "info": "#9E9E9E",   # gris : information
    }

    def _show_messages(self, messages: List[Tuple[str, str]]) -> None:
        """Affiche une liste de messages colorés dans la zone de résultat."""
        html = "<br>".join(
            f"<span style=\"color: {self._COLORS.get(level, '#9E9E9E')};\">"
            f"{text}</span>"
            for text, level in messages)
        self.result_label.setText(html)
