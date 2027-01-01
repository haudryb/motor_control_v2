# =============================================================================
# config_journal.py — Journal persistant des applications de configuration
# =============================================================================
# REQ-FONC-008 : « chaque application de config (chaud ou démarrage) est
# journalisée avec horodatage, auteur (interface/humain), valeurs
# AVANT/APRÈS. Fichier journal config_journal.log persistant. »
#
# Format d'une ligne (valeurs séparées par « | ») :
#   <timestamp ISO 8601> | <auteur> | <chemin YAML> | <AVANT> | <APRÈS>
#   2025-01-01T12:00:00.000 | interface | control.pi_q.Kp | 1.0 | 2.0
#
# Le module ne dépend NI de Qt NI de numpy : réutilisable par les tests
# headless (TEST-S-126).
#
# Traçabilité : REQ-FONC-008, TEST-S-126.
# =============================================================================

import threading
from datetime import datetime
from typing import Any, Dict, List, Tuple


def _flatten(raw: Any, prefix: str = "") -> Dict[str, Any]:
    """Aplatit un dict imbriqué en chemins pointés (« control.pi_q.Kp »)."""
    flat: Dict[str, Any] = {}
    if isinstance(raw, dict):
        for key, value in raw.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            flat.update(_flatten(value, path))
    else:
        flat[prefix] = raw
    return flat


class ConfigJournal:
    """Journal persistant des applications de configuration (REQ-FONC-008).

    Écrit des lignes horodatées ISO 8601 dans un fichier texte persistant
    (racine du projet par défaut) :
        timestamp | auteur | paramètre | AVANT | APRÈS

    Example:
        >>> journal = ConfigJournal("config_journal.log")
        >>> journal.log_apply("interface", [("control.pi_q.Kp", 1.0, 2.0)])
        >>> journal.log_startup(config)  # AppConfig ou dict YAML brut
    """

    def __init__(self, filepath: str = "config_journal.log"):
        """Initialise le journal.

        Args:
            filepath: Chemin du fichier journal (créé à la première écriture,
                      ouvert en ajout pour conserver l'historique).
        """
        self.filepath = filepath
        self._lock = threading.Lock()

    # -------------------------------------------------------------------------
    # Écriture bas niveau
    # -------------------------------------------------------------------------

    def _append_lines(self, lines: List[str]) -> None:
        """Ajoute des lignes au fichier journal (thread-safe)."""
        if not lines:
            return
        with self._lock:
            with open(self.filepath, "a", encoding="utf-8") as f:
                for line in lines:
                    f.write(line + "\n")

    @staticmethod
    def _timestamp() -> str:
        """Horodatage ISO 8601 courant (millisecondes)."""
        return datetime.now().isoformat(timespec="milliseconds")

    # -------------------------------------------------------------------------
    # API publique
    # -------------------------------------------------------------------------

    def log_apply(self, author: str,
                  changes: List[Tuple[str, Any, Any]]) -> None:
        """Journalise une application de configuration (REQ-FONC-008).

        Args:
            author: Auteur du changement (« interface », « humain »...)
            changes: Liste de (chemin_yaml, valeur_avant, valeur_après)
        """
        ts = self._timestamp()
        lines = [
            f"{ts} | {author} | {path} | {avant} | {apres}"
            for path, avant, apres in changes
        ]
        self._append_lines(lines)

    def log_startup(self, config: Any) -> None:
        """Journalise l'application initiale de la configuration (démarrage).

        Args:
            config: AppConfig (attribut .raw utilisé) ou dict YAML brut.
                    Chaque paramètre feuille est journalisé avec AVANT=(init).
        """
        raw = getattr(config, "raw", config)
        ts = self._timestamp()
        lines = [f"# === {ts} : application initiale de la configuration "
                 f"(démarrage interface) ==="]
        for path, value in sorted(_flatten(raw).items()):
            lines.append(f"{ts} | demarrage | {path} | (init) | {value}")
        self._append_lines(lines)
