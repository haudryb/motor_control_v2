# =============================================================================
# physics_engine.py — Moteur physique découplé de l'affichage
# =============================================================================
# Ce module exécute la simulation physique du moteur à haute fréquence,
# indépendamment du taux de rafraîchissement de l'interface graphique.
#
# Problème résolu :
#   Dans la version originale, la physique et l'affichage étaient dans la
#   même boucle (QTimer à 60 FPS). Cela causait :
#     - Un gaspillage CPU (60 FPS inutiles pour l'œil humain)
#     - Un couplage fort entre physique et UI
#     - Des difficultés à faire varier le pas de temps physique
#
# Solution :
#   - La physique tourne dans un thread dédié à fréquence fixe (ex: 10 kHz)
#   - L'affichage lit l'état courant à sa propre fréquence (ex: 24 FPS)
#   - Les deux sont découplés par un buffer thread-safe
#
# Architecture :
#   ┌─────────────────┐     ┌──────────────────┐     ┌─────────────┐
#   │  Physics Thread │────▶│  Motor Model     │────▶│  UDP Link   │
#   │  (10 kHz)       │     │  (C library)     │     │  (send)     │
#   └─────────────────┘     └──────────────────┘     └─────────────┘
#            │                       │
#            │                       │
#            ▼                       ▼
#   ┌─────────────────┐     ┌──────────────────┐
#   │  State Buffer   │◄────│  UDP Link        │
#   │  (thread-safe)  │     │  (receive)       │
#   └─────────────────┘     └──────────────────┘
#            │
#            ▼
#   ┌─────────────────┐
#   │  UI Thread      │
#   │  (24 FPS)       │
#   └─────────────────┘
# =============================================================================

import threading
import time
from typing import Optional, Callable

from motor_model import MotorModel, MotorSnapshot
from udp_link import UdpLink, VoltageFrame
from protocol import SensorFrame


