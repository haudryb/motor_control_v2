# =============================================================================
# qemu_manager.py — Gestion du processus QEMU
# =============================================================================
# Ce module permet de lancer, surveiller et arrêter QEMU depuis Python.
#
# Le lancement délègue à tools/run_qemu.sh (qui utilise "idf.py qemu") :
# celui-ci génère l'image flash fusionnée (bootloader + partitions + app),
# l'image eFuse et configure le réseau OpenEth avec la redirection UDP
# nécessaire au simulateur.
#
# Si QEMU est déjà en cours d'exécution (par exemple lancé par ./start.sh),
# le gestionnaire l'ADOPTE : il suit le journal qemu.log pour alimenter
# la console de l'interface et peut l'arrêter.
#
# Example:
#   >>> manager = QemuManager(
#   ...     executable="qemu-system-xtensa",
#   ...     firmware_path="firmware/build/esp32-pmsm-foc.bin",
#   ... )
#   >>> manager.start()
#   >>> print(manager.is_running)  # True
#   >>> manager.stop()
# =============================================================================

import os
import subprocess
import threading
import time
from typing import Optional, Callable, List


# Motif identifiant le processus QEMU de CE projet (image flash dédiée).
# Sert à détecter / adopter / arrêter une instance lancée hors de ce
# gestionnaire (par ./start.sh par exemple).
QEMU_PROCESS_PATTERN = r"qemu-system-xtensa.*qemu_flash\.bin"


