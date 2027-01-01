# =============================================================================
# harness.py — Harnais de scénarios simulation (TEST-S-xxx, spec §4.2)
# =============================================================================
# Pilote le FIRMWARE RÉEL sous QEMU en UDP (environnement SIM de la spec §4.0) :
#   - lancement/arrêt de QEMU (tools/run_qemu_test.sh), attente du boot ;
#   - émission des trames capteurs à 2 ms (thread dédié — bien en dessous du
#     timeout firmware recv_timeout_ms=8 ms ; la gigue Python à 5 ms peut
#     faire échouer des itérations consécutives et déclencher REQ-SAFE-002) ;
#   - émission des commandes interface (CommandFrame + CRC) sur esp_cmd_port ;
#   - heartbeats périodiques (deadman REQ-SAFE-004) ;
#   - réception démultiplexée par taille : VoltageFrame (12 o), StatusFrame
#     (48 o), ConfigApplyResult (24 o) ;
#   - physique moteur headless optionnelle (MotorModel ctypes, pas de Qt) pour
#     les scénarios en boucle fermée (stabilité TEST-S-129, pré-entraînement
#     TEST-S-108, dérive d'angle TEST-S-109).
#
# Les délais sont vérifiés en ITERATIONS FOC (compteur foc_iterations des
# StatusFrame = horloge virtuelle exacte sous QEMU, « règle des deadlines »
# spec §4.0), jamais en ms mesurés au mur.
# =============================================================================

import os
import socket
import subprocess
import sys
import threading
import time

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "shared"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "simulator", "core"))

from protocol import (SensorFrame, VoltageFrame, StatusFrame, ConfigApplyResult,
                      CommandFrame, CommandId, McState, FaultCause, CmdResult,
                      StatusFlags)

SIM_PORT = 5001
ESP_PORT = 5000
ESP_CMD_PORT = 5002

SENSOR_PERIOD_S = 0.002      # 2 ms < recv_timeout_ms (8) < foc_period_ms (10)
HEARTBEAT_PERIOD_S = 0.1     # 100 ms << deadman_timeout_ms (500)


# -----------------------------------------------------------------------------
# Session QEMU
# -----------------------------------------------------------------------------

class QemuSession:
    """Lance et arrête QEMU avec le firmware, attend le boot."""

    def __init__(self, project_root=PROJECT_ROOT):
        self.root = project_root
        self.log_path = os.path.join(project_root, "qemu.log")
        self.proc = None
        self._log_file = None

    def launch(self, timeout_s=180.0):
        env = dict(os.environ)
        env.pop("LD_LIBRARY_PATH", None)  # environnement de l'agent pollué
        self._log_file = open(self.log_path, "w")
        self.proc = subprocess.Popen(
            ["bash", os.path.join(self.root, "tools", "run_qemu_test.sh")],
            cwd=self.root, stdout=self._log_file, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, start_new_session=True, env=env)
        return self.wait_ready(timeout_s)

    def wait_ready(self, timeout_s=180.0):
        """Attend la ligne « Système démarré » dans qemu.log."""
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            if self.proc is not None and self.proc.poll() is not None:
                raise RuntimeError("QEMU s'est terminé prématurément — voir qemu.log")
            try:
                with open(self.log_path, "r", errors="replace") as f:
                    content = f.read()
                if "Système démarré" in content:
                    return True
            except FileNotFoundError:
                pass
            time.sleep(0.5)
        raise TimeoutError("Boot QEMU trop long — voir qemu.log")

    def log_contains(self, needle):
        try:
            with open(self.log_path, "r", errors="replace") as f:
                return needle in f.read()
        except FileNotFoundError:
            return False

    def stop(self):
        subprocess.run(["bash", os.path.join(self.root, "tools", "stop_qemu.sh")],
                       capture_output=True, timeout=15)
        if self.proc is not None:
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        if self._log_file is not None:
            self._log_file.close()
            self._log_file = None


# -----------------------------------------------------------------------------
# Rig de test : liaison UDP + capteurs + commandes + capture
# -----------------------------------------------------------------------------

