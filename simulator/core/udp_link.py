# =============================================================================
# udp_link.py — Communication UDP encapsulée avec le firmware ESP32
# =============================================================================
# Ce module gère toute la communication réseau entre le simulateur Python
# et le firmware ESP32 (tournant sous QEMU ou sur hardware réel).
#
# Rôle du simulateur :
#   - ÉCOUTE sur le port sim_port (5001) les consignes de tension venant de l'ESP32
#   - ENVOIE sur le port esp_port (5000) les données capteurs vers l'ESP32
#
# Le module utilise des threads pour ne pas bloquer la boucle principale :
#   - Un thread de réception (écoute les tensions de l'ESP32)
#   - La méthode send_sensors() est appelée depuis le thread principal
#
# Le protocole des trames est défini dans shared/protocol.py (source unique).
# =============================================================================

import socket
import threading
import time
from typing import Optional, Callable

from protocol import SensorFrame, VoltageFrame


# -----------------------------------------------------------------------------
# Codes d'état de la liaison
# -----------------------------------------------------------------------------

class LinkState:
    """États possibles de la liaison UDP."""
    DISCONNECTED = "disconnected"  # Jamais connecté ou erreur fatale
    LISTENING = "listening"        # En écoute, en attente de paquets
    CONNECTED = "connected"        # Réception de paquets régulière
    TIMEOUT = "timeout"            # Plus de paquets depuis un moment


