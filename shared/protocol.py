# =============================================================================
# protocol.py — Définition UNIQUE du protocole de communication UDP
# =============================================================================
# Ce fichier est la SOURCE UNIQUE DE VÉRITÉ pour le format des trames échangées
# entre le firmware ESP32 (C) et le simulateur/interface (Python).
#
# Principe :
#   1. On définit les structures de données ICI en Python
#   2. On génère automatiquement le header C (protocol.h) depuis ce fichier
#   3. Plus jamais de désynchronisation entre C et Python !
#
# Pour régénérer le header C après modification :
#   python3 shared/protocol.py
#
# Format des trames :
#   - Little-endian ('<') car ESP32 et x86 sont tous deux little-endian
#   - Floats 32 bits (format 'f') pour compacité réseau
#   - Structures packed (pas de padding) pour taille prévisible
#
# Trames (spec §2.5) :
#   - SensorFrame       sim → ESP32   (port esp_port)      16 octets
#   - CommandFrame      interface → ESP32 (port esp_cmd_port) 10 octets
#   - VoltageFrame      ESP32 → sim   (port sim_port)      12 octets
#   - StatusFrame       ESP32 → interface (port sim_port)  48 octets
#   - ConfigApplyResult ESP32 → interface (port sim_port)  24 octets
#
# Le simulateur démultiplexe les trames ESP32 → sim par leur taille
# (12 / 48 / 24 octets, toutes distinctes).
#
# Traçabilité : REQ-FONC-004, REQ-FONC-005, REQ-FONC-006, REQ-FONC-007,
# REQ-SAFE-001..010 (commandes ARM/DISARM/SET_IQ/STOP/ACK/HEARTBEAT/SET_CONFIG).
# =============================================================================

import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import ClassVar, List, Tuple


# -----------------------------------------------------------------------------
# Énumérations du protocole (générées dans protocol.h côté C)
# -----------------------------------------------------------------------------

class CommandId(IntEnum):
    """Types de commandes interface → ESP32 (spec §2.5, REQ-FONC-006)."""
    ARM = 1            # IDLE → ARMED (si omega < arm_max_omega, REQ-SAFE-006)
    DISARM = 2         # ARMED/RUNNING → IDLE
    SET_IQ = 3         # Consigne Iq (clampée par REQ-SAFE-003)
    STOP = 4           # Rampe à zéro en stop_ramp_ms puis IDLE (REQ-SAFE-004)
    ACK = 5            # Acquittement FAULT (manuel, REQ-SAFE-001)
    HEARTBEAT = 6      # Deadman : preuve de vie de l'interface (REQ-SAFE-004)
    SET_CONFIG = 7     # Ajoute (param_id, value) au batch de config à chaud
    CONFIG_COMMIT = 8  # Valide et applique atomiquement le batch (REQ-SAFE-005)
    # Hook de test uniquement (COMPILÉ SEULEMENT si CONFIG_MC_TEST_HOOKS) :
    TEST_HANG = 128    # TEST-S-111 : simule un gel de la boucle FOC


class McState(IntEnum):
    """États de la machine à états du contrôleur (spec §2.1)."""
    SELF_TEST = 0
    IDLE = 1
    ARMED = 2
    RUNNING = 3
    FAULT = 4


class FaultCause(IntEnum):
    """Causes de passage en FAULT (télémétrie, REQ-FONC-007)."""
    NONE = 0
    SELF_TEST = 1       # Échec de l'auto-test au démarrage (REQ-SAFE-010)
    SENSOR_LOSS = 2     # Perte capteurs persistante (REQ-SAFE-002)
    DEADMAN = 3         # Deadman expiré (REQ-SAFE-004) — transition vers IDLE,
                        # pas FAULT ; la cause est journalisée pour diagnostic
    OVERCURRENT = 4     # Surintensité logique (REQ-SAFE-008)
    WATCHDOG = 5        # Gel de la boucle FOC (REQ-SAFE-009)
    CONFIG = 6          # Configuration invalide (REQ-SAFE-005)
    OVERSPEED = 7       # Réservé (proposition, voir docs)


