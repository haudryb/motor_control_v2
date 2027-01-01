# =============================================================================
# config_validator.py — Validation de la configuration (REQ-SAFE-005)
# =============================================================================
# Valide config/default.yaml AVANT toute application :
#   - schéma (types, clés connues)
#   - bornes min/max par paramètre (spec §2.4, table source unique
#     shared/config_params.py)
#   - cohérence inter-paramètres (période trame sim < timeout < période FOC)
#   - limites absolues REQ-SAFE-003 : au démarrage, toute valeur hors bornes
#     est CLAMPÉE avec avertissement (TEST-S-104) — les limites absolues sont
#     supérieures à la configuration (règle §0.3)
#
# Deux chemins de validation :
#   - validate_startup_config() :chargement du YAML au démarrage (clamp +
#     avertissement pour les valeurs hors bornes, erreur pour schéma/cohérence)
#   - validate_hot_batch() : application à chaud (REJET atomique avec rapport
#     détaillé — miroir de firmware/main/config_validate.c)
#
# Traçabilité : REQ-SAFE-003, REQ-SAFE-005, TEST-H-204 (côté C), TEST-S-104,
# TEST-S-107, TEST-S-127.
# =============================================================================

import os
import sys
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared"))

import config_params as cp


# -----------------------------------------------------------------------------
# Rapports de validation
# -----------------------------------------------------------------------------

@dataclass
class ValidationReport:
    """Résultat d'une validation de configuration."""
    errors: List[str] = field(default_factory=list)     # bloquants
    warnings: List[str] = field(default_factory=list)   # non bloquants (clamp)
    clamped: Dict[str, float] = field(default_factory=dict)  # chemin -> valeur clampée

    @property
    def ok(self) -> bool:
        return len(self.errors) == 0

    def raise_if_errors(self) -> None:
        if not self.ok:
            raise ConfigValidationError("\n".join(self.errors))


class ConfigValidationError(Exception):
    """Erreur de validation de configuration (schéma, bornes, cohérence)."""


# -----------------------------------------------------------------------------
# Schéma : structure attendue du YAML
# -----------------------------------------------------------------------------

# section -> {clé: type attendu} — types Python stricts
_SCHEMA: Dict[str, Dict[str, type]] = {
    "network": {
        "qemu_host_ip": str, "esp_port": int, "sim_port": int,
        "esp_cmd_port": int, "recv_timeout_ms": int,
    },
    "motor": {
        "type": str, "R": float, "L": float, "Phi_m": float,
        "pole_pairs": int, "J": float, "B": float, "sensor_offset_elec": float,
    },
    "control": {
        "foc_period_ms": int, "supervisor_period_ms": int,
        "Iq_reference": float, "Id_reference": float, "stop_ramp_ms": int,
        "deadman_timeout_ms": int, "sensor_loss_fault_ms": int,
        "arm_max_omega": float, "overcurrent_a": float,
        "angle_drift_warn_rad": float,
    },
    "simulation": {
        "physics_dt": float, "substeps_per_frame": int,
        "display_fps": int, "load_torque": float,
    },
    "hal": {"backend": str},
    "qemu": {"executable": str, "machine": str, "firmware_path": str,
             "extra_args": list},
}

_PI_KEYS = {"Kp": float, "Ki": float, "Vmax": float}

# Sections/clés informationales acceptées sans validation de bornes
_INFO_PATHS = {"motor.type", "network.qemu_host_ip"}


def _check_type(value, expected: type, path: str, errors: List[str]) -> bool:
    """Vérifie le type d'une valeur YAML (bool exclu des int)."""
    if expected is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            errors.append(f"{path}: type invalide (attendu nombre, reçu {type(value).__name__})")
            return False
        return True
    if expected is int:
        if isinstance(value, bool) or not isinstance(value, int):
            errors.append(f"{path}: type invalide (attendu entier, reçu {type(value).__name__})")
            return False
        return True
    if not isinstance(value, expected):
        errors.append(f"{path}: type invalide (attendu {expected.__name__}, reçu {type(value).__name__})")
        return False
    return True