class UdpLink:
    """Gère la liaison UDP bidirectionnelle avec le firmware ESP32.

    Cette classe encapsule un socket UDP et fournit :
      - Un thread de réception pour les tensions (ESP32 → simulateur)
    - Une méthode d'envoi pour les sensors (simulateur → ESP32)
    - Un mécanisme de callback pour notifier l'arrivée de nouvelles tensions
    - Un suivi de l'état de la connexion (connecté, timeout, déconnecté)

    Example:
        >>> def on_voltage(v: VoltageFrame):
        ...     print(f"Tensions reçues: {v.va:.1f}, {v.vb:.1f}, {v.vc:.1f}")
        >>>
        >>> link = UdpLink(local_port=5001, remote_host="127.0.0.1", remote_port=5000)
        >>> link.on_voltage_received = on_voltage
        >>> link.start()
        >>>
        >>> # Dans la boucle principale :
        >>> sensors = SensorFrame(ia=1.0, ib=-0.5, ic=-0.5, theta_m=1.23)
        >>> link.send_sensors(sensors)
        >>>
        >>> link.stop()
    """

    def __init__(self, local_port: int, remote_host: str, remote_port: int,
                 timeout_seconds: float = 2.0):
        """Initialise la liaison UDP.

        Args:
            local_port: Port local d'écoute (réception des tensions ESP32)
            remote_host: Adresse IP du firmware ESP32
                         - "127.0.0.1" si QEMU est sur la même machine
                         - "10.0.2.15" si le firmware est sous QEMU (IP invité)
            remote_port: Port distant d'envoi (écoute du firmware ESP32)
            timeout_seconds: Délai sans réception avant de passer en état TIMEOUT
        """
        self.local_port = local_port
        self.remote_host = remote_host
        self.remote_port = remote_port
        self.timeout_seconds = timeout_seconds

        # Socket UDP
        self._socket: Optional[socket.socket] = None

        # Thread de réception
        self._rx_thread: Optional[threading.Thread] = None
        self._running = False

        # Dernières tensions reçues (protégé par lock)
        self._lock = threading.Lock()
        self._last_voltage: VoltageFrame = VoltageFrame(0.0, 0.0, 0.0)
        self._last_rx_time: float = 0.0

        # Callbacks
        self.on_voltage_received: Optional[Callable[[VoltageFrame], None]] = None
        self.on_state_changed: Optional[Callable[[str], None]] = None

        # État de la liaison
        self._state = LinkState.DISCONNECTED

    # -------------------------------------------------------------------------
    # Propriétés
    # -------------------------------------------------------------------------

    @property
    def state(self) -> str:
        """État actuel de la liaison (LinkState.*)."""
        return self._state

    @property
    def last_voltage(self) -> VoltageFrame:
        """Dernières tensions reçues de l'ESP32 (thread-safe)."""
        with self._lock:
            return self._last_voltage

    @property
    def is_connected(self) -> bool:
        """True si des paquets ont été reçus récemment."""
        if self._last_rx_time == 0.0:
            return False
        return (time.time() - self._last_rx_time) < self.timeout_seconds

    # -------------------------------------------------------------------------
    # Cycle de vie
    # -------------------------------------------------------------------------

    def start(self) -> None:
        """Démarre la liaison UDP (création socket + thread de réception).

        Raises:
            OSError: si le port est déjà utilisé ou si la création du socket échoue
        """
        if self._running:
            return

        # Créer le socket UDP
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

        # Bind sur le port local (toutes interfaces)
        self._socket.bind(("0.0.0.0", self.local_port))

        # Timeout sur les opérations de réception pour pouvoir vérifier
        # périodiquement si le thread doit s'arrêter
        self._socket.settimeout(0.5)

        self._running = True
        self._set_state(LinkState.LISTENING)

        # Démarrer le thread de réception
        self._rx_thread = threading.Thread(target=self._rx_loop, daemon=True)
        self._rx_thread.start()

    def stop(self) -> None:
        """Arrête la liaison UDP (thread + socket)."""
        self._running = False

        if self._rx_thread is not None:
            self._rx_thread.join(timeout=1.0)
            self._rx_thread = None

        if self._socket is not None:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None

        self._set_state(LinkState.DISCONNECTED)

    # -------------------------------------------------------------------------
    # Envoi (simulateur → ESP32)
    # -------------------------------------------------------------------------

    def send_sensors(self, frame: SensorFrame) -> bool:
        """Envoie une trame de données capteurs vers le firmware ESP32.

        Args:
            frame: Trame contenant ia, ib, ic, theta_m

        Returns:
            bool: True si l'envoi a réussi, False sinon
        """
        if self._socket is None:
            return False

        try:
            data = frame.pack()
            self._socket.sendto(data, (self.remote_host, self.remote_port))
            return True
        except OSError:
            return False

    # -------------------------------------------------------------------------
    # Réception (ESP32 → simulateur) — thread dédié
    # -------------------------------------------------------------------------

    def _rx_loop(self) -> None:
        """Boucle du thread de réception.

        Écoute en permanence les paquets UDP entrants, les désérialise
        en VoltageFrame, et notifie via le callback on_voltage_received.

        Met également à jour l'état de la liaison (CONNECTED/TIMEOUT).
        """
        while self._running:
            try:
                data, addr = self._socket.recvfrom(1024)

                # Désérialiser la trame
                try:
                    frame = VoltageFrame.unpack(data)
                except ValueError:
                    # Trame de taille incorrecte — ignorer silencieusement
                    continue

                # Mettre à jour l'état partagé
                with self._lock:
                    self._last_voltage = frame
                    self._last_rx_time = time.time()

                # Passer en état CONNECTED si ce n'était pas déjà le cas
                if self._state != LinkState.CONNECTED:
                    self._set_state(LinkState.CONNECTED)

                # Notifier le callback
                if self.on_voltage_received is not None:
                    self.on_voltage_received(frame)

            except socket.timeout:
                # Timeout normal : vérifier si on est toujours connecté
                if self._state == LinkState.CONNECTED and not self.is_connected:
                    self._set_state(LinkState.TIMEOUT)
                continue

            except OSError:
                # Socket fermé ou erreur réseau
                if self._running:
                    self._set_state(LinkState.DISCONNECTED)
                break

    # -------------------------------------------------------------------------
    # Utilitaires internes
    # -------------------------------------------------------------------------

    def _set_state(self, new_state: str) -> None:
        """Change l'état de la liaison et notifie via callback.

        Args:
            new_state: Nouvel état (LinkState.*)
        """
        if self._state != new_state:
            self._state = new_state
            if self.on_state_changed is not None:
                self.on_state_changed(new_state)