class ConfigReason(IntEnum):
    """Raisons de rejet d'une configuration à chaud (REQ-SAFE-005)."""
    NONE = 0
    OUT_OF_BOUNDS = 1   # Hors bornes min/max (§2.4)
    COLD_PARAM = 2      # "paramètre froid, redémarrage requis" (§2.4)
    UNKNOWN_PARAM = 3   # param_id inconnu
    COHERENCE = 4       # Cohérence inter-paramètres violée (§2.4)
    INVALID = 5         # Type/schéma invalide
    INVALID_TARGET = 6  # Paramètre simulateur, non applicable au firmware


class ConfigStatus(IntEnum):
    """Résultat global d'une application de configuration."""
    OK = 0
    REJECTED = 1


class CmdResult(IntEnum):
    """Résultat de la dernière commande reçue (télémétrie StatusFrame)."""
    NONE = 0
    OK = 1
    REJECTED = 2
    ARM_REFUSED_OMEGA = 3   # ARM refusé : omega > arm_max_omega (REQ-SAFE-006)
    ACK_REFUSED = 4         # ACK refusé : cause du défaut encore présente
    UNKNOWN_CMD = 5


class StatusFlags:
    """Bits du champ flags de StatusFrame."""
    OUTPUT_ENABLED = 0x01      # Sorties tensions autorisées (ARMED/RUNNING)
    ANGLE_DRIFT_ALERT = 0x02   # Alerte dérive d'angle (REQ-SAFE-007)
    RAMPING = 0x04             # Rampe d'arrêt en cours (REQ-SAFE-004)
    DEADMAN_TRIGGERED = 0x08   # Deadman expiré (REQ-SAFE-004) — effacé au prochain ARM


# -----------------------------------------------------------------------------
# CRC-16/CCITT (poly 0x1021, init 0xFFFF) — identique en C (command_link.c)
# -----------------------------------------------------------------------------

def crc16_ccitt(data: bytes) -> int:
    """Calcule le CRC-16/CCITT-FALSE d'un buffer.

    Utilisé par CommandFrame pour détecter les trames corrompues (spec §2.5 :
    « CRC ou compteur de séquence »). L'implémentation C dans
    firmware/main/command_link.c doit produire exactement les mêmes valeurs
    (vérifié par les tests host et sim sur des vecteurs communs).
    """
    crc = 0xFFFF
    for byte in data:
        crc ^= (byte << 8) & 0xFFFF
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


# -----------------------------------------------------------------------------
# Base commune des trames
# -----------------------------------------------------------------------------

def _format_from_fields(fields: List[Tuple[str, str, int]]) -> str:
    """Construit la string de format struct depuis la liste de champs."""
    fmt = '<'
    for _name, fchar, count in fields:
        fmt += fchar * count
    return fmt


@dataclass
class _Frame:
    """Base : pack/unpack génériques pilotés par FIELDS."""

    FIELDS: ClassVar[List[Tuple[str, str, int]]] = []  # (nom, format, count)
    FORMAT: ClassVar[str] = ''
    SIZE: ClassVar[int] = 0

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        cls.FORMAT = _format_from_fields(cls.FIELDS)
        cls.SIZE = struct.calcsize(cls.FORMAT)

    def pack(self) -> bytes:
        values = []
        for name, _fchar, count in self.FIELDS:
            v = getattr(self, name)
            if count == 1:
                values.append(v)
            else:
                values.extend(v)
        return struct.pack(self.FORMAT, *values)

    @classmethod
    def unpack(cls, data: bytes):
        if len(data) != cls.SIZE:
            raise ValueError(f"Taille invalide: attendu {cls.SIZE}, reçu {len(data)}")
        values = struct.unpack(cls.FORMAT, data)
        kwargs = {}
        idx = 0
        for name, _fchar, count in cls.FIELDS:
            if count == 1:
                kwargs[name] = values[idx]
                idx += 1
            else:
                kwargs[name] = list(values[idx:idx + count])
                idx += count
        return cls(**kwargs)


