# =============================================================================
# config_loader.py — Chargement et validation de la configuration YAML
# =============================================================================
# Ce module charge config/default.yaml, le VALIDE (REQ-SAFE-005 : schéma,
# bornes §2.4, cohérence, clamp des limites absolues REQ-SAFE-003) et expose
# les paramètres sous forme d'objets Python typés.
#
# La table des paramètres (classification chaud/froid, bornes, défauts) a pour
# source unique shared/config_params.py ; les limites absolues sont compilées
# dans firmware/main/safety_limits.h (parsées par le validateur).
#
# Usage :
#   from core.config_loader import load_config
#   config = load_config()
#   print(config.motor.pole_pairs)  # 12
#   for w in config.warnings: print(w)   # clamps appliqués au démarrage
#
# Génération du header C : config_to_c_defines(config) -> config_generated.h
# =============================================================================

import os
import sys
import yaml
from dataclasses import dataclass, field
from typing import List, Optional

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "shared"))

from config_validator import (validate_startup_config, ValidationReport,
                             ConfigValidationError, get_path)


# -----------------------------------------------------------------------------
# Dataclasses représentant la structure du fichier YAML
# -----------------------------------------------------------------------------

@dataclass
class NetworkConfig:
    """Configuration réseau (ports UDP, adresses IP)."""
    qemu_host_ip: str = "10.0.2.2"
    esp_port: int = 5000
    sim_port: int = 5001
    esp_cmd_port: int = 5002      # commandes interface → firmware (spec §2.5)
    recv_timeout_ms: int = 8


@dataclass
class MotorConfig:
    """Paramètres physiques du moteur PMSM."""
    type: str = "LG_DirectDrive"
    R: float = 7.0
    L: float = 0.050
    Phi_m: float = 0.15
    pole_pairs: int = 12
    J: float = 0.01
    B: float = 0.01
    sensor_offset_elec: float = 0.0   # CHAUD (REQ-SAFE-007)


@dataclass
class PIConfig:
    """Configuration d'un régulateur PI (gains CHAUDS, bornes §2.4)."""
    Kp: float = 1.0      # défaut spec §2.4 / REQ-FONC-012
    Ki: float = 140.0    # défaut spec §2.4 / REQ-FONC-012
    Vmax: float = 24.0   # borné par ABS_VMAX compilé (REQ-SAFE-003)


@dataclass
class ControlConfig:
    """Paramètres de la boucle de contrôle FOC et de sécurité."""
    foc_period_ms: int = 10
    supervisor_period_ms: int = 1000
    pi_d: PIConfig = field(default_factory=PIConfig)
    pi_q: PIConfig = field(default_factory=PIConfig)
    Iq_reference: float = 0.0   # défaut 0.0 : proposition signalée (voir default.yaml)
    Id_reference: float = 0.0
    stop_ramp_ms: int = 50              # CHAUD (REQ-SAFE-004)
    deadman_timeout_ms: int = 500       # FROID (REQ-SAFE-004)
    sensor_loss_fault_ms: int = 100     # FROID (REQ-SAFE-002)
    arm_max_omega: float = 5.0          # FROID (REQ-SAFE-006)
    overcurrent_a: float = 4.0          # FROID (REQ-SAFE-008)
    angle_drift_warn_rad: float = 0.3   # FROID (REQ-SAFE-007)


@dataclass
class SimulationConfig:
    """Paramètres du simulateur physique (CHAUDS, appliqués côté interface)."""
    physics_dt: float = 0.0001
    substeps_per_frame: int = 50
    display_fps: int = 24
    load_torque: float = 0.0


@dataclass
class HalConfig:
    """Configuration du HAL (backend froid, REQ-FONC-002)."""
    backend: str = "udp"


@dataclass
class QemuConfig:
    """Configuration du lancement QEMU (informatif)."""
    executable: str = "qemu-system-xtensa"
    machine: str = "esp32"
    firmware_path: str = "firmware/build/esp32-pmsm-foc.bin"
    extra_args: List[str] = field(default_factory=list)


@dataclass
class AppConfig:
    """Configuration complète de l'application."""
    network: NetworkConfig = field(default_factory=NetworkConfig)
    motor: MotorConfig = field(default_factory=MotorConfig)
    control: ControlConfig = field(default_factory=ControlConfig)
    simulation: SimulationConfig = field(default_factory=SimulationConfig)
    hal: HalConfig = field(default_factory=HalConfig)
    qemu: QemuConfig = field(default_factory=QemuConfig)
    # Avertissements de validation au démarrage (clamps REQ-SAFE-003/005)
    warnings: List[str] = field(default_factory=list)
    # Dict YAML nettoyé (clampé) — réutilisé par le validateur à chaud
    raw: dict = field(default_factory=dict)


# -----------------------------------------------------------------------------
# Fonction de chargement
# -----------------------------------------------------------------------------

