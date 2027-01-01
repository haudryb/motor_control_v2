#!/usr/bin/env python3
"""Smoke test rapide : pilote le firmware sous QEMU en UDP.

Envoie les capteurs depuis un thread dédié à 2 ms (bien en dessous du
timeout firmware de 8 ms — la gigue Python à 5 ms peut faire échouer des
iterations consécutives et déclencher REQ-SAFE-002).
"""
import socket, sys, time, threading
sys.path.insert(0, '/home/yanbra/workspace/motor_control_v2/shared')
from protocol import (SensorFrame, CommandFrame, CommandId, StatusFrame,
                      VoltageFrame, ConfigApplyResult, McState)

SIM_PORT, ESP_PORT, ESP_CMD_PORT = 5001, 5000, 5002

rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
rx.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
rx.bind(('0.0.0.0', SIM_PORT))
rx.settimeout(0.2)
tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

latest_status = None
voltages = []
config_results = []
stop = False

def rx_loop():
    global latest_status
    while not stop:
        try:
            data, _ = rx.recvfrom(256)
        except socket.timeout:
            continue
        if len(data) == StatusFrame.SIZE:
            latest_status = StatusFrame.unpack(data)
        elif len(data) == VoltageFrame.SIZE:
            v = VoltageFrame.unpack(data)
            voltages.append((v.va, v.vb, v.vc))
        elif len(data) == ConfigApplyResult.SIZE:
            config_results.append(ConfigApplyResult.unpack(data))

threading.Thread(target=rx_loop, daemon=True).start()

# Thread d'envoi de capteurs à 2 ms
sensor_stop = False
theta = [0.0]
def sensor_loop():
    while not sensor_stop:
        theta[0] = (theta[0] + 0.01) % 6.283185
        tx.sendto(SensorFrame(0.0, 0.0, 0.0, theta[0]).pack(), ('127.0.0.1', ESP_PORT))
        time.sleep(0.002)

threading.Thread(target=sensor_loop, daemon=True).start()

_seq = [0]
def send_cmd(cmd, value=0.0, param_id=0):
    _seq[0] += 1
    tx.sendto(CommandFrame.build(cmd, value=value, param_id=param_id, seq=_seq[0]).pack(),
              ('127.0.0.1', ESP_CMD_PORT))

def heartbeat_loop():
    while not stop:
        send_cmd(CommandId.HEARTBEAT)
        time.sleep(0.1)

threading.Thread(target=heartbeat_loop, daemon=True).start()

def wait_state(expected, timeout=3.0, label=''):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st = latest_status
        if st is not None and st.state == expected:
            print(f'  OK {label}: état {McState(st.state).name} atteint en {time.time()-t0:.2f}s')
            return st
        time.sleep(0.02)
    st = latest_status
    raise AssertionError(f'{label}: attendu {McState(expected).name}, '
                         f'reçu {McState(st.state).name if st else None} '
                         f'(fault={st.fault_cause if st else None})')

time.sleep(0.5)  # laisser les capteurs arriver

print('--- phase 0: ACK (déverrouille un éventuel FAULT résiduel) ---')
send_cmd(CommandId.ACK)
time.sleep(0.3)
st = latest_status
print('  état:', McState(st.state).name, 'fault:', st.fault_cause, 'cmd_result:', st.last_cmd_result)

print('--- phase 1: capteurs seuls (attendu IDLE) ---')
st = wait_state(McState.IDLE, label='IDLE')

print('--- phase 2: ARM (attendu ARMED) ---')
send_cmd(CommandId.ARM)
st = wait_state(McState.ARMED, label='ARM')
print('  last_cmd_result:', st.last_cmd_result)

print('--- phase 3: SET_IQ=1.0 (attendu RUNNING + tensions non nulles) ---')
voltages.clear()
send_cmd(CommandId.SET_IQ, value=1.0)
st = wait_state(McState.RUNNING, label='RUNNING')
time.sleep(0.5)
st = latest_status
nonzero = [v for v in voltages if abs(v[0]) > 0.01 or abs(v[1]) > 0.01 or abs(v[2]) > 0.01]
print(f'  iq_ref_eff={st.iq_ref_eff:.3f} tensions non nulles: {len(nonzero)}/{len(voltages)}')
assert st.state == McState.RUNNING
assert len(nonzero) > 0, 'aucune tension non nulle en RUNNING'
assert abs(st.iq_ref_eff - 1.0) < 0.01

print('--- phase 4: STOP (attendu rampe puis IDLE) ---')
send_cmd(CommandId.STOP)
st = wait_state(McState.IDLE, timeout=3.0, label='STOP->IDLE')
print(f'  iq_ref_eff={st.iq_ref_eff:.3f}')

print('--- phase 5: SET_CONFIG pi_q.Kp=2.0 + COMMIT (attendu config_rev++ et result OK) ---')
rev_before = latest_status.config_rev
config_results.clear()
send_cmd(CommandId.SET_CONFIG, value=2.0, param_id=4)  # PARAM_PI_Q_KP
send_cmd(CommandId.CONFIG_COMMIT)
time.sleep(0.5)
st = latest_status
print(f'  config_rev: {rev_before} -> {st.config_rev}, results: {[(r.status, r.value_echo) for r in config_results]}')
assert st.config_rev > rev_before, 'config_rev non incrémenté'
assert any(r.status == 0 for r in config_results), 'pas de ConfigApplyResult OK'

print('--- phase 6: SET_CONFIG invalide (Iq=10) + COMMIT (attendu rejet atomique) ---')
rev_before = latest_status.config_rev
config_results.clear()
send_cmd(CommandId.SET_CONFIG, value=10.0, param_id=7)  # PARAM_IQ_REFERENCE
send_cmd(CommandId.SET_CONFIG, value=3.0, param_id=4)   # valide mais doit être rejeté aussi (atomicité)
send_cmd(CommandId.CONFIG_COMMIT)
time.sleep(0.5)
st = latest_status
print(f'  config_rev: {rev_before} -> {st.config_rev} (inchangé attendu), results: '
      f'{[(r.status, r.num_rejects, list(r.reject_reasons)) for r in config_results]}')
assert st.config_rev == rev_before, 'config_rev a changé malgré le rejet (atomicité violée)'
assert any(r.status == 1 and r.num_rejects >= 1 for r in config_results), 'pas de rejet détaillé'

sensor_stop = True
stop = True
print('SMOKE TEST OK')