# -----------------------------------------------------------------------------
# Trame SIMULATEUR → ESP32 : données capteurs (16 octets)
# -----------------------------------------------------------------------------
@dataclass
class SensorFrame(_Frame):
    """Trame de données capteurs envoyée du simulateur vers l'ESP32.

    Attributes:
        ia: Courant de phase A en Ampères
        ib: Courant de phase B en Ampères
        ic: Courant de phase C en Ampères (transmis, non utilisé par le FOC)
        theta_m: Angle mécanique du rotor en radians (0 à 2π)
                 L'ESP32 calcule theta_e = theta_m * pole_pairs + sensor_offset_elec
    """
    ia: float
    ib: float
    ic: float
    theta_m: float

    FIELDS: ClassVar[List[Tuple[str, str, int]]] = [
        ('ia', 'f', 1), ('ib', 'f', 1), ('ic', 'f', 1), ('theta_m', 'f', 1),
    ]


# -----------------------------------------------------------------------------
# Trame ESP32 → SIMULATEUR : consignes de tension (12 octets)
# -----------------------------------------------------------------------------
@dataclass
class VoltageFrame(_Frame):
    """Trame de consignes de tension envoyée de l'ESP32 vers le simulateur.

    Attributes:
        va: Tension de phase A en Volts
        vb: Tension de phase B en Volts
        vc: Tension de phase C en Volts
    """
    va: float
    vb: float
    vc: float

    FIELDS: ClassVar[List[Tuple[str, str, int]]] = [
        ('va', 'f', 1), ('vb', 'f', 1), ('vc', 'f', 1),
    ]


# -----------------------------------------------------------------------------
# Trame INTERFACE → ESP32 : commandes (10 octets) — spec §2.5
# -----------------------------------------------------------------------------
@dataclass
class CommandFrame(_Frame):
    """Trame de commande envoyée de l'interface vers l'ESP32.

    Attributes:
        cmd: Type de commande (CommandId)
        param_id: Identifiant de paramètre pour SET_CONFIG (0 sinon)
        value: Valeur associée (consigne Iq pour SET_IQ, valeur pour SET_CONFIG)
        seq: Compteur de séquence (incrémenté à chaque commande émise)
        crc: CRC-16/CCITT calculé sur les 8 premiers octets
    """
    cmd: int
    param_id: int
    value: float
    seq: int
    crc: int = 0

    FIELDS: ClassVar[List[Tuple[str, str, int]]] = [
        ('cmd', 'B', 1), ('param_id', 'B', 1), ('value', 'f', 1),
        ('seq', 'H', 1), ('crc', 'H', 1),
    ]

    def pack(self) -> bytes:
        """Sérialise en calculant le CRC sur les 8 premiers octets."""
        body = struct.pack('<BBfH', self.cmd, self.param_id, self.value, self.seq)
        self.crc = crc16_ccitt(body)
        return body + struct.pack('<H', self.crc)

    @classmethod
    def unpack(cls, data: bytes) -> 'CommandFrame':
        frame = super().unpack(data)
        body = data[:8]
        expected = crc16_ccitt(body)
        if frame.crc != expected:
            raise ValueError(f"CRC invalide: attendu {expected:#06x}, reçu {frame.crc:#06x}")
        return frame

    @classmethod
    def build(cls, cmd: CommandId, value: float = 0.0, param_id: int = 0,
              seq: int = 0) -> 'CommandFrame':
        """Construit une trame de commande prête à envoyer."""
        return cls(cmd=int(cmd), param_id=param_id, value=float(value), seq=seq & 0xFFFF)