def _find_config_file() -> str:
    """Localise le fichier de configuration default.yaml."""
    env_path = os.environ.get("MOTOR_CONTROL_CONFIG")
    if env_path and os.path.isfile(env_path):
        return env_path

    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(script_dir))
    config_path = os.path.join(project_root, "config", "default.yaml")
    if os.path.isfile(config_path):
        return config_path

    cwd_path = os.path.join(os.getcwd(), "config", "default.yaml")
    if os.path.isfile(cwd_path):
        return cwd_path

    raise FileNotFoundError(
        "Fichier de configuration introuvable. "
        "Créez config/default.yaml ou définissez MOTOR_CONTROL_CONFIG."
    )


def _build_app_config(raw: dict, warnings: List[str]) -> AppConfig:
    """Construit l'AppConfig typé depuis le dict YAML validé/nettoyé."""
    config = AppConfig(warnings=warnings, raw=raw)

    def section(name):
        return raw.get(name, {}) or {}

    net = section("network")
    config.network = NetworkConfig(
        qemu_host_ip=net.get("qemu_host_ip", "10.0.2.2"),
        esp_port=net.get("esp_port", 5000),
        sim_port=net.get("sim_port", 5001),
        esp_cmd_port=net.get("esp_cmd_port", 5002),
        recv_timeout_ms=net.get("recv_timeout_ms", 8),
    )

    mot = section("motor")
    config.motor = MotorConfig(
        type=mot.get("type", "LG_DirectDrive"),
        R=mot.get("R", 7.0),
        L=mot.get("L", 0.050),
        Phi_m=mot.get("Phi_m", 0.15),
        pole_pairs=mot.get("pole_pairs", 12),
        J=mot.get("J", 0.01),
        B=mot.get("B", 0.01),
        sensor_offset_elec=mot.get("sensor_offset_elec", 0.0),
    )

    ctrl = section("control")
    config.control = ControlConfig(
        foc_period_ms=ctrl.get("foc_period_ms", 10),
        supervisor_period_ms=ctrl.get("supervisor_period_ms", 1000),
        pi_d=PIConfig(**{k: v for k, v in (ctrl.get("pi_d") or {}).items()
                         if k in PIConfig.__dataclass_fields__}),
        pi_q=PIConfig(**{k: v for k, v in (ctrl.get("pi_q") or {}).items()
                         if k in PIConfig.__dataclass_fields__}),
        Iq_reference=ctrl.get("Iq_reference", 0.0),
        Id_reference=ctrl.get("Id_reference", 0.0),
        stop_ramp_ms=ctrl.get("stop_ramp_ms", 50),
        deadman_timeout_ms=ctrl.get("deadman_timeout_ms", 500),
        sensor_loss_fault_ms=ctrl.get("sensor_loss_fault_ms", 100),
        arm_max_omega=ctrl.get("arm_max_omega", 5.0),
        overcurrent_a=ctrl.get("overcurrent_a", 4.0),
        angle_drift_warn_rad=ctrl.get("angle_drift_warn_rad", 0.3),
    )

    sim = section("simulation")
    config.simulation = SimulationConfig(
        physics_dt=sim.get("physics_dt", 0.0001),
        substeps_per_frame=sim.get("substeps_per_frame", 50),
        display_fps=sim.get("display_fps", 24),
        load_torque=sim.get("load_torque", 0.0),
    )

    config.hal = HalConfig(backend=section("hal").get("backend", "udp"))

    qemu = section("qemu")
    config.qemu = QemuConfig(
        executable=qemu.get("executable", "qemu-system-xtensa"),
        machine=qemu.get("machine", "esp32"),
        firmware_path=qemu.get("firmware_path", "firmware/build/esp32-pmsm-foc.bin"),
        extra_args=qemu.get("extra_args", []),
    )
    return config


def load_config(path: Optional[str] = None,
                validate: bool = True) -> AppConfig:
    """Charge et VALIDE la configuration depuis un fichier YAML.

    Args:
        path: Chemin optionnel vers le fichier YAML (défaut : localisation
              automatique via _find_config_file())
        validate: si True (défaut), applique la validation REQ-SAFE-005
                  (schéma, bornes, cohérence) et le clamp REQ-SAFE-003.

    Returns:
        AppConfig: configuration complète typée (attribut `warnings` pour
                   les clamps appliqués au démarrage)

    Raises:
        FileNotFoundError: si le fichier n'existe pas
        ConfigValidationError: si la validation échoue (rapport détaillé)
    """
    if path is None:
        path = _find_config_file()

    with open(path, 'r', encoding='utf-8') as f:
        raw = yaml.safe_load(f)

    if raw is None:
        raw = {}

    if validate:
        cleaned, report = validate_startup_config(raw)
        report.raise_if_errors()
        raw = cleaned
        warnings = report.warnings
    else:
        warnings = []

    return _build_app_config(raw, warnings)