class QemuManager:
    """Gère le cycle de vie de QEMU (lancement, adoption, arrêt).

    Attributes:
        on_output: Callback appelé pour chaque ligne de sortie QEMU
        on_state_changed: Callback appelé quand l'état change (démarré/arrêté)
    """

    def __init__(self, executable: str, firmware_path: str,
                 machine: str = "esp32",
                 extra_args: Optional[List[str]] = None):
        """Initialise le gestionnaire QEMU.

        Args:
            executable: Nom de l'exécutable QEMU (informatif, le lancement
                        réel délègue à tools/run_qemu.sh)
            firmware_path: Chemin vers le binaire applicatif du firmware
                           (utilisé pour vérifier que le build existe)
            machine: Type de machine QEMU (informatif)
            extra_args: Arguments supplémentaires (informatif)
        """
        self.executable = executable
        self.firmware_path = firmware_path
        self.machine = machine
        self.extra_args = extra_args or []

        self._process: Optional[subprocess.Popen] = None
        self._output_thread: Optional[threading.Thread] = None
        self._running = False
        self._adopted = False  # True si QEMU tourne hors de ce gestionnaire

        # Callbacks (callables Python simples, affectés par l'interface)
        self.on_output: Optional[Callable[[str], None]] = None
        self.on_state_changed: Optional[Callable[[bool], None]] = None

        # Chemins du projet (ce fichier se trouve dans simulator/core/)
        self._project_root = os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))))
        self._run_script = os.path.join(self._project_root, "tools", "run_qemu.sh")
        self._log_file = os.path.join(self._project_root, "qemu.log")

    # -------------------------------------------------------------------------
    # Propriétés
    # -------------------------------------------------------------------------

    @property
    def is_running(self) -> bool:
        """True si QEMU tourne (lancé ici ou adopté)."""
        if self._process is not None and self._process.poll() is None:
            return True
        if self._adopted:
            return len(self._find_qemu_pids()) > 0
        return False

    @property
    def pid(self) -> Optional[int]:
        """PID du processus lancer par ce gestionnaire, ou None."""
        if self._process is not None:
            return self._process.pid
        return None

    # -------------------------------------------------------------------------
    # Cycle de vie
    # -------------------------------------------------------------------------

    def start(self) -> bool:
        """Démarre QEMU avec le firmware.

        Si une instance tourne déjà (lancée par ./start.sh), elle est adoptée.
        Sinon, le lancement délègue à tools/run_qemu.sh.

        Returns:
            bool: True si QEMU est en cours d'exécution, False sinon
        """
        if self.is_running:
            return True

        # 1) Adopter une instance existante le cas échéant
        if self.adopt_existing():
            return True

        # 2) Lancer via tools/run_qemu.sh (idf.py qemu)
        if not os.path.isfile(self.firmware_path):
            if self.on_output:
                self.on_output(f"[QEMU] ERREUR: Firmware introuvable: {self.firmware_path}")
                self.on_output("[QEMU] Compilez d'abord avec: make build")
            return False

        if not os.path.isfile(self._run_script):
            if self.on_output:
                self.on_output(f"[QEMU] ERREUR: Script introuvable: {self._run_script}")
            return False

        try:
            self._process = subprocess.Popen(
                ["bash", self._run_script],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                bufsize=1,  # Line buffered
                universal_newlines=True,
                cwd=self._project_root,
            )
        except Exception as e:
            if self.on_output:
                self.on_output(f"[QEMU] ERREUR: Échec du lancement: {e}")
            return False

        self._running = True

        # Thread de lecture des sorties
        self._output_thread = threading.Thread(target=self._read_output, daemon=True)
        self._output_thread.start()

        if self.on_state_changed:
            self.on_state_changed(True)
        if self.on_output:
            self.on_output(f"[QEMU] Démarré (PID: {self.pid})")

        return True

    def adopt_existing(self) -> bool:
        """Adopte un QEMU déjà en cours d'exécution (lancé par ./start.sh).

        Le journal qemu.log est suivi pour alimenter la console de
        l'interface, et stop() pourra arrêter l'instance adoptée.

        Returns:
            bool: True si une instance existante a été adoptée
        """
        if self.is_running:
            return True

        pids = self._find_qemu_pids()
        if not pids:
            return False

        self._adopted = True
        self._running = True

        # Suivre le journal qemu.log (rejoué depuis le début pour retrouver
        # les logs de boot : IP obtenue, HAL initialisé, etc.)
        self._output_thread = threading.Thread(target=self._tail_log, daemon=True)
        self._output_thread.start()

        if self.on_state_changed:
            self.on_state_changed(True)
        if self.on_output:
            self.on_output(
                f"[QEMU] Instance existante adoptée (PID {pids[0]}) — journal: qemu.log")

        return True

    def stop(self) -> None:
        """Arrête QEMU (instance lancée ici ou adoptée)."""
        if not self.is_running:
            return

        self._running = False

        # Tuer le processus QEMU via son motif (couvre les deux cas :
        # instance lancée par ce gestionnaire ou adoptée). Le parent
        # (idf.py / run_qemu.sh) se termine de lui-même ensuite.
        try:
            subprocess.run(["pkill", "-TERM", "-f", QEMU_PROCESS_PATTERN],
                           capture_output=True, timeout=5)
        except Exception:
            pass

        if self._process is not None:
            try:
                self._process.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait()
            self._process = None

        self._adopted = False

        if self.on_state_changed:
            self.on_state_changed(False)
        if self.on_output:
            self.on_output("[QEMU] Arrêté")

    # -------------------------------------------------------------------------
    # Threads de lecture
    # -------------------------------------------------------------------------

    def _read_output(self) -> None:
        """Thread de lecture des sorties du processus lancé par ce gestionnaire."""
        if self._process is None or self._process.stdout is None:
            return

        for line in self._process.stdout:
            if not self._running:
                break
            if self.on_output:
                self.on_output(line.rstrip())

        # Le processus s'est terminé
        self._running = False
        if self.on_state_changed:
            self.on_state_changed(False)

    def _tail_log(self) -> None:
        """Thread de suivi du journal qemu.log (instance adoptée)."""
        try:
            with open(self._log_file, "r", errors="replace") as f:
                while self._running:
                    line = f.readline()
                    if not line:
                        # Fin de fichier : vérifier si QEMU tourne encore
                        if not self._find_qemu_pids():
                            break
                        time.sleep(0.2)
                        continue
                    if self.on_output:
                        self.on_output(line.rstrip())
        except FileNotFoundError:
            if self.on_output:
                self.on_output(f"[QEMU] Journal introuvable: {self._log_file}")

        self._running = False
        if self.on_state_changed:
            self.on_state_changed(False)

    # -------------------------------------------------------------------------
    # Utilitaires
    # -------------------------------------------------------------------------

    def _find_qemu_pids(self) -> List[int]:
        """Retourne les PID des processus QEMU de ce projet en cours."""
        try:
            result = subprocess.run(
                ["pgrep", "-f", QEMU_PROCESS_PATTERN],
                capture_output=True, text=True, timeout=5,
            )
            return [int(p) for p in result.stdout.split() if p.isdigit()]
        except Exception:
            return []
