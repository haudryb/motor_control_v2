# =============================================================================
# config_params.py — Table UNIQUE des paramètres de configuration
# =============================================================================
# Source unique de vérité pour :
#   - la classification chaud/froid des paramètres (spec §2.4)
#   - les bornes de validation min/max imposées par REQ-SAFE-005
#   - les valeurs par défaut
#   - la cible de chaque paramètre (firmware / simulateur / les deux)
#
# Ce fichier génère shared/config_params.h (table C utilisée par le firmware
# pour valider les SET_CONFIG à chaud — REQ-SAFE-005) :
#   python3 shared/config_params.py
#
# Les limites absolues (REQ-SAFE-003) ne sont PAS ici : elles sont compilées
# dans firmware/main/safety_limits.h (directive §5.4). Les bornes qui en
# dépendent sont référencées par des chaînes ("ABS_VMAX", etc.) résolues
# par le validateur Python en parsant safety_limits.h, et par le C via
# bound_kind.
#
# NOTE (contradiction spec, signalée directive §5.6) : §2.4 donne pour
# network.recv_timeout_ms la borne max « foc_period_ms/2 » avec un défaut à
# 8 ms alors que foc_period_ms=10 ms (défaut) — le défaut violerait sa propre
# borne. La cohérence retenue (exemple de REQ-SAFE-005 et commentaire v2) est
# « période trame sim < recv_timeout_ms < foc_period_ms », donc borne max =
# foc_period_ms. Voir docs/SDD.md et le rapport de génération.
# =============================================================================

import math
import os
from dataclasses import dataclass
from typing import List, Optional, Union

# -----------------------------------------------------------------------------
# Énumérations (générées dans config_params.h)
# -----------------------------------------------------------------------------

CLASS_HOT = "hot"
CLASS_COLD = "cold"

TARGET_FIRMWARE = "firmware"
TARGET_SIMULATOR = "simulator"
TARGET_BOTH = "both"
TARGET_INFO = "info"  # présent dans le YAML/schéma, pas dans la table C

TYPE_FLOAT = "float"
TYPE_INT = "int"
TYPE_ENUM = "enum"
TYPE_STRING = "string"

# bound_kind : comment la borne max/min est résolue côté C
BOUND_STATIC = "static"            # min/max littéraux de la table
BOUND_ABS_VMAX = "abs_vmax"        # max = ABS_VMAX (safety_limits.h)
BOUND_ABS_IQ_REF = "abs_iq_ref"   # min/max = ∓ABS_IQ_REF_MAX
BOUND_ABS_OMEGA = "abs_omega"      # max = ABS_OMEGA_MAX
BOUND_FOC_PERIOD = "foc_period"    # max = control.foc_period_ms de la config
BOUND_POSITIVE = "positive"        # valeur strictement > 0
BOUND_ENUM = "enum"                # valeur dans enum_values


@dataclass
class ParamSpec:
    """Spécification d'un paramètre de configuration (spec §2.4)."""
    id: int
    c_name: str                 # nom de l'enum C (PARAM_xxx)
    yaml_path: str              # chemin dans default.yaml (ex: "control.pi_d.Kp")
    cls: str                    # CLASS_HOT / CLASS_COLD
    ptype: str                  # TYPE_FLOAT / TYPE_INT / TYPE_ENUM / TYPE_STRING
    min: Union[float, str]      # borne min (float ou référence dynamique)
    max: Union[float, str]      # borne max (float ou référence dynamique)
    default: Union[float, int, str]
    target: str                 # TARGET_*
    bound_kind: str = BOUND_STATIC
    enum_values: Optional[List[str]] = None
    description: str = ""


_TWO_PI = 2.0 * math.pi

