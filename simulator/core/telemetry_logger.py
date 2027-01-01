# =============================================================================
# telemetry_logger.py — Historisation de la télémétrie et export CSV
# =============================================================================
# REQ-FONC-004 : « Télémétrie temps réel : courants ia/ib, Id/Iq estimés,
# theta, vitesse, tensions appliquées, état machine, compteurs d'erreurs —
# affichés ≥ 20 Hz, historisés par l'interface (export CSV). »
#
# Ce module conserve un historique des échantillons (horodatage + snapshot
# moteur simulateur + StatusFrame firmware) et exporte en CSV avec des
# en-têtes explicites :
#   time, ia, ib, ic, id_meas, iq_meas, omega, va, vb, vc, state,
#   fault_cause, iq_ref_eff
#
# Le module ne dépend NI de Qt NI de numpy : réutilisable par les tests
# headless (TEST-S-122).
#
# Traçabilité : REQ-FONC-004, TEST-S-122.
# =============================================================================

import csv
import os
import sys
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "shared"))

from protocol import FaultCause, McState, StatusFrame


def _state_name(value: Any) -> str:
    """Nom explicite de l'état machine (ex. « RUNNING »)."""
    try:
        return McState(int(value)).name
    except (ValueError, TypeError):
        return str(value)


def _fault_name(value: Any) -> str:
    """Nom explicite de la cause de FAULT (ex. « OVERCURRENT »)."""
    try:
        return FaultCause(int(value)).name
    except (ValueError, TypeError):
        return str(value)


def _format_cell(value: Any) -> str:
    """Formate une valeur pour une cellule CSV ("" si absente)."""
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


class TelemetryLogger:
    """Historise la télémétrie (snapshot moteur + StatusFrame) et exporte en CSV.

    Chaque échantillon (REQ-FONC-004) contient :
      - time       : horodatage ISO 8601 de l'échantillon
      - ia/ib/ic   : courants de phase du snapshot simulateur (A)
      - id_meas/iq_meas : courants (d,q) mesurés par le firmware (A)
      - omega      : vitesse mécanique mesurée par le firmware (rad/s)
                     (repli sur le snapshot simulateur si pas de StatusFrame)
      - va/vb/vc   : tensions triphasées appliquées par le firmware (V)
      - state      : état de la machine à états (nom McState)
      - fault_cause: cause du dernier FAULT (nom FaultCause)
      - iq_ref_eff : consigne Iq effective après clamp/rampe (A)

    Example:
        >>> logger = TelemetryLogger()
        >>> logger.record(snapshot=snapshot, status=status_frame)
        >>> n = logger.export_csv("telemetry_log.csv")
    """

    CSV_HEADERS = ["time", "ia", "ib", "ic", "id_meas", "iq_meas", "omega",
                   "va", "vb", "vc", "state", "fault_cause", "iq_ref_eff"]

    def __init__(self, max_samples: int = 200000):
        """Initialise l'historique.

        Args:
            max_samples: Taille maximale de l'historique conservé en mémoire
                         (les échantillons les plus anciens sont supprimés
                         au-delà — l'export CSV ne couvre que la fenêtre
                         conservée).
        """
        self.max_samples = max_samples
        self._samples: List[Dict[str, Any]] = []
        self._lock = threading.Lock()

    # -------------------------------------------------------------------------
    # Historisation
    # -------------------------------------------------------------------------

    def record(self, snapshot: Optional[Any] = None,
               status: Optional[StatusFrame] = None) -> None:
        """Ajoute un échantillon à l'historique (thread-safe).

        Args:
            snapshot: MotorSnapshot du simulateur (ia/ib/ic, omega_m de repli)
            status: StatusFrame firmware (id_meas, iq_meas, omega_meas,
                    tensions, état, fault_cause, iq_ref_eff)
        """
        sample: Dict[str, Any] = {
            "time": datetime.now().isoformat(timespec="milliseconds"),
            "ia": getattr(snapshot, "ia", None),
            "ib": getattr(snapshot, "ib", None),
            "ic": getattr(snapshot, "ic", None),
            "id_meas": None,
            "iq_meas": None,
            "omega": getattr(snapshot, "omega_m", None),
            "va": None,
            "vb": None,
            "vc": None,
            "state": None,
            "fault_cause": None,
            "iq_ref_eff": None,
        }
        if status is not None:
            sample.update({
                "id_meas": status.id_meas,
                "iq_meas": status.iq_meas,
                "omega": status.omega_meas,
                "va": status.va,
                "vb": status.vb,
                "vc": status.vc,
                "state": _state_name(status.state),
                "fault_cause": _fault_name(status.fault_cause),
                "iq_ref_eff": status.iq_ref_eff,
            })
        with self._lock:
            self._samples.append(sample)
            overflow = len(self._samples) - self.max_samples
            if overflow > 0:
                del self._samples[:overflow]

    def clear(self) -> None:
        """Vide l'historique conservé."""
        with self._lock:
            self._samples.clear()

    def __len__(self) -> int:
        """Nombre d'échantillons actuellement conservés."""
        with self._lock:
            return len(self._samples)

    @property
    def samples(self) -> List[Dict[str, Any]]:
        """Copie de l'historique (lecture thread-safe, pour les tests)."""
        with self._lock:
            return list(self._samples)

    # -------------------------------------------------------------------------
    # Export CSV (REQ-FONC-004 / TEST-S-122)
    # -------------------------------------------------------------------------

    def export_csv(self, path: str) -> int:
        """Exporte l'historique vers un fichier CSV à en-têtes explicites.

        Args:
            path: Chemin du fichier CSV (écrasé si existant)

        Returns:
            Nombre d'échantillons exportés
        """
        with self._lock:
            samples = list(self._samples)
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(self.CSV_HEADERS)
            for sample in samples:
                writer.writerow([_format_cell(sample.get(h))
                                 for h in self.CSV_HEADERS])
        return len(samples)
