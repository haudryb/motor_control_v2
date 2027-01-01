# =============================================================================
# protocole.py — Définition UNIQUE du protocole de communication UDP
# =============================================================================
# Ce fichier est la SOURCE UNIQUE DE VÉRITÉ pour le format des trames échangées
# entre le firmware ESP32 (C) et le simulateur (Python).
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
# =============================================================================

import struct
from dataclasses import dataclass
from typing import List, Tuple

# -----------------------------------------------------------------------------
# Trame SIMULATEUR → ESP32 : données capteurs
# -----------------------------------------------------------------------------
# Envoyée par le simulateur Python vers le firmware ESP32.
# Contient les mesures que de vrais capteurs fourniraient sur hardware réel.
#
# Taille : 16 octets (4 floats × 4 octets)
# Fréquence : une trame par frame de simulation (~24-60 Hz)
# -----------------------------------------------------------------------------
@dataclass
class SensorFrame:
    """Trame de données capteurs envoyée du simulateur vers l'ESP32.

    Attributes:
        ia: Courant de phase A en Ampères
        ib: Courant de phase B en Ampères
        ic: Courant de phase C en Ampères (non utilisé par le FOC mais transmis)
        theta_m: Angle mécanique du rotor en radians (0 à 2π)
                 L'ESP32 calcule theta_e = theta_m * pole_pairs
    """
    ia: float
    ib: float
    ic: float
    theta_m: float

    # Format struct Python : little-endian, 4 floats
    FORMAT: str = '<ffff'
    # Taille en octets : 4 × 4 = 16
    SIZE: int = 16

    def pack(self) -> bytes:
        """Sérialise la trame en bytes pour envoi UDP.

        Returns:
            bytes: 16 octets prête à envoyer sur le réseau
        """
        return struct.pack(self.FORMAT, self.ia, self.ib, self.ic, self.theta_m)

    @classmethod
    def unpack(cls, data: bytes) -> 'SensorFrame':
        """Désérialise une trame reçue depuis le réseau.

        Args:
            data: 16 octets reçus par UDP

        Returns:
            SensorFrame: instance avec les champs remplis

        Raises:
            ValueError: si la taille des données est incorrecte
        """
        if len(data) != cls.SIZE:
            raise ValueError(f"Taille invalide: attendu {cls.SIZE}, reçu {len(data)}")
        values = struct.unpack(cls.FORMAT, data)
        return cls(ia=values[0], ib=values[1], ic=values[2], theta_m=values[3])


# -----------------------------------------------------------------------------
# Trame ESP32 → SIMULATEUR : consignes de tension
# -----------------------------------------------------------------------------
# Envoyée par le firmware ESP32 vers le simulateur Python.
# Contient les tensions triphasées calculées par la boucle FOC.
#
# Taille : 12 octets (3 floats × 4 octets)
# Fréquence : une trame par itération de la boucle FOC (100 Hz = 10 ms)
# -----------------------------------------------------------------------------
@dataclass
class VoltageFrame:
    """Trame de consignes de tension envoyée de l'ESP32 vers le simulateur.

    Attributes:
        va: Tension de phase A en Volts
        vb: Tension de phase B en Volts
        vc: Tension de phase C en Volts
    """
    va: float
    vb: float
    vc: float

    # Format struct Python : little-endian, 3 floats
    FORMAT: str = '<fff'
    # Taille en octets : 3 × 4 = 12
    SIZE: int = 12

    def pack(self) -> bytes:
        """Sérialise la trame en bytes pour envoi UDP.

        Returns:
            bytes: 12 octets prêts à envoyer sur le réseau
        """
        return struct.pack(self.FORMAT, self.va, self.vb, self.vc)

    @classmethod
    def unpack(cls, data: bytes) -> 'VoltageFrame':
        """Désérialise une trame reçue depuis le réseau.

        Args:
            data: 12 octets reçus par UDP

        Returns:
            VoltageFrame: instance avec les champs remplis

        Raises:
            ValueError: si la taille des données est incorrecte
        """
        if len(data) != cls.SIZE:
            raise ValueError(f"Taille invalide: attendu {cls.SIZE}, reçu {len(data)}")
        values = struct.unpack(cls.FORMAT, data)
        return cls(va=values[0], vb=values[1], vc=values[2])