PARAM_SPECS: List[ParamSpec] = [
    # --- Paramètres CHAUDS côté firmware (SET_CONFIG) ---
    ParamSpec(1,  "PARAM_PI_D_KP",  "control.pi_d.Kp",  CLASS_HOT, TYPE_FLOAT,
              0.0, 500.0, 1.0, TARGET_FIRMWARE,
              description="Gain proportionnel PI axe D (V/A)"),
    ParamSpec(2,  "PARAM_PI_D_KI",  "control.pi_d.Ki",  CLASS_HOT, TYPE_FLOAT,
              0.0, 50000.0, 140.0, TARGET_FIRMWARE,
              description="Gain intégral PI axe D (V/(A.s))"),
    ParamSpec(3,  "PARAM_PI_D_VMAX", "control.pi_d.Vmax", CLASS_HOT, TYPE_FLOAT,
              0.0, "ABS_VMAX", 24.0, TARGET_FIRMWARE, bound_kind=BOUND_ABS_VMAX,
              description="Tension max PI axe D (borné par ABS_VMAX, REQ-SAFE-003)"),
    ParamSpec(4,  "PARAM_PI_Q_KP",  "control.pi_q.Kp",  CLASS_HOT, TYPE_FLOAT,
              0.0, 500.0, 1.0, TARGET_FIRMWARE,
              description="Gain proportionnel PI axe Q (V/A)"),
    ParamSpec(5,  "PARAM_PI_Q_KI",  "control.pi_q.Ki",  CLASS_HOT, TYPE_FLOAT,
              0.0, 50000.0, 140.0, TARGET_FIRMWARE,
              description="Gain intégral PI axe Q (V/(A.s))"),
    ParamSpec(6,  "PARAM_PI_Q_VMAX", "control.pi_q.Vmax", CLASS_HOT, TYPE_FLOAT,
              0.0, "ABS_VMAX", 24.0, TARGET_FIRMWARE, bound_kind=BOUND_ABS_VMAX,
              description="Tension max PI axe Q (borné par ABS_VMAX, REQ-SAFE-003)"),
    ParamSpec(7,  "PARAM_IQ_REFERENCE", "control.Iq_reference", CLASS_HOT, TYPE_FLOAT,
              "-ABS_IQ_REF_MAX", "ABS_IQ_REF_MAX", 0.0, TARGET_FIRMWARE,
              bound_kind=BOUND_ABS_IQ_REF,
              description="Consigne de courant Q (clampée par ABS_IQ_REF_MAX). "
                          "Défaut 0.0 : PROPOSITION signalée (directive §5.6) — "
                          "la spec §2.4 indique 1.0, mais cela rendrait ARM->RUNNING "
                          "immédiat (risque R9 démarrage intempestif)"),
    ParamSpec(8,  "PARAM_ID_REFERENCE", "control.Id_reference", CLASS_HOT, TYPE_FLOAT,
              "-ABS_IQ_REF_MAX", "ABS_IQ_REF_MAX", 0.0, TARGET_FIRMWARE,
              bound_kind=BOUND_ABS_IQ_REF,
              description="Consigne de courant D (§2.4 : -2/+2 A)"),
    ParamSpec(9,  "PARAM_STOP_RAMP_MS", "control.stop_ramp_ms", CLASS_HOT, TYPE_INT,
              0, 2000, 50, TARGET_FIRMWARE,
              description="Durée de la rampe d'arrêt à zéro (ms, REQ-SAFE-004)"),
    ParamSpec(10, "PARAM_SENSOR_OFFSET_ELEC", "motor.sensor_offset_elec", CLASS_HOT,
              TYPE_FLOAT, -_TWO_PI, _TWO_PI, 0.0, TARGET_FIRMWARE,
              description="Offset électrique du capteur de position (rad, REQ-SAFE-007)"),

    # --- Paramètres CHAUDS côté simulateur (appliqués localement par l'interface) ---
    ParamSpec(11, "PARAM_PHYSICS_DT", "simulation.physics_dt", CLASS_HOT, TYPE_FLOAT,
              1e-5, 1e-3, 1e-4, TARGET_SIMULATOR,
              description="Pas de temps d'intégration physique (s)"),
    ParamSpec(12, "PARAM_SUBSTEPS_PER_FRAME", "simulation.substeps_per_frame", CLASS_HOT,
              TYPE_INT, 1, 500, 50, TARGET_SIMULATOR,
              description="Sub-steps physiques par trame capteurs"),
    ParamSpec(13, "PARAM_LOAD_TORQUE", "simulation.load_torque", CLASS_HOT, TYPE_FLOAT,
              -10.0, 10.0, 0.0, TARGET_SIMULATOR,
              description="Couple de charge appliqué au moteur (N.m)"),
    ParamSpec(14, "PARAM_DISPLAY_FPS", "simulation.display_fps", CLASS_HOT, TYPE_INT,
              1, 60, 24, TARGET_SIMULATOR,
              description="Fréquence d'affichage maximale (img/s)"),

    # --- Paramètres FROIDS (redémarrage requis si modifiés à chaud) ---
    ParamSpec(20, "PARAM_RECV_TIMEOUT_MS", "network.recv_timeout_ms", CLASS_COLD, TYPE_INT,
              1, "foc_period_ms", 8, TARGET_BOTH, bound_kind=BOUND_FOC_PERIOD,
              description="Timeout réception UDP capteurs côté firmware (ms)"),
    ParamSpec(21, "PARAM_ESP_PORT", "network.esp_port", CLASS_COLD, TYPE_INT,
              1024, 65535, 5000, TARGET_BOTH,
              description="Port UDP d'écoute du firmware (capteurs)"),
    ParamSpec(22, "PARAM_SIM_PORT", "network.sim_port", CLASS_COLD, TYPE_INT,
              1024, 65535, 5001, TARGET_BOTH,
              description="Port UDP d'écoute du simulateur (tensions/télémétrie)"),
    ParamSpec(23, "PARAM_ESP_CMD_PORT", "network.esp_cmd_port", CLASS_COLD, TYPE_INT,
              1024, 65535, 5002, TARGET_BOTH,
              description="Port UDP d'écoute du firmware (commandes interface)"),
    ParamSpec(24, "PARAM_POLE_PAIRS", "motor.pole_pairs", CLASS_COLD, TYPE_INT,
              1, 48, 12, TARGET_BOTH,
              description="Nombre de paires de pôles"),
    ParamSpec(25, "PARAM_MOTOR_R", "motor.R", CLASS_COLD, TYPE_FLOAT,
              0.0, 1e9, 7.0, TARGET_SIMULATOR, bound_kind=BOUND_POSITIVE,
              description="Résistance statorique (Ohm), strictement > 0"),
    ParamSpec(26, "PARAM_MOTOR_L", "motor.L", CLASS_COLD, TYPE_FLOAT,
              0.0, 1e9, 0.050, TARGET_SIMULATOR, bound_kind=BOUND_POSITIVE,
              description="Inductance statorique (H), strictement > 0"),
    ParamSpec(27, "PARAM_MOTOR_PHI_M", "motor.Phi_m", CLASS_COLD, TYPE_FLOAT,
              0.0, 1e9, 0.15, TARGET_SIMULATOR, bound_kind=BOUND_POSITIVE,
              description="Flux des aimants (Wb), strictement > 0"),
    ParamSpec(28, "PARAM_MOTOR_J", "motor.J", CLASS_COLD, TYPE_FLOAT,
              0.0, 1e9, 0.01, TARGET_SIMULATOR, bound_kind=BOUND_POSITIVE,
              description="Inertie du rotor (kg.m^2), strictement > 0"),
    ParamSpec(29, "PARAM_MOTOR_B", "motor.B", CLASS_COLD, TYPE_FLOAT,
              0.0, 1e9, 0.01, TARGET_SIMULATOR, bound_kind=BOUND_POSITIVE,
              description="Frottements visqueux (N.m.s/rad), strictement > 0"),
    ParamSpec(30, "PARAM_FOC_PERIOD_MS", "control.foc_period_ms", CLASS_COLD, TYPE_INT,
              1, 100, 10, TARGET_FIRMWARE,
              description="Période de la boucle FOC (ms)"),
    ParamSpec(31, "PARAM_SUPERVISOR_PERIOD_MS", "control.supervisor_period_ms",
              CLASS_COLD, TYPE_INT, 10, 60000, 1000, TARGET_FIRMWARE,
              description="Période du superviseur système (ms)"),
    ParamSpec(32, "PARAM_DEADMAN_TIMEOUT_MS", "control.deadman_timeout_ms", CLASS_COLD,
              TYPE_INT, 50, 10000, 500, TARGET_FIRMWARE,
              description="Timeout deadman sans trame de commande (ms, REQ-SAFE-004)"),
    ParamSpec(33, "PARAM_SENSOR_LOSS_FAULT_MS", "control.sensor_loss_fault_ms",
              CLASS_COLD, TYPE_INT, 10, 5000, 100, TARGET_FIRMWARE,
              description="Perte capteurs persistante avant FAULT (ms, REQ-SAFE-002)"),
    ParamSpec(34, "PARAM_ARM_MAX_OMEGA", "control.arm_max_omega", CLASS_COLD, TYPE_FLOAT,
              0.0, "ABS_OMEGA_MAX", 5.0, TARGET_FIRMWARE, bound_kind=BOUND_ABS_OMEGA,
              description="Vitesse max autorisant IDLE->ARMED (rad/s, REQ-SAFE-006)"),
    ParamSpec(35, "PARAM_OVERCURRENT_A", "control.overcurrent_a", CLASS_COLD, TYPE_FLOAT,
              0.1, 50.0, 4.0, TARGET_FIRMWARE,
              description="Seuil de surintensité logique (A, REQ-SAFE-008)"),
    ParamSpec(36, "PARAM_ANGLE_DRIFT_WARN_RAD", "control.angle_drift_warn_rad",
              CLASS_COLD, TYPE_FLOAT, 0.01, 1.5, 0.3, TARGET_FIRMWARE,
              description="Seuil d'alerte dérive d'angle (rad, REQ-SAFE-007)"),
    ParamSpec(37, "PARAM_HAL_BACKEND", "hal.backend", CLASS_COLD, TYPE_ENUM,
              0, 0, "udp", TARGET_FIRMWARE, bound_kind=BOUND_ENUM,
              enum_values=["udp", "real"],
              description="Backend HAL (REQ-FONC-002)"),

    # --- Informations de schéma (présentes dans le YAML, hors table C) ---
    ParamSpec(38, "PARAM_MOTOR_TYPE", "motor.type", CLASS_COLD, TYPE_STRING,
              0, 0, "LG_DirectDrive", TARGET_INFO,
              description="Désignation du moteur (informatif)"),
    ParamSpec(39, "PARAM_QEMU_HOST_IP", "network.qemu_host_ip", CLASS_COLD, TYPE_STRING,
              0, 0, "10.0.2.2", TARGET_INFO,
              description="IP de l'hôte vue depuis QEMU (compilée dans le firmware)"),
]

