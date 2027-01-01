# =============================================================================
# command_client.py — Client d'envoi des commandes vers le firmware ESP32
# =============================================================================
# Ce module encapsule un socket UDP d'ÉMISSION vers le port commandes du
# firmware (network.esp_cmd_port, 5002 par défaut — config/default.yaml).
#
# Il implémente les commandes interface → ESP32 de la spec §2.5 :
#   - ARM / DISARM / SET_IQ / STOP / ACK (REQ-FONC-006)
#   - HEARTBEAT (REQ-SAFE-004 : sans heartbeat périodique, le deadman du
#     firmware ramène le moteur en IDLE)
#   - SET_CONFIG par paramètre puis CONFIG_COMMIT (REQ-SAFE-005, REQ-FONC-005)
#
# Chaque trame CommandFrame porte un compteur de séquence interne incrémenté
# à chaque émission et un CRC16 calculé dans CommandFrame.pack()
# (shared/protocol.py, source unique).
#
# Le module ne dépend NI de Qt NI de numpy : il est réutilisable tel quel
# par les tests headless (mêmes patterns que tools/smoke_test.py).
#
# Traçabilité : REQ-FONC-005, REQ-FONC-006, REQ-SAFE-004, REQ-SAFE-005.
# =============================================================================

import os
import socket
import sys
import threading
from typing import Iterable, Optional, Tuple

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "..", "shared"))

from protocol import CommandFrame, CommandId


class CommandClient:
    """Client UDP d'envoi de commandes vers le firmware ESP32.

    Encapsule un socket UDP d'émission vers (remote_host, remote_port) —
    typiquement 127.0.0.1:5002 quand le firmware tourne sous QEMU avec
    redirection de port (voir config/default.yaml, section qemu).

    Le compteur de séquence est interne : il est incrémenté à chaque trame
    émise (spec §2.5 : « CRC ou compteur de séquence » anti-rejeu).

    Example:
        >>> client = CommandClient(remote_host="127.0.0.1", remote_port=5002)
        >>> client.arm()
        True
        >>> client.set_iq(1.0)
        True
        >>> client.set_config_batch([(4, 2.0)])  # PARAM_PI_Q_KP = 2.0
        True
        >>> client.close()
    """

    def __init__(self, remote_host: str = "127.0.0.1", remote_port: int = 5002,
                 sock: Optional[socket.socket] = None):
        """Initialise le client de commandes.

        Args:
            remote_host: Adresse IP du firmware (127.0.0.1 sous QEMU local)
            remote_port: Port UDP d'écoute commandes du firmware
                         (network.esp_cmd_port, 5002 par défaut)
            sock: Socket UDP à réutiliser (optionnel, pour les tests).
                  Si None, un nouveau socket est créé et possédé par ce client.
        """
        self.remote_host = remote_host
        self.remote_port = remote_port

        self._socket = sock if sock is not None else socket.socket(
            socket.AF_INET, socket.SOCK_DGRAM)
        self._owns_socket = sock is None

        # Compteur de séquence (protégé par lock : le heartbeat QTimer et les
        # clics boutons peuvent émettre depuis des contextes différents)
        self._lock = threading.Lock()
        self._seq = 0

    # -------------------------------------------------------------------------
    # Propriétés
    # -------------------------------------------------------------------------

    @property
    def seq(self) -> int:
        """Dernier compteur de séquence utilisé (0 si aucune trame émise)."""
        with self._lock:
            return self._seq

    # -------------------------------------------------------------------------
    # Envoi bas niveau
    # -------------------------------------------------------------------------

    def _next_seq(self) -> int:
        """Incrémente et retourne le compteur de séquence (16 bits)."""
        with self._lock:
            self._seq = (self._seq + 1) & 0xFFFF
            return self._seq

    def _send(self, cmd: CommandId, value: float = 0.0,
              param_id: int = 0) -> bool:
        """Construit et envoie une CommandFrame (CRC calculé dans pack()).

        Args:
            cmd: Identifiant de commande (CommandId)
            value: Valeur associée (consigne Iq, valeur de config...)
            param_id: Identifiant de paramètre pour SET_CONFIG (0 sinon)

        Returns:
            True si la trame a été émise, False en cas d'erreur socket
        """
        frame = CommandFrame.build(cmd, value=value, param_id=param_id,
                                   seq=self._next_seq())
        try:
            self._socket.sendto(frame.pack(), (self.remote_host, self.remote_port))
            return True
        except OSError:
            return False

    # -------------------------------------------------------------------------
    # Commandes moteur (REQ-FONC-006)
    # -------------------------------------------------------------------------

    def arm(self) -> bool:
        """Demande ARM : IDLE → ARMED (refusé si omega > arm_max_omega,
        REQ-SAFE-006)."""
        return self._send(CommandId.ARM)

    def disarm(self) -> bool:
        """Demande DISARM : ARMED/RUNNING → IDLE."""
        return self._send(CommandId.DISARM)

    def set_iq(self, value: float) -> bool:
        """Envoie une consigne de courant Iq (clampée côté firmware par
        REQ-SAFE-003). Equivaut au bouton START de l'interface."""
        return self._send(CommandId.SET_IQ, value=float(value))

    def stop(self) -> bool:
        """Demande STOP : rampe à zéro en stop_ramp_ms puis IDLE
        (REQ-SAFE-004)."""
        return self._send(CommandId.STOP)

    def ack(self) -> bool:
        """Acquitte un FAULT (manuel, REQ-SAFE-001) — refusé si la cause du
        défaut est encore présente."""
        return self._send(CommandId.ACK)

    def heartbeat(self) -> bool:
        """Envoie un heartbeat (preuve de vie de l'interface).

        REQ-SAFE-004 : sans trame de commande valide pendant
        deadman_timeout_ms, le firmware ramène le moteur en IDLE. L'interface
        doit donc émettre un heartbeat périodique (QTimer ~150 ms côté UI).
        """
        return self._send(CommandId.HEARTBEAT)

    # -------------------------------------------------------------------------
    # Configuration à chaud (REQ-FONC-005, REQ-SAFE-005)
    # -------------------------------------------------------------------------

    def set_config_batch(self, changes: Iterable[Tuple[int, float]]) -> bool:
        """Envoie un batch de configuration à chaud puis le COMMIT.

        Pour chaque (param_id, value), une trame SET_CONFIG est émise, puis
        une trame CONFIG_COMMIT déclenche la validation atomique côté
        firmware (REQ-SAFE-005) : tout est appliqué ou rien ne l'est. Le
        résultat arrive ensuite par une trame ConfigApplyResult sur le port
        sim_port (callback on_config_result de UdpLink).

        Args:
            changes: itérable de (param_id, valeur) — param_id stable de
                     shared/config_params.py (BY_ID)

        Returns:
            True si toutes les trames ont été émises, False sinon
        """
        ok = True
        for param_id, value in changes:
            if not self._send(CommandId.SET_CONFIG, value=float(value),
                              param_id=int(param_id)):
                ok = False
        if not self._send(CommandId.CONFIG_COMMIT):
            ok = False
        return ok

    # -------------------------------------------------------------------------
    # Cycle de vie
    # -------------------------------------------------------------------------

    def close(self) -> None:
        """Ferme le socket si ce client en est le propriétaire."""
        if self._owns_socket and self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None