def validate_schema(raw: dict, report: ValidationReport) -> None:
    """Valide le schéma du YAML brut (clés connues, types) — REQ-SAFE-005."""
    if not isinstance(raw, dict):
        report.errors.append("Racine YAML invalide (attendu un mapping)")
        return
    for section, keys in _SCHEMA.items():
        if section not in raw:
            continue
        section_val = raw[section]
        if not isinstance(section_val, dict):
            report.errors.append(f"{section}: section invalide (attendu un mapping)")
            continue
        for key, value in section_val.items():
            if section == "control" and key in ("pi_d", "pi_q"):
                if not isinstance(value, dict):
                    report.errors.append(f"control.{key}: attendu un mapping")
                    continue
                for pi_key, pi_val in value.items():
                    if pi_key not in _PI_KEYS:
                        report.errors.append(f"control.{key}.{pi_key}: clé inconnue")
                    else:
                        _check_type(pi_val, _PI_KEYS[pi_key],
                                    f"control.{key}.{pi_key}", report.errors)
                continue
            if key not in keys:
                report.errors.append(f"{section}.{key}: clé inconnue (schéma strict, REQ-SAFE-005)")
                continue
            _check_type(value, keys[key], f"{section}.{key}", report.errors)
    for section in raw:
        if section not in _SCHEMA:
            report.errors.append(f"{section}: section inconnue (schéma strict, REQ-SAFE-005)")


# -----------------------------------------------------------------------------
# Utilitaires d'accès aux valeurs par chemin YAML
# -----------------------------------------------------------------------------

def get_path(raw: dict, path: str):
    """Lit une valeur dans un dict imbriqué par chemin pointé."""
    cur = raw
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def set_path(raw: dict, path: str, value) -> None:
    """Écrit une valeur dans un dict imbriqué par chemin pointé."""
    parts = path.split(".")
    cur = raw
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = value


# -----------------------------------------------------------------------------
# Validation au démarrage (chargement YAML)
# -----------------------------------------------------------------------------

def validate_startup_config(raw: dict,
                            abs_limits: Optional[dict] = None
                            ) -> Tuple[dict, ValidationReport]:
    """Valide la configuration YAML au démarrage.

    Politique (documentée, voir docs/SDD.md) :
      - schéma invalide (clé/type inconnu)        → ERREUR bloquante
      - cohérence inter-paramètres violée         → ERREUR bloquante
      - valeur hors bornes §2.4 ou hors limite
        absolue REQ-SAFE-003                       → CLAMPÉE à la borne +
        avertissement (TEST-S-104 : « appliqué clampé à 2 A, avertissement » ;
        les limites absolues sont supérieures à la configuration, règle §0.3)

    Args:
        raw: dict YAML brut
        abs_limits: limites ABS_* (parsées de safety_limits.h si None)

    Returns:
        (config nettoyée (clampée), rapport de validation)
    """
    if abs_limits is None:
        abs_limits = cp.load_abs_limits()
    report = ValidationReport()
    validate_schema(raw, report)
    if not report.ok:
        return raw, report

    cleaned = _deep_copy(raw)

    # --- Bornes par paramètre (§2.4) + clamp des limites absolues ---
    for spec in cp.PARAM_SPECS:
        if spec.ptype == cp.TYPE_STRING or spec.target == cp.TARGET_INFO:
            continue
        value = get_path(cleaned, spec.yaml_path)
        if value is None:
            # paramètre absent : la valeur par défaut s'appliquera
            continue
        if spec.ptype == cp.TYPE_ENUM:
            if value not in (spec.enum_values or []):
                report.errors.append(
                    f"{spec.yaml_path}: valeur {value!r} invalide "
                    f"(attendu parmi {spec.enum_values})")
            continue
        try:
            lo = cp.resolve_bound(spec.min, cleaned, abs_limits)
            hi = cp.resolve_bound(spec.max, cleaned, abs_limits)
        except ValueError as e:
            report.errors.append(f"{spec.yaml_path}: {e}")
            continue
        exclusive_lo = (spec.bound_kind == cp.BOUND_POSITIVE)
        v = float(value)
        if exclusive_lo:
            if v <= lo:
                report.warnings.append(
                    f"{spec.yaml_path}: valeur {v} hors bornes (> {lo} requis) — "
                    f"clampée à {lo} (REQ-SAFE-003/005)")
                set_path(cleaned, spec.yaml_path, _coerce_type(spec, lo))
                report.clamped[spec.yaml_path] = lo
            continue
        if v < lo or v > hi:
            clamped = min(max(v, lo), hi)
            report.warnings.append(
                f"{spec.yaml_path}: valeur {v} hors bornes [{lo}, {hi}] — "
                f"clampée à {clamped} (REQ-SAFE-003/005)")
            set_path(cleaned, spec.yaml_path, _coerce_type(spec, clamped))
            report.clamped[spec.yaml_path] = clamped

    if not report.ok:
        return cleaned, report

    # --- Cohérence inter-paramètres (REQ-SAFE-005, TEST-S-127) ---
    _validate_coherence(cleaned, report)
    return cleaned, report


