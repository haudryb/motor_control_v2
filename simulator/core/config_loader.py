# =============================================================================
# config_loader.py — Chargement de la configuration YAML centralisée
# =============================================================================
# Ce module charge config/default.yaml et expose les paramètres sous forme
# d'objets Python typés. Toute l'application utilise cette configuration,
# eliminating les magic numbers dispersés dans le code.
#
# Usage :
#   from core.config_loader import load_config
#   config = load_config()
#   print(config.motor.pole_pairs)  # 12
#   print(config.network.esp_port)   # 5000
# =============================================================================

import os
import yaml
from dataclasses import dataclass, field
from typing import List, Optional


# -----------------------------------------------------------------------------
# Dataclasses représentant la structure du fichier YAML
# -----------------------------------------------------------------------------
# Chaque classe correspond à une section du fichier default.yaml.
# Les valeurs par défaut ici servent de fallback si le YAML est incomplet.
# -----------------------------------------------------------------------------

@dataclass
class NetworkConfig:
    """Configuration réseau (ports UDP, adresses IP).

    Attributes:
        qemu_host_ip: IP de l'hôte vue depuis QEMU (défaut: 10.0.2.2)
        esp_port: Port UDP d'écoute du firmware ESP32 (défaut: 5000)
        sim_port: Port UDP d'écoute du simulateur Python (défaut: 5001)
        recv_timeout_ms: Timeout de réception UDP côté firmware en ms (défaut: 8)
    """
    qemu_host_ip: str = "10.0.2.2"
    esp_port: int = 5000
    sim_port: int = 5001
    recv_timeout_ms: int = 8


@dataclass
class MotorConfig:
    """Paramètres physiques du moteur PMSM.

    Attributes:
        type: Désignation du moteur (informatif)
        R: Résistance statorique en Ohms
        L: Inductance statorique en Henry
        Phi_m: Flux des aimants en Weber
        pole_pairs: Nombre de paires de pôles
        J: Inertie du rotor en kg.m^2
        B: Frottements visqueux en N.m.s/rad
    """
    type: str = "LG_DirectDrive"
    R: float = 7.0
    L: float = 0.050
    Phi_m: float = 0.15
    pole_pairs: int = 12
    J: float = 0.01
    B: float = 0.01


@dataclass
class PIConfig:
    """Configuration d'un régulateur PI.

    Attributes:
        Kp: Gain proportionnel en V/A
        Ki: Gain intégral en V/(A.s)
        Vmax: Tension maximale de sortie (saturation + anti-windup)
    """
    Kp: float = 15.0
    Ki: float = 1500.0
    Vmax: float = 24.0


@dataclass
class ControlConfig:
    """Paramètres de la boucle de contrôle FOC.

    Attributes:
        foc_period_ms: Période de la boucle FOC en millisecondes
        supervisor_period_ms: Période du superviseur en millisecondes
        pi_d: Configuration du PI pour l'axe D (flux)
        pi_q: Configuration du PI pour l'axe Q (couple)
        Iq_reference: Consigne de courant Q en Ampères
        Id_reference: Consigne de courant D en Ampères
    """
    foc_period_ms: int = 10
    supervisor_period_ms: int = 1000
    pi_d: PIConfig = field(default_factory=PIConfig)
    pi_q: PIConfig = field(default_factory=PIConfig)
    Iq_reference: float = 1.0
    Id_reference: float = 0.0


@dataclass
class SimulationConfig:
    """Paramètres du simulateur physique.

    Attributes:
        physics_dt: Pas de temps d'intégration en secondes
        substeps_per_frame: Nombre de sub-steps physiques par frame d'affichage
        display_fps: Fréquence d'affichage maximale en images/seconde
        load_torque: Couple de charge en N.m
    """
    physics_dt: float = 0.0001
    substeps_per_frame: int = 160
    display_fps: int = 24
    load_torque: float = 0.0