# -----------------------------------------------------------------------------
# Trame ESP32 → INTERFACE : télémétrie d'état (48 octets) — spec §2.5
# -----------------------------------------------------------------------------
@dataclass
class StatusFrame(_Frame):
    """Trame de télémétrie envoyée par l'ESP32 à chaque itération FOC (≥ 10 Hz).

    Expose l'état complet de la machine à états (spec §2.1 : « L'état complet
    (état courant, cause du dernier FAULT, compteurs) est exposé en télémétrie »)
    et les grandeurs mesurées (REQ-FONC-004).

    Attributes:
        state: État courant (McState)
        fault_cause: Cause du dernier FAULT (FaultCause)
        flags: Bits StatusFlags (sorties actives, alerte dérive, rampe)
        last_cmd_id: Dernière commande reçue (CommandId)
        last_cmd_result: Résultat de la dernière commande (CmdResult)
        reserved: Réservé (alignement)
        id_meas: Courant Id mesuré (A)
        iq_meas: Courant Iq mesuré (A)
        omega_meas: Vitesse mécanique estimée (rad/s)
        va/vb/vc: Tensions triphasées appliquées (V)
        iq_ref_eff: Consigne Iq effective après clamp/rampe (A)
        id_ref_eff: Consigne Id effective après clamp (A)
        read_error_count: Compteur total d'erreurs de lecture capteurs
        foc_iterations: Compteur d'itérations de la boucle FOC (horloge virtuelle,
                        critère de test sous QEMU — spec §4.0)
        config_rev: Révision de la configuration active (incrémentée à chaque
                    application de config à chaud acceptée)
        consecutive_sensor_errors: Erreurs de lecture capteurs consécutives
    """
    state: int
    fault_cause: int
    flags: int
    last_cmd_id: int
    last_cmd_result: int
    reserved: int
    id_meas: float
    iq_meas: float
    omega_meas: float
    va: float
    vb: float
    vc: float
    iq_ref_eff: float
    id_ref_eff: float
    read_error_count: int
    foc_iterations: int
    config_rev: int
    consecutive_sensor_errors: int

    FIELDS: ClassVar[List[Tuple[str, str, int]]] = [
        ('state', 'B', 1), ('fault_cause', 'B', 1), ('flags', 'B', 1),
        ('last_cmd_id', 'B', 1), ('last_cmd_result', 'B', 1), ('reserved', 'B', 1),
        ('id_meas', 'f', 1), ('iq_meas', 'f', 1), ('omega_meas', 'f', 1),
        ('va', 'f', 1), ('vb', 'f', 1), ('vc', 'f', 1),
        ('iq_ref_eff', 'f', 1), ('id_ref_eff', 'f', 1),
        ('read_error_count', 'H', 1), ('foc_iterations', 'I', 1),
        ('config_rev', 'H', 1), ('consecutive_sensor_errors', 'H', 1),
    ]


# -----------------------------------------------------------------------------
# Trame ESP32 → INTERFACE : résultat d'application de config (24 octets)
# -----------------------------------------------------------------------------
@dataclass
class ConfigApplyResult(_Frame):
    """Résultat d'une application de configuration à chaud (REQ-SAFE-005).

    En cas de rejet, la liste détaillée des rejets est renvoyée à l'interface
    (spec §2.5 : « ConfigApplyResult : succès ou liste détaillée des rejets »).

    Attributes:
        status: ConfigStatus.OK ou REJECTED
        num_rejects: Nombre de rejets dans la liste (0 si succès)
        config_rev: Révision de config après application (inchangée si rejet)
        reject_param_ids: param_id de chaque paramètre rejeté (jusqu'à 8)
        reject_reasons: ConfigReason de chaque rejet
        value_echo: Valeur effective appliquée (si succès, dernier paramètre)
    """
    status: int
    num_rejects: int
    config_rev: int
    reject_param_ids: List[int]
    reject_reasons: List[int]
    value_echo: float

    MAX_REJECTS: ClassVar[int] = 8
    FIELDS: ClassVar[List[Tuple[str, str, int]]] = [
        ('status', 'B', 1), ('num_rejects', 'B', 1), ('config_rev', 'H', 1),
        ('reject_param_id', 'B', MAX_REJECTS), ('reject_reason', 'B', MAX_REJECTS),
        ('value_echo', 'f', 1),
    ]

    def pack(self) -> bytes:
        ids = list(self.reject_param_ids)[:self.MAX_REJECTS]
        reasons = list(self.reject_reasons)[:self.MAX_REJECTS]
        ids += [0] * (self.MAX_REJECTS - len(ids))
        reasons += [0] * (self.MAX_REJECTS - len(reasons))
        return struct.pack(
            self.FORMAT, self.status, self.num_rejects, self.config_rev,
            *ids, *reasons, self.value_echo)

    @classmethod
    def unpack(cls, data: bytes) -> 'ConfigApplyResult':
        if len(data) != cls.SIZE:
            raise ValueError(f"Taille invalide: attendu {cls.SIZE}, reçu {len(data)}")
        values = struct.unpack(cls.FORMAT, data)
        status, num_rejects, config_rev = values[0], values[1], values[2]
        ids = list(values[3:3 + cls.MAX_REJECTS])
        reasons = list(values[3 + cls.MAX_REJECTS:3 + 2 * cls.MAX_REJECTS])
        value_echo = values[3 + 2 * cls.MAX_REJECTS]
        n = min(num_rejects, cls.MAX_REJECTS)
        return cls(status=status, num_rejects=num_rejects, config_rev=config_rev,
                   reject_param_ids=ids[:n], reject_reasons=reasons[:n],
                   value_echo=value_echo)