def _validate_coherence(cfg: dict, report: ValidationReport) -> None:
    """Cohérence : période trame sim < recv_timeout_ms < foc_period_ms.

    Spec §2.4/REQ-SAFE-005 : « cohérence (par ex. période sim < timeout <
    période FOC) ». Si le timeout est trop court, le fail-safe capteurs se
    déclenche en continu ; s'il dépasse la période FOC, la boucle lit des
    données périmées.
    """
    try:
        physics_dt = float(get_path(cfg, "simulation.physics_dt"))
        substeps = int(get_path(cfg, "simulation.substeps_per_frame"))
        recv_timeout_ms = int(get_path(cfg, "network.recv_timeout_ms"))
        foc_period_ms = int(get_path(cfg, "control.foc_period_ms"))
    except (TypeError, ValueError):
        return  # erreurs de type déjà remontées par le schéma

    frame_period_ms = physics_dt * substeps * 1000.0
    if not (frame_period_ms < recv_timeout_ms):
        report.errors.append(
            f"Cohérence: période trame capteurs ({frame_period_ms:.3f} ms = "
            f"physics_dt×substeps) doit être < network.recv_timeout_ms "
            f"({recv_timeout_ms} ms) — sinon le fail-safe capteurs se déclenche "
            f"en continu (REQ-SAFE-005, TEST-S-127)")
    if not (recv_timeout_ms < foc_period_ms):
        report.errors.append(
            f"Cohérence: network.recv_timeout_ms ({recv_timeout_ms} ms) doit être "
            f"< control.foc_period_ms ({foc_period_ms} ms) (REQ-SAFE-005, TEST-S-127)")
    # Deadman et perte capteurs doivent être au moins égaux à une période FOC
    # pour que le comptage en itérations ait un sens.
    deadman_ms = int(get_path(cfg, "control.deadman_timeout_ms") or 0)
    if deadman_ms < foc_period_ms:
        report.errors.append(
            f"Cohérence: control.deadman_timeout_ms ({deadman_ms} ms) doit être "
            f">= control.foc_period_ms ({foc_period_ms} ms) (REQ-SAFE-004)")
    sensor_loss_ms = int(get_path(cfg, "control.sensor_loss_fault_ms") or 0)
    if sensor_loss_ms < foc_period_ms:
        report.errors.append(
            f"Cohérence: control.sensor_loss_fault_ms ({sensor_loss_ms} ms) doit être "
            f">= control.foc_period_ms ({foc_period_ms} ms) (REQ-SAFE-002)")


def _coerce_type(spec: cp.ParamSpec, value: float):
    """Convertit une valeur clampée au type du paramètre (int si TYPE_INT)."""
    if spec.ptype == cp.TYPE_INT:
        return int(round(value))
    return float(value)


def _deep_copy(d):
    if isinstance(d, dict):
        return {k: _deep_copy(v) for k, v in d.items()}
    if isinstance(d, list):
        return [_deep_copy(v) for v in d]
    return d