@dataclass
class HalConfig:
    """Configuration du HAL (Hardware Abstraction Layer).

    Attributes:
        backend: Backend utilisé ("udp" pour simulation, "real" pour hardware)
    """
    backend: str = "udp"


@dataclass
class QemuConfig:
    """Configuration du lancement QEMU.

    Attributes:
        executable: Nom de l'exécutable QEMU
        machine: Type de machine à émuler
        firmware_path: Chemin relatif vers le firmware compilé
        extra_args: Arguments supplémentaires passés à QEMU
    """
    executable: str = "qemu-system-xtensa"
    machine: str = "esp32"
    firmware_path: str = "firmware/build/esp32-pmsm-foc.bin"
    extra_args: List[str] = field(default_factory=list)


@dataclass
class AppConfig:
    """Configuration complète de l'application.

    Regroupe toutes les sections du fichier YAML sous un seul objet.
    """
    network: NetworkConfig = field(default_factory=NetworkConfig)
    motor: MotorConfig = field(default_factory=MotorConfig)
    control: ControlConfig = field(default_factory=ControlConfig)
    simulation: SimulationConfig = field(default_factory=SimulationConfig)
    hal: HalConfig = field(default_factory=HalConfig)
    qemu: QemuConfig = field(default_factory=QemuConfig)


# -----------------------------------------------------------------------------
# Fonction de chargement
# -----------------------------------------------------------------------------

def _find_config_file() -> str:
    """Localise le fichier de configuration default.yaml.

    Cherche dans l'ordre :
    1. Variable d'environnement MOTOR_CONTROL_CONFIG
    2. Répertoire config/ relatif à la racine du projet
    3. Répertoire courant

    Returns:
        str: Chemin absolu vers le fichier de configuration

    Raises:
        FileNotFoundError: si aucun fichier de configuration n'est trouvé
    """
    # 1. Variable d'environnement
    env_path = os.environ.get("MOTOR_CONTROL_CONFIG")
    if env_path and os.path.isfile(env_path):
        return env_path

    # 2. Chercher par rapport à ce fichier (remonter de 2 niveaux : core/ -> simulator/ -> root/)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(os.path.dirname(script_dir))
    config_path = os.path.join(project_root, "config", "default.yaml")
    if os.path.isfile(config_path):
        return config_path

    # 3. Répertoire courant
    cwd_path = os.path.join(os.getcwd(), "config", "default.yaml")
    if os.path.isfile(cwd_path):
        return cwd_path

    raise FileNotFoundError(
        "Fichier de configuration introuvable. "
        "Créez config/default.yaml ou définissez MOTOR_CONTROL_CONFIG."
    )


def load_config(path: Optional[str] = None) -> AppConfig:
    """Charge la configuration depuis un fichier YAML.

    Args:
        path: Chemin optionnel vers le fichier YAML.
              Si None, utilise _find_config_file() pour le localiser.

    Returns:
        AppConfig: Configuration complète typée

    Raises:
        FileNotFoundError: si le fichier n'existe pas
        yaml.YAMLError: si le YAML est mal formé
    """
    if path is None:
        path = _find_config_file()

    with open(path, 'r', encoding='utf-8') as f:
        raw = yaml.safe_load(f)

    if raw is None:
        raw = {}

    # Construire les sous-configurations en ignorant les clés inconnues
    # (permet d'ajouter des commentaires ou des clés futures sans casser)
    config = AppConfig()

    if "network" in raw:
        config.network = NetworkConfig(**{
            k: v for k, v in raw["network"].items()
            if k in NetworkConfig.__dataclass_fields__
        })

    if "motor" in raw:
        config.motor = MotorConfig(**{
            k: v for k, v in raw["motor"].items()
            if k in MotorConfig.__dataclass_fields__
        })

    if "control" in raw:
        ctrl_raw = raw["control"]
        config.control = ControlConfig(
            foc_period_ms=ctrl_raw.get("foc_period_ms", 10),
            supervisor_period_ms=ctrl_raw.get("supervisor_period_ms", 1000),
            pi_d=PIConfig(**{
                k: v for k, v in ctrl_raw.get("pi_d", {}).items()
                if k in PIConfig.__dataclass_fields__
            }),
            pi_q=PIConfig(**{
                k: v for k, v in ctrl_raw.get("pi_q", {}).items()
                if k in PIConfig.__dataclass_fields__
            }),
            Iq_reference=ctrl_raw.get("Iq_reference", 1.0),
            Id_reference=ctrl_raw.get("Id_reference", 0.0),
        )

    if "simulation" in raw:
        config.simulation = SimulationConfig(**{
            k: v for k, v in raw["simulation"].items()
            if k in SimulationConfig.__dataclass_fields__
        })

    if "hal" in raw:
        config.hal = HalConfig(**{
            k: v for k, v in raw["hal"].items()
            if k in HalConfig.__dataclass_fields__
        })

    if "qemu" in raw:
        config.qemu = QemuConfig(**{
            k: v for k, v in raw["qemu"].items()
            if k in QemuConfig.__dataclass_fields__
        })

    return config