# -----------------------------------------------------------------------------
# Régistre des trames (pour la génération du header C et les tests)
# -----------------------------------------------------------------------------

FRAMES = [SensorFrame, VoltageFrame, CommandFrame, StatusFrame, ConfigApplyResult]

# Tailles distinctes : le simulateur démultiplexe les trames ESP32 → sim
# (VoltageFrame / StatusFrame / ConfigApplyResult) par leur taille.
_SIZES = [f.SIZE for f in FRAMES]
assert len(_SIZES) == len(set(_SIZES)), f"Tailles de trames non distinctes: {_SIZES}"


# -----------------------------------------------------------------------------
# Génération du header C
# -----------------------------------------------------------------------------

_C_TYPE = {
    'f': 'float', 'd': 'double',
    'i': 'int32_t', 'I': 'uint32_t',
    'h': 'int16_t', 'H': 'uint16_t',
    'b': 'int8_t', 'B': 'uint8_t',
}

# Nom C de chaque trame, commentaire de direction, macro de taille
_FRAME_C_NAMES = {
    'SensorFrame': ('sensor_frame_t', 'Trame SIMULATEUR -> ESP32 : donnees capteurs (port esp_port)', 'SENSOR_FRAME_SIZE'),
    'VoltageFrame': ('voltage_frame_t', 'Trame ESP32 -> SIMULATEUR : consignes de tension (port sim_port)', 'VOLTAGE_FRAME_SIZE'),
    'CommandFrame': ('command_frame_t', 'Trame INTERFACE -> ESP32 : commandes (port esp_cmd_port)', 'COMMAND_FRAME_SIZE'),
    'StatusFrame': ('status_frame_t', 'Trame ESP32 -> INTERFACE : telemetrie d etat (port sim_port)', 'STATUS_FRAME_SIZE'),
    'ConfigApplyResult': ('config_apply_result_t', 'Trame ESP32 -> INTERFACE : resultat config a chaud (port sim_port)', 'CONFIG_APPLY_RESULT_SIZE'),
}

# Correspondance nom de champ Python -> nom de champ C (tableaux inclus)
_FIELD_C_NAMES = {
    'reject_param_ids': 'reject_param_id',
    'reject_reasons': 'reject_reason',
}


def _gen_enum(lines: List[str], py_enum, c_name: str, comment: str) -> None:
    lines.append(f"// {comment}")
    lines.append(f"typedef enum {{")
    members = list(py_enum)
    for i, m in enumerate(members):
        comma = ',' if i < len(members) - 1 else ''
        lines.append(f"    {c_name}_{m.name} = {int(m)}{comma}")
    lines.append(f"}} {c_name.lower()}_t;")
    lines.append("")