# Index par id et par chemin YAML
BY_ID = {p.id: p for p in PARAM_SPECS}
BY_PATH = {p.yaml_path: p for p in PARAM_SPECS}

# Paramètres émettable dans la table C (cibles firmware/simulateur/both,
# types numériques ou enum — les chaînes sont hors SET_CONFIG)
C_TABLE_SPECS = [p for p in PARAM_SPECS
                 if p.target != TARGET_INFO and p.ptype != TYPE_STRING]


def specs_for_target(target: str) -> List[ParamSpec]:
    """Retourne les specs dont la cible correspond (firmware/simulator/both)."""
    if target == TARGET_FIRMWARE:
        return [p for p in C_TABLE_SPECS if p.target in (TARGET_FIRMWARE, TARGET_BOTH)]
    if target == TARGET_SIMULATOR:
        return [p for p in C_TABLE_SPECS if p.target in (TARGET_SIMULATOR, TARGET_BOTH)]
    return list(C_TABLE_SPECS)


def hot_specs_for_target(target: str) -> List[ParamSpec]:
    """Paramètres chauds modifiables à chaud pour une cible donnée."""
    return [p for p in specs_for_target(target) if p.cls == CLASS_HOT]


# -----------------------------------------------------------------------------
# Résolution des bornes dynamiques (côté Python)
# -----------------------------------------------------------------------------