class Rig:
    """Banc de test UDP face au firmware sous QEMU."""

    def __init__(self):
        self.rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.rx.bind(("0.0.0.0", SIM_PORT))
        self.rx.settimeout(0.1)
        self.tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        self.latest_status = None
        self.status_log = []        # (t_mono, StatusFrame)
        self.voltage_log = []       # (t_mono, VoltageFrame)
        self.config_results = []    # (t_mono, ConfigApplyResult)
        self.latest_voltage = VoltageFrame(0.0, 0.0, 0.0)

        self.sensors_enabled = True
        self.sensor_fn = self._default_sensor_fn
        self._theta = 0.0
        self._last_theta_sent = 0.0

        self.heartbeat_enabled = True

        self._cmd_seq = 0
        self._cmd_lock = threading.Lock()

        self._stop = False
        self._rx_thread = None
        self._sensor_thread = None
        self._hb_thread = None

        # Physique headless optionnelle
        self.model = None
        self.external_drive = None   # (va, vb, vc) remplacant les tensions firmware
        self.load_torque = 0.0       # couple de charge (config simulation.load_torque)

    # -- cycle de vie ------------------------------------------------------

    def start(self):
        self._stop = False
        self._rx_thread = threading.Thread(target=self._rx_loop, daemon=True)
        self._rx_thread.start()
        self._sensor_thread = threading.Thread(target=self._sensor_loop, daemon=True)
        self._sensor_thread.start()
        self._hb_thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
        self._hb_thread.start()

    def stop(self):
        self._stop = True
        for t in (self._rx_thread, self._sensor_thread, self._hb_thread):
            if t is not None:
                t.join(timeout=1.0)
        self.rx.close()
        self.tx.close()

    # -- réception ----------------------------------------------------------

    def _rx_loop(self):
        while not self._stop:
            try:
                data, _ = self.rx.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                break
            now = time.monotonic()
            if len(data) == StatusFrame.SIZE:
                st = StatusFrame.unpack(data)
                self.latest_status = st
                self.status_log.append((now, st))
            elif len(data) == VoltageFrame.SIZE:
                v = VoltageFrame.unpack(data)
                self.latest_voltage = v
                self.voltage_log.append((now, v))
            elif len(data) == ConfigApplyResult.SIZE:
                self.config_results.append((now, ConfigApplyResult.unpack(data)))

    # -- capteurs -----------------------------------------------------------

    def _default_sensor_fn(self):
        self._theta = (self._theta + 0.004) % (2.0 * 3.14159265358979)
        return 0.0, 0.0, 0.0, self._theta

    def _sensor_loop(self):
        while not self._stop:
            t0 = time.monotonic()
            if self.sensors_enabled:
                try:
                    ia, ib, ic, theta = self.sensor_fn()
                    self._last_theta_sent = theta
                    self.tx.sendto(SensorFrame(ia, ib, ic, theta).pack(),
                                   ("127.0.0.1", ESP_PORT))
                except Exception:
                    pass
            elapsed = time.monotonic() - t0
            remaining = SENSOR_PERIOD_S - elapsed
            if remaining > 0:
                time.sleep(remaining)

    # -- heartbeats ---------------------------------------------------------

    def _heartbeat_loop(self):
        while not self._stop:
            if self.heartbeat_enabled:
                self.send_cmd(CommandId.HEARTBEAT)
            time.sleep(HEARTBEAT_PERIOD_S)

    # -- commandes ----------------------------------------------------------

    def send_cmd(self, cmd, value=0.0, param_id=0):
        with self._cmd_lock:
            self._cmd_seq += 1
            seq = self._cmd_seq
        frame = CommandFrame.build(cmd, value=value, param_id=param_id, seq=seq)
        self.tx.sendto(frame.pack(), ("127.0.0.1", ESP_CMD_PORT))

    def send_config_batch(self, changes):
        """Envoie un batch SET_CONFIG puis CONFIG_COMMIT (REQ-SAFE-005)."""
        for param_id, value in changes:
            self.send_cmd(CommandId.SET_CONFIG, value=value, param_id=param_id)
        self.send_cmd(CommandId.CONFIG_COMMIT)

    # -- attendues ----------------------------------------------------------

    def wait_status(self, predicate, timeout_s=5.0, desc=""):
        """Attend une StatusFrame satisfaisant predicate(st)."""
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout_s:
            st = self.latest_status
            if st is not None and predicate(st):
                return st
            time.sleep(0.01)
        st = self.latest_status
        raise AssertionError(
            f"timeout en attendant {desc or 'condition'} — dernier état: "
            f"{McState(st.state).name if st else None} "
            f"(fault={st.fault_cause if st else None}, "
            f"cmd_result={st.last_cmd_result if st else None})")

    def wait_state(self, state, timeout_s=5.0):
        return self.wait_status(lambda st: st.state == state, timeout_s,
                                f"état {McState(state).name}")

    def wait_config_result(self, timeout_s=3.0, count=1):
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout_s:
            if len(self.config_results) >= count:
                return self.config_results[-1][1]
            time.sleep(0.01)
        raise AssertionError("pas de ConfigApplyResult reçue")

    # -- utilitaires de scénario --------------------------------------------

    def reset_to_idle(self, timeout_s=5.0):
        """Ramène le firmware en IDLE : STOP, DISARM, ACK, consigne Iq à 0.
        Préserve la source de capteurs active (physique si un modèle est
        chargé, synthétique sinon)."""
        self.sensors_enabled = True
        self.heartbeat_enabled = True
        self.external_drive = None
        if self.model is not None:
            self.sensor_fn = self._physics_sensor_fn
        else:
            self.sensor_fn = self._default_sensor_fn
        self.send_cmd(CommandId.STOP)
        time.sleep(0.15)
        self.send_cmd(CommandId.DISARM)
        self.send_cmd(CommandId.SET_IQ, value=0.0)
        time.sleep(0.15)
        # ACK tant que FAULT (la cause doit avoir disparu : capteurs rétablis)
        for _ in range(10):
            st = self.latest_status
            if st is not None and st.state == McState.IDLE:
                return st
            self.send_cmd(CommandId.ACK)
            time.sleep(0.2)
        return self.wait_state(McState.IDLE, timeout_s)

    def arm_and_run(self, iq=1.0, timeout_s=5.0):
        """ARM puis SET_IQ — attend RUNNING."""
        self.wait_state(McState.IDLE, timeout_s)
        self.send_cmd(CommandId.ARM)
        self.wait_state(McState.ARMED, timeout_s)
        self.send_cmd(CommandId.SET_IQ, value=iq)
        return self.wait_state(McState.RUNNING, timeout_s)

    # -- physique headless ---------------------------------------------------

    def enable_physics(self, config):
        """Active le modèle moteur headless dans la boucle capteurs.

        Le modèle est intégré à 100 µs (20 substeps par tick de 2 ms) avec les
        dernières tensions reçues du firmware (ou external_drive si défini).

        Continuité d'angle : le nouveau modèle démarre à l'angle mécanique de
        la DERNIÈRE trame envoyée (pas à 0). Sans cela, le saut d'angle à la
        permutation fait croire au firmware à une vitesse instantanée
        gigantesque (delta déplié à ±π / 10 ms) : son estimateur de vitesse
        saturerait et refuserait le ARM suivant (REQ-SAFE-006) — faux positif
        de scénario, pas un défaut firmware.
        """
        from motor_model import MotorModel
        self.model = MotorModel(
            R=config.motor.R, L=config.motor.L, Phi_m=config.motor.Phi_m,
            pole_pairs=config.motor.pole_pairs, J=config.motor.J, B=config.motor.B)
        self.model.set_mechanical_angle(self._last_theta_sent)
        self.load_torque = config.simulation.load_torque
        self.sensor_fn = self._physics_sensor_fn

    def _physics_sensor_fn(self):
        m = self.model
        if m is None:
            return self._default_sensor_fn()
        v = self.external_drive or self.latest_voltage
        # 20 substeps de 100 µs par tick de 2 ms
        for _ in range(20):
            m.step(v.va, v.vb, v.vc, self.load_torque, 0.0001)
        snap = m.get_snapshot()
        return snap.ia, snap.ib, snap.ic, m.theta_m_display

    def drive_model_external(self, vq, duration_s):
        """Applique une tension Vq externe au modèle (repère dq du modèle)
        pendant duration_s — used pour pré-entraîner le moteur (TEST-S-108)."""
        import math
        m = self.model
        assert m is not None, "enable_physics d'abord"
        t0 = time.monotonic()
        while time.monotonic() - t0 < duration_s:
            snap = m.get_snapshot()
            theta_e = snap.theta_e
            c, s = math.cos(theta_e), math.sin(theta_e)
            # Park inverse (d=0, q=vq) puis Clarke inverse
            valpha = -s * vq
            vbeta = c * vq
            va = valpha
            vb = 0.86602540378 * vbeta - 0.5 * valpha
            vc = -(0.5 * valpha + 0.86602540378 * vbeta)
            self.external_drive = VoltageFrame(va, vb, vc)
            time.sleep(0.002)
        self.external_drive = None

    def model_omega(self):
        return self.model.get_snapshot().omega_m if self.model else 0.0