class PhysicsEngine:
    """Moteur de simulation physique temps réel pour le moteur PMSM.

    Ce moteur exécute la boucle de simulation dans un thread dédié à une
    fréquence fixe (déterminée par physics_dt). Il :
      1. Lit les dernières tensions reçues de l'ESP32 (via UdpLink)
      2. Fait évoluer le modèle moteur d'un pas de temps dt
      3. Envoie les nouveaux sensors à l'ESP32 (via UdpLink)
      4. Publie l'état courant dans un buffer thread-safe pour l'UI

    La séparation physique/affichage permet :
      - Une physique précise à haute fréquence (ex: 10 kHz)
      - Un affichage fluide mais économe (ex: 24 FPS)
      - Aucun impact de l'affichage sur la précision de simulation

    Example:
        >>> model = MotorModel(R=7.0, L=0.05, Phi_m=0.15, pole_pairs=12, J=0.01, B=0.01)
        >>> link = UdpLink(local_port=5001, remote_host="127.0.0.1", remote_port=5000)
        >>>
        >>> engine = PhysicsEngine(model, link, physics_dt=0.0001)
        >>> engine.start()
        >>>
        >>> # Dans le thread UI :
        >>> snapshot = engine.get_snapshot()
        >>> print(f"Vitesse: {snapshot.omega_rpm:.1f} tr/min")
        >>>
        >>> engine.stop()
    """

    def __init__(self, model: MotorModel, link: UdpLink,
                 physics_dt: float = 0.0001,
                 substeps_per_frame: int = 160,
                 load_torque: float = 0.0):
        """Initialise le moteur physique.

        Args:
            model: Instance du modèle moteur (MotorModel)
            link: Liaison UDP vers le firmware ESP32
            physics_dt: Pas de temps d'intégration en secondes
                        (ex: 0.0001 = 100 µs = 10 kHz)
            substeps_per_frame: Nombre de sub-steps par itération de boucle
                                Permet d'ajuster le ratio physique/affichage
            load_torque: Couple de charge en N.m (0 = moteur à vide)
        """
        self.model = model
        self.link = link
        self.physics_dt = physics_dt
        self.substeps_per_frame = substeps_per_frame
        self.load_torque = load_torque

        # Thread de simulation
        self._thread: Optional[threading.Thread] = None
        self._running = False

        # Buffer thread-safe pour l'état courant
        self._lock = threading.Lock()
        self._current_snapshot: MotorSnapshot = model.get_snapshot()

        # Dernières tensions reçues de l'ESP32
        self._voltage_lock = threading.Lock()
        self._current_voltage = VoltageFrame(0.0, 0.0, 0.0)

        # Statistiques
        self._step_count = 0
        self._start_time = 0.0

        # Callback pour notifier chaque frame physique (optionnel)
        self.on_physics_step: Optional[Callable[[MotorSnapshot], None]] = None

        # Connecter la réception UDP aux tensions courantes
        self.link.on_voltage_received = self._on_voltage_received

    # -------------------------------------------------------------------------
    # Propriétés
    # -------------------------------------------------------------------------

    @property
    def is_running(self) -> bool:
        """True si le moteur physique est en cours d'exécution."""
        return self._running

    @property
    def step_count(self) -> int:
        """Nombre total de pas de simulation exécutés."""
        return self._step_count

    @property
    def elapsed_time(self) -> float:
        """Temps écoulé depuis le démarrage en secondes."""
        if self._start_time == 0.0:
            return 0.0
        return time.time() - self._start_time

    @property
    def simulated_time(self) -> float:
        """Temps simulé écoulé en secondes (step_count * physics_dt)."""
        return self._step_count * self.physics_dt

    # -------------------------------------------------------------------------
    # Cycle de vie
    # -------------------------------------------------------------------------

    def start(self) -> None:
        """Démarre le thread de simulation physique."""
        if self._running:
            return

        self._running = True
        self._start_time = time.time()
        self._step_count = 0

        self._thread = threading.Thread(target=self._physics_loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Arrête le thread de simulation physique."""
        self._running = False

        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def reset(self) -> None:
        """Réinitialise le moteur (arrêt + remise à zéro de l'état)."""
        was_running = self._running
        if was_running:
            self.stop()

        self.model.reset()
        self._step_count = 0

        with self._lock:
            self._current_snapshot = self.model.get_snapshot()

        if was_running:
            self.start()

    # -------------------------------------------------------------------------
    # Accès thread-safe à l'état
    # -------------------------------------------------------------------------

    def get_snapshot(self) -> MotorSnapshot:
        """Retourne un instantané thread-safe de l'état courant du moteur.

        Cette méthode est prévue pour être appelée depuis le thread UI
        à la fréquence d'affichage (ex: 24 FPS).

        Returns:
            MotorSnapshot: Copie de l'état actuel
        """
        with self._lock:
            return self._current_snapshot

    def get_theta_m_display(self) -> float:
        """Retourne l'angle mécanique pour l'affichage (thread-safe).

        Returns:
            float: Angle en radians dans [0, 2π]
        """
        return self.model.theta_m_display

    # -------------------------------------------------------------------------
    # Boucle physique (thread dédié)
    # -------------------------------------------------------------------------

    def _physics_loop(self) -> None:
        """Boucle principale du thread physique.

        Cette boucle s'exécute à une fréquence aussi rapide que possible,
        en respectant le pas de temps physique. À chaque itération :
          1. Lit les dernières tensions de l'ESP32
          2. Exécute substeps_per_frame pas d'intégration
          3. Envoie les sensors à l'ESP32
          4. Met à jour le buffer d'état pour l'UI
          5. Dort le temps restant pour respecter le timing

        Le sommeil est calculé dynamiquement pour compenser le temps de
        calcul et maintenir une fréquence moyenne stable.
        """
        # Calculer la période cible d'une itération complète
        iteration_period = self.physics_dt * self.substeps_per_frame

        while self._running:
            iteration_start = time.perf_counter()

            # 1. Lire les dernières tensions reçues de l'ESP32
            with self._voltage_lock:
                va = self._current_voltage.va
                vb = self._current_voltage.vb
                vc = self._current_voltage.vc

            # 2. Exécuter les sub-steps physiques
            for _ in range(self.substeps_per_frame):
                self.model.step(va, vb, vc, self.load_torque, self.physics_dt)
                self._step_count += 1

            # 3. Construire et envoyer la trame sensors à l'ESP32
            snapshot = self.model.get_snapshot()
            theta_m = self.model.theta_m_display

            sensor_frame = SensorFrame(
                ia=snapshot.ia,
                ib=snapshot.ib,
                ic=snapshot.ic,
                theta_m=theta_m,
            )
            self.link.send_sensors(sensor_frame)

            # 4. Mettre à jour le buffer d'état pour l'UI
            with self._lock:
                self._current_snapshot = snapshot

            # 5. Notifier le callback (si défini)
            if self.on_physics_step is not None:
                self.on_physics_step(snapshot)

            # 6. Dormir le temps restant pour respecter la période cible
            elapsed = time.perf_counter() - iteration_start
            sleep_time = iteration_period - elapsed
            if sleep_time > 0:
                time.sleep(sleep_time)

    # -------------------------------------------------------------------------
    # Callbacks
    # -------------------------------------------------------------------------

    def _on_voltage_received(self, frame: VoltageFrame) -> None:
        """Callback appelé par UdpLink à chaque réception de tensions.

        Met à jour les tensions courantes utilisées par la boucle physique.

        Args:
            frame: Trame de tensions reçue de l'ESP32
        """
        with self._voltage_lock:
            self._current_voltage = frame