# -----------------------------------------------------------------------------
# Génération du header C
# -----------------------------------------------------------------------------

def config_to_c_defines(config: AppConfig) -> str:
    """Génère les #define C de config_generated.h depuis la configuration.

    Le firmware C inclut ce header pour accéder aux mêmes valeurs que
    Python. Les limites absolues NE sont PAS ici : elles sont compilées
    dans safety_limits.h (REQ-SAFE-003, directive §5.4).
    """
    c = config.control
    lines = [
        "/* config_generated.h — Généré automatiquement depuis default.yaml */",
        "/* NE PAS ÉDITER À LA MAIN — régénérez avec : make generate */",
        "/* Validation REQ-SAFE-005 appliquée au chargement (schéma, bornes §2.4, */",
        "/* cohérence). Limites absolues : safety_limits.h (compilées, REQ-SAFE-003). */",
        "",
        "#ifndef CONFIG_GENERATED_H",
        "#define CONFIG_GENERATED_H",
        "",
        "// Network",
        f'#define CONFIG_QEMU_HOST_IP "{config.network.qemu_host_ip}"',
        f'#define CONFIG_ESP_PORT {config.network.esp_port}',
        f'#define CONFIG_SIM_PORT {config.network.sim_port}',
        f'#define CONFIG_ESP_CMD_PORT {config.network.esp_cmd_port}',
        f'#define CONFIG_RECV_TIMEOUT_MS {config.network.recv_timeout_ms}',
        "",
        "// Motor",
        f'#define CONFIG_MOTOR_POLE_PAIRS {config.motor.pole_pairs}',
        f'#define CONFIG_MOTOR_R {config.motor.R}f',
        f'#define CONFIG_MOTOR_L {config.motor.L}f',
        f'#define CONFIG_MOTOR_PHI_M {config.motor.Phi_m}f',
        f'#define CONFIG_MOTOR_J {config.motor.J}f',
        f'#define CONFIG_MOTOR_B {config.motor.B}f',
        f'#define CONFIG_SENSOR_OFFSET_ELEC {config.motor.sensor_offset_elec}f',
        "",
        "// Control",
        f'#define CONFIG_FOC_PERIOD_MS {c.foc_period_ms}',
        f'#define CONFIG_SUPERVISOR_PERIOD_MS {c.supervisor_period_ms}',
        f'#define CONFIG_PI_D_KP {c.pi_d.Kp}f',
        f'#define CONFIG_PI_D_KI {c.pi_d.Ki}f',
        f'#define CONFIG_PI_D_VMAX {c.pi_d.Vmax}f',
        f'#define CONFIG_PI_Q_KP {c.pi_q.Kp}f',
        f'#define CONFIG_PI_Q_KI {c.pi_q.Ki}f',
        f'#define CONFIG_PI_Q_VMAX {c.pi_q.Vmax}f',
        f'#define CONFIG_IQ_REFERENCE {c.Iq_reference}f',
        f'#define CONFIG_ID_REFERENCE {c.Id_reference}f',
        f'#define CONFIG_STOP_RAMP_MS {c.stop_ramp_ms}',
        f'#define CONFIG_DEADMAN_TIMEOUT_MS {c.deadman_timeout_ms}',
        f'#define CONFIG_SENSOR_LOSS_FAULT_MS {c.sensor_loss_fault_ms}',
        f'#define CONFIG_ARM_MAX_OMEGA {c.arm_max_omega}f',
        f'#define CONFIG_OVERCURRENT_A {c.overcurrent_a}f',
        f'#define CONFIG_ANGLE_DRIFT_WARN_RAD {c.angle_drift_warn_rad}f',
        "",
        "// HAL (REQ-FONC-002 : backend sélectionné par le YAML)",
        f'#define CONFIG_HAL_BACKEND "{config.hal.backend}"',
        "",
        "#endif // CONFIG_GENERATED_H",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    config = load_config()
    print("Configuration chargée et validée :")
    print(f"  Moteur : {config.motor.type} ({config.motor.pole_pairs} paires de pôles)")
    print(f"  Ports  : ESP={config.network.esp_port}, SIM={config.network.sim_port}, "
          f"CMD={config.network.esp_cmd_port}")
    print(f"  FOC    : {config.control.foc_period_ms} ms, "
          f"Iq_ref={config.control.Iq_reference} A, "
          f"PI-Q Kp={config.control.pi_q.Kp} Ki={config.control.pi_q.Ki}")
    print(f"  Sécurité: deadman={config.control.deadman_timeout_ms} ms, "
          f"sensor_loss={config.control.sensor_loss_fault_ms} ms, "
          f"overcurrent={config.control.overcurrent_a} A")
    print(f"  Display: {config.simulation.display_fps} FPS max")
    for w in config.warnings:
        print(f"  AVERTISSEMENT: {w}")