# -----------------------------------------------------------------------------
# Validation d'une application à chaud (miroir de config_validate.c)
# -----------------------------------------------------------------------------

@dataclass
class HotReject:
    """Rejet d'un paramètre dans un batch à chaud (REQ-SAFE-005)."""
    param_id: int
    yaml_path: str
    reason: int          # cp / protocol ConfigReason
    message: str


@dataclass
class HotBatchResult:
    """Résultat de la validation d'un batch de config à chaud."""
    accepted: List[Tuple[cp.ParamSpec, float]] = field(default_factory=list)
    rejects: List[HotReject] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.rejects) == 0


def validate_hot_batch(current_raw: dict, changes: List[Tuple[int, float]],
                       abs_limits: Optional[dict] = None) -> HotBatchResult:
    """Valide un batch de modifications à chaud (REQ-SAFE-005).

    Atomique : si un seul paramètre est invalide, rien n'est appliqué et le
    rapport détaille chaque rejet. Mirror de firmware/main/config_validate.c
    (même table source shared/config_params.py).

    Args:
        current_raw: configuration courante (dict, pour bornes dynamiques
                     et vérification de cohérence)
        changes: liste de (param_id, valeur)
        abs_limits: limites ABS_* (parsées si None)

    Returns:
        HotBatchResult avec les changements acceptés et les rejets détaillés.
    """
    from protocol import ConfigReason  # évite un import circulaire à froid

    if abs_limits is None:
        abs_limits = cp.load_abs_limits()
    result = HotBatchResult()

    for param_id, value in changes:
        spec = cp.BY_ID.get(param_id)
        if spec is None:
            result.rejects.append(HotReject(
                param_id, "?", int(ConfigReason.UNKNOWN_PARAM),
                f"param_id {param_id} inconnu"))
            continue
        if spec.cls == cp.CLASS_COLD:
            result.rejects.append(HotReject(
                param_id, spec.yaml_path, int(ConfigReason.COLD_PARAM),
                f"{spec.yaml_path}: paramètre froid, redémarrage requis"))
            continue
        if spec.ptype == cp.TYPE_STRING or spec.target == cp.TARGET_INFO:
            result.rejects.append(HotReject(
                param_id, spec.yaml_path, int(ConfigReason.INVALID),
                f"{spec.yaml_path}: paramètre non modifiable par SET_CONFIG"))
            continue
        try:
            lo = cp.resolve_bound(spec.min, current_raw, abs_limits)
            hi = cp.resolve_bound(spec.max, current_raw, abs_limits)
        except ValueError as e:
            result.rejects.append(HotReject(
                param_id, spec.yaml_path, int(ConfigReason.INVALID), str(e)))
            continue
        v = float(value)
        if spec.bound_kind == cp.BOUND_POSITIVE:
            if v <= lo:
                result.rejects.append(HotReject(
                    param_id, spec.yaml_path, int(ConfigReason.OUT_OF_BOUNDS),
                    f"{spec.yaml_path}: {v} hors bornes (> {lo} requis)"))
                continue
        elif v < lo or v > hi:
            result.rejects.append(HotReject(
                param_id, spec.yaml_path, int(ConfigReason.OUT_OF_BOUNDS),
                f"{spec.yaml_path}: {v} hors bornes [{lo}, {hi}]"))
            continue
        result.accepted.append((spec, _coerce_type(spec, v)))

    # Cohérence sur la config résultant du batch (si tout est valide)
    if result.ok and result.accepted:
        projected = _deep_copy(current_raw)
        for spec, v in result.accepted:
            set_path(projected, spec.yaml_path, v)
        coherence = ValidationReport()
        _validate_coherence(projected, coherence)
        if not coherence.ok:
            for err in coherence.errors:
                result.rejects.append(HotReject(
                    0, "(cohérence)", int(ConfigReason.COHERENCE), err))

    # ATOMICITÉ (REQ-SAFE-005) : si une seule valeur est invalide, RIEN
    # n'est appliqué — la liste des changements acceptés est vidée.
    if result.rejects:
        result.accepted = []

    return result