# -----------------------------------------------------------------------------
# Génération du header C
# -----------------------------------------------------------------------------
# Cette fonction génère le fichier protocol.h utilisé par le firmware C.
# Elle est appelée automatiquement quand on exécute ce script directement.
# -----------------------------------------------------------------------------

def _c_type_for_format(fmt_char: str) -> str:
    """Convertit un caractère de format struct Python en type C.

    Args:
        fmt_char: Caractère de format ('f' pour float, 'i' pour int, etc.)

    Returns:
        str: Type C correspondant
    """
    mapping = {
        'f': 'float',
        'd': 'double',
        'i': 'int32_t',
        'I': 'uint32_t',
        'h': 'int16_t',
        'H': 'uint16_t',
        'b': 'int8_t',
        'B': 'uint8_t',
    }
    return mapping.get(fmt_char, 'uint8_t')


def _parse_format(fmt: str) -> List[str]:
    """Extrait les caractères de format d'une string struct Python.

    Args:
        fmt: Format struct (ex: '<ffff')

    Returns:
        List[str]: Liste des caractères de format (ex: ['f', 'f', 'f', 'f'])
    """
    # Ignorer le préfixe d'endianness (<, >, @, =, !)
    if fmt[0] in '<>=!@':
        fmt = fmt[1:]
    return list(fmt)


def generate_c_header() -> str:
    """Génère le contenu du header C protocol.h.

    Returns:
        str: Contenu complet du fichier protocol.h
    """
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

    # Générer la structure SensorFrame (sim → ESP32)
    lines.append("// -----------------------------------------------------------------------------")
    lines.append("// Trame SIMULATEUR → ESP32 : données capteurs (16 octets)")
    lines.append("// -----------------------------------------------------------------------------")
    sf = SensorFrame(0, 0, 0, 0)
    fields = _parse_format(sf.FORMAT)
    field_names = ['ia', 'ib', 'ic', 'theta_m']
    lines.append("typedef struct __attribute__((packed)) {")
    for fname, ftype in zip(field_names, fields):
        ctype = _c_type_for_format(ftype)
        lines.append(f"    {ctype} {fname};")
    lines.append("} sensor_frame_t;")
    lines.append("")
    lines.append(f"#define SENSOR_FRAME_SIZE {sf.SIZE}")
    lines.append("")

    # Générer la structure VoltageFrame (ESP32 → sim)
    lines.append("// -----------------------------------------------------------------------------")
    lines.append("// Trame ESP32 → SIMULATEUR : consignes de tension (12 octets)")
    lines.append("// -----------------------------------------------------------------------------")
    vf = VoltageFrame(0, 0, 0)
    fields = _parse_format(vf.FORMAT)
    field_names = ['va', 'vb', 'vc']
    lines.append("typedef struct __attribute__((packed)) {")
    for fname, ftype in zip(field_names, fields):
        ctype = _c_type_for_format(ftype)
        lines.append(f"    {ctype} {fname};")
    lines.append("} voltage_frame_t;")
    lines.append("")
    lines.append(f"#define VOLTAGE_FRAME_SIZE {vf.SIZE}")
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

    # Déterminer le chemin du fichier de sortie (même répertoire que ce script)
    script_dir = os.path.dirname(os.path.abspath(__file__))
    output_path = os.path.join(script_dir, "protocol.h")

    content = generate_c_header()

    with open(output_path, 'w') as f:
        f.write(content)

    print(f"[OK] protocol.h généré : {output_path}")
    print(f"     SensorFrame  : {SensorFrame.SIZE} octets")
    print(f"     VoltageFrame : {VoltageFrame.SIZE} octets")


if __name__ == "__main__":
    main()