def config_to_c_defines(config: AppConfig) -> str:
    """Génère des #define C à partir de la configuration.

    Cette fonction permet de partager la configuration entre Python et C.
    Le firmware C peut inclure le header généré pour accéder aux mêmes valeurs.

    Args:
        config: Configuration complète

    Returns:
        str: Contenu d'un header C avec des #define
    """
    lines = [
        "/* config_generated.h — Généré automatiquement depuis default.yaml */",
        "/* NE PAS ÉDITER À LA MAIN */",
        "",
        "#ifndef CONFIG_GENERATED_H",
        "#define CONFIG_GENERATED_H",
        "",
        "// Network",
        f'#define CONFIG_ESP_PORT {config.network.esp_port}',
        f'#define CONFIG_SIM_PORT {config.network.sim_port}',
        f'#define CONFIG_RECV_TIMEOUT_MS {config.network.recv_timeout_ms}',
        "",
        "// Motor",
        f'#define CONFIG_MOTOR_POLE_PAIRS {config.motor.pole_pairs}',
        f'#define CONFIG_MOTOR_R {config.motor.R}f',
        f'#define CONFIG_MOTOR_L {config.motor.L}f',
        f'#define CONFIG_MOTOR_PHI_M {config.motor.Phi_m}f',
        f'#define CONFIG_MOTOR_J {config.motor.J}f',
        f'#define CONFIG_MOTOR_B {config.motor.B}f',
        "",
        "// Control",
        f'#define CONFIG_FOC_PERIOD_MS {config.control.foc_period_ms}',
        f'#define CONFIG_SUPERVISOR_PERIOD_MS {config.control.supervisor_period_ms}',
        f'#define CONFIG_PI_D_KP {config.control.pi_d.Kp}f',
        f'#define CONFIG_PI_D_KI {config.control.pi_d.Ki}f',
        f'#define CONFIG_PI_D_VMAX {config.control.pi_d.Vmax}f',
        f'#define CONFIG_PI_Q_KP {config.control.pi_q.Kp}f',
        f'#define CONFIG_PI_Q_KI {config.control.pi_q.Ki}f',
        f'#define CONFIG_PI_Q_VMAX {config.control.pi_q.Vmax}f',
        f'#define CONFIG_IQ_REFERENCE {config.control.Iq_reference}f',
        f'#define CONFIG_ID_REFERENCE {config.control.Id_reference}f',
        "",
        "#endif // CONFIG_GENERATED_H",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    # Test : charger et afficher la configuration
    config = load_config()
    print("Configuration chargée :")
    print(f"  Moteur : {config.motor.type} ({config.motor.pole_pairs} paires de pôles)")
    print(f"  Ports  : ESP={config.network.esp_port}, SIM={config.network.sim_port}")
    print(f"  FOC    : {config.control.foc_period_ms} ms, Iq_ref={config.control.Iq_reference} A")
    print(f"  Display: {config.simulation.display_fps} FPS max")