def load_abs_limits(safety_limits_path: Optional[str] = None) -> dict:
    """Parse firmware/main/safety_limits.h pour extraire les limites ABS_*
    (REQ-SAFE-003 — source unique compilée, directive §5.4)."""
    if safety_limits_path is None:
        here = os.path.dirname(os.path.abspath(__file__))
        safety_limits_path = os.path.join(
            os.path.dirname(here), "firmware", "main", "safety_limits.h")
    limits = {}
    with open(safety_limits_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("#define ABS_"):
                parts = line.split()
                if len(parts) >= 3:
                    name = parts[1]
                    value = parts[2].rstrip("fF")
                    try:
                        limits[name] = float(value)
                    except ValueError:
                        pass
    return limits


def resolve_bound(raw: Union[float, str], config: Optional[dict], abs_limits: dict,
                  exclusive_positive: bool = False) -> float:
    """Résout une borne (littéral ou référence dynamique) en float.

    Args:
        raw: borne littérale ou chaîne ("ABS_VMAX", "-ABS_IQ_REF_MAX",
             "ABS_OMEGA_MAX", "foc_period_ms")
        config: configuration courante (pour "foc_period_ms")
        abs_limits: limites absolues parsées de safety_limits.h
    """
    if isinstance(raw, (int, float)):
        return float(raw)
    if raw == "foc_period_ms":
        if config is None:
            raise ValueError("borne 'foc_period_ms'Requires une config")
        return float(config["control"]["foc_period_ms"])
    sign = 1.0
    name = raw
    if raw.startswith("-"):
        sign = -1.0
        name = raw[1:]
    if name in abs_limits:
        return sign * abs_limits[name]
    raise ValueError(f"Borne dynamique inconnue: {raw!r}")


# -----------------------------------------------------------------------------
# Génération du header C (table des paramètres pour le firmware)
# -----------------------------------------------------------------------------

_C_ENUMS = {
    "class": [("PARAM_CLASS_HOT", 0), ("PARAM_CLASS_COLD", 1)],
    "target": [("PARAM_TARGET_FIRMWARE", 0), ("PARAM_TARGET_SIMULATOR", 1),
               ("PARAM_TARGET_BOTH", 2)],
    "ptype": [("PARAM_TYPE_FLOAT", 0), ("PARAM_TYPE_INT", 1), ("PARAM_TYPE_ENUM", 2)],
    "bound": [("PARAM_BOUND_STATIC", 0), ("PARAM_BOUND_ABS_VMAX", 1),
              ("PARAM_BOUND_ABS_IQ_REF", 2), ("PARAM_BOUND_ABS_OMEGA", 3),
              ("PARAM_BOUND_FOC_PERIOD", 4), ("PARAM_BOUND_POSITIVE", 5),
              ("PARAM_BOUND_ENUM", 6)],
}

_CLASS_TO_C = {CLASS_HOT: "PARAM_CLASS_HOT", CLASS_COLD: "PARAM_CLASS_COLD"}
_TARGET_TO_C = {TARGET_FIRMWARE: "PARAM_TARGET_FIRMWARE",
                TARGET_SIMULATOR: "PARAM_TARGET_SIMULATOR",
                TARGET_BOTH: "PARAM_TARGET_BOTH"}
_TYPE_TO_C = {TYPE_FLOAT: "PARAM_TYPE_FLOAT", TYPE_INT: "PARAM_TYPE_INT",
              TYPE_ENUM: "PARAM_TYPE_ENUM"}
_BOUND_TO_C = {BOUND_STATIC: "PARAM_BOUND_STATIC", BOUND_ABS_VMAX: "PARAM_BOUND_ABS_VMAX",
               BOUND_ABS_IQ_REF: "PARAM_BOUND_ABS_IQ_REF",
               BOUND_ABS_OMEGA: "PARAM_BOUND_ABS_OMEGA",
               BOUND_FOC_PERIOD: "PARAM_BOUND_FOC_PERIOD",
               BOUND_POSITIVE: "PARAM_BOUND_POSITIVE", BOUND_ENUM: "PARAM_BOUND_ENUM"}


def _c_float(v: Union[float, str]) -> str:
    """Valeur float pour la table C (les références dynamiques valent 0,
    resolues par bound_kind dans config_validate.c)."""
    if isinstance(v, str):
        return "0.0f"
    return f"{float(v)!r}f" if isinstance(v, float) else f"{float(v)}f"


def generate_c_header() -> str:
    """Génère shared/config_params.h (table C des paramètres, REQ-SAFE-005)."""
    lines = []
    lines.append("/**")
    lines.append(" * config_params.h — Table des paramètres de configuration (GÉNÉRÉ)")
    lines.append(" *")
    lines.append(" * NE PAS ÉDITER CE FICHIER À LA MAIN !")
    lines.append(" * Généré depuis shared/config_params.py (source unique, spec §2.4) :")
    lines.append(" *   python3 shared/config_params.py")
    lines.append(" *")
    lines.append(" * Utilisé par firmware/main/config_validate.c pour valider les")
    lines.append(" * configurations à chaud (REQ-SAFE-005) : schéma, bornes min/max,")
    lines.append(" * classification chaud/froid, atomicité.")
    lines.append(" */")
    lines.append("")
    lines.append("#ifndef CONFIG_PARAMS_H")
    lines.append("#define CONFIG_PARAMS_H")
    lines.append("")
    lines.append("#include <stdint.h>")
    lines.append("")
    lines.append("#ifdef __cplusplus")
    lines.append('extern "C" {')
    lines.append("#endif")
    lines.append("")

    # Identifiants de paramètres (stables — utilisés sur le fil par SET_CONFIG)
    lines.append("// Identifiants de paramètres (stables, transmis sur le fil)")
    lines.append("typedef enum {")
    for i, p in enumerate(C_TABLE_SPECS):
        comma = "," if i < len(C_TABLE_SPECS) - 1 else ""
        lines.append(f"    {p.c_name} = {p.id}{comma}")
    lines.append("} config_param_id_t;")
    lines.append("")

    for key, members in _C_ENUMS.items():
        lines.append(f"typedef enum {{")
        for i, (name, val) in enumerate(members):
            comma = "," if i < len(members) - 1 else ""
            lines.append(f"    {name} = {val}{comma}")
        lines.append(f"}} config_param_{key}_t;")
        lines.append("")

    lines.append("/** Descripteur d'un paramètre (spec §2.4). */")
    lines.append("typedef struct {")
    lines.append("    uint8_t id;            /**< Identifiant stable (sur le fil) */")
    lines.append("    const char *name;      /**< Chemin YAML (ex: control.pi_d.Kp) */")
    lines.append("    uint8_t cls;           /**< config_param_class_t : chaud/froid */")
    lines.append("    uint8_t ptype;         /**< config_param_ptype_t */")
    lines.append("    float min;             /**< Borne min littérale (0 si dynamique) */")
    lines.append("    float max;             /**< Borne max littérale (0 si dynamique) */")
    lines.append("    uint8_t bound_kind;    /**< config_param_bound_t : résolution des bornes */")
    lines.append("    uint8_t target;        /**< config_param_target_t */")
    lines.append("} config_param_spec_t;")
    lines.append("")
    lines.append(f"#define CONFIG_PARAM_COUNT {len(C_TABLE_SPECS)}")
    lines.append("")
    lines.append("static const config_param_spec_t config_param_table[CONFIG_PARAM_COUNT] = {")
    for p in C_TABLE_SPECS:
        lines.append(
            f"    {{ {p.c_name}, \"{p.yaml_path}\", {_CLASS_TO_C[p.cls]}, "
            f"{_TYPE_TO_C[p.ptype]}, {_c_float(p.min)}, {_c_float(p.max)}, "
            f"{_BOUND_TO_C[p.bound_kind]}, {_TARGET_TO_C[p.target]} }},")
    lines.append("};")
    lines.append("")
    lines.append("#ifdef __cplusplus")
    lines.append("}")
    lines.append("#endif")
    lines.append("")
    lines.append("#endif // CONFIG_PARAMS_H")
    lines.append("")
    return "\n".join(lines)


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    output_path = os.path.join(here, "config_params.h")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(generate_c_header())
    print(f"[OK] config_params.h généré : {output_path}")
    print(f"     {len(C_TABLE_SPECS)} paramètres dans la table C "
          f"(dont {len(hot_specs_for_target(TARGET_FIRMWARE))} chauds firmware)")


if __name__ == "__main__":
    main()