def generate_c_header() -> str:
    """Génère le contenu du header C protocol.h."""
    lines = []
    lines.append("/**")
    lines.append(" * protocol.h — Définition du protocole UDP (GÉNÉRÉ AUTOMATIQUEMENT)")
    lines.append(" *")
    lines.append(" * NE PAS ÉDITER CE FICHIER À LA MAIN !")
    lines.append(" * Il est généré depuis shared/protocol.py.")
    lines.append(" * Pour modifier le protocole, éditez protocol.py puis régénérez :")
    lines.append(" *   python3 shared/protocol.py")
    lines.append(" */")
    lines.append("")
    lines.append("#ifndef PROTOCOL_H")
    lines.append("#define PROTOCOL_H")
    lines.append("")
    lines.append("#include <stdint.h>")
    lines.append("")
    lines.append("#ifdef __cplusplus")
    lines.append('extern "C" {')
    lines.append("#endif")
    lines.append("")

    # --- Énumérations ---
    lines.append("// -----------------------------------------------------------------------------")
    lines.append("// Énumérations du protocole (source : shared/protocol.py)")
    lines.append("// -----------------------------------------------------------------------------")
    lines.append("")
    _gen_enum(lines, CommandId, "CMD", "Types de commandes interface -> ESP32 (spec §2.5)")
    _gen_enum(lines, McState, "MC_STATE", "Etats de la machine a etats (spec §2.1)")
    _gen_enum(lines, FaultCause, "MC_FAULT", "Causes de FAULT (telemetrie)")
    _gen_enum(lines, ConfigReason, "CONFIG_REASON", "Raisons de rejet de config (REQ-SAFE-005)")
    _gen_enum(lines, ConfigStatus, "CONFIG_STATUS", "Resultat global d application de config")
    _gen_enum(lines, CmdResult, "CMD_RESULT", "Resultat de la derniere commande recue")
    lines.append("// Bits du champ flags de status_frame_t")
    lines.append(f"#define STATUS_FLAG_OUTPUT_ENABLED   {StatusFlags.OUTPUT_ENABLED:#04x}")
    lines.append(f"#define STATUS_FLAG_ANGLE_DRIFT_ALERT {StatusFlags.ANGLE_DRIFT_ALERT:#04x}")
    lines.append(f"#define STATUS_FLAG_RAMPING          {StatusFlags.RAMPING:#04x}")
    lines.append(f"#define STATUS_FLAG_DEADMAN_TRIGGERED {StatusFlags.DEADMAN_TRIGGERED:#04x}")
    lines.append("")
    lines.append("// CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF) — implémenté dans command_link.c")
    lines.append("uint16_t protocol_crc16(const uint8_t *data, uint32_t len);")
    lines.append("")

    # --- Structures de trames ---
    for frame in FRAMES:
        c_name, comment, size_macro = _FRAME_C_NAMES[frame.__name__]
        lines.append("// -----------------------------------------------------------------------------")
        lines.append(f"// {comment}")
        lines.append(f"// Taille : {frame.SIZE} octets")
        lines.append("// -----------------------------------------------------------------------------")
        lines.append("typedef struct __attribute__((packed)) {")
        for name, fchar, count in frame.FIELDS:
            ctype = _C_TYPE[fchar]
            c_field = _FIELD_C_NAMES.get(name, name)
            if count == 1:
                lines.append(f"    {ctype} {c_field};")
            else:
                lines.append(f"    {ctype} {c_field}[{count}];")
        lines.append(f"}} {c_name};")
        lines.append("")
        lines.append(f"#define {size_macro} {frame.SIZE}")
        lines.append("")

    lines.append("#ifdef __cplusplus")
    lines.append("}")
    lines.append("#endif")
    lines.append("")
    lines.append("#endif // PROTOCOL_H")
    lines.append("")
    return "\n".join(lines)


def main():
    """Point d'entrée : génère protocol.h dans le répertoire shared/."""
    import os

    script_dir = os.path.dirname(os.path.abspath(__file__))
    output_path = os.path.join(script_dir, "protocol.h")

    content = generate_c_header()

    with open(output_path, 'w') as f:
        f.write(content)

    print(f"[OK] protocol.h généré : {output_path}")
    for frame in FRAMES:
        print(f"     {frame.__name__:<20s}: {frame.SIZE} octets")


if __name__ == "__main__":
    main()
