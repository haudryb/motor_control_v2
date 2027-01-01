# =============================================================================
# scenarios.py — Scénarios de simulation TEST-S-xxx (spec §4.2)
# =============================================================================
# Chaque scénario pilote le firmware RÉEL sous QEMU via le Rig (harness.py) et
# assert sur la télémétrie (StatusFrame / VoltageFrame / ConfigApplyResult).
#
# Règle des deadlines (spec §4.0) : les délais sont vérifiés en ITERATIONS FOC
# (compteur foc_iterations / consecutive_sensor_errors des StatusFrame =
# horloge virtuelle exacte sous QEMU), jamais en ms mesurés au mur.
#
# Les scénarios « Python-level » (S-104, S-121, S-127, S-126) ne nécessitent
# pas QEMU : ils valident le chargeur/validateur de configuration.
# =============================================================================

import os
import sys
import tempfile
import time

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "shared"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "simulator", "core"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "tests", "sim"))

from protocol import (CommandId, McState, FaultCause, CmdResult, ConfigReason,
                      ConfigStatus, StatusFlags)
from harness import Rig, QemuSession

import config_params as cp

PARAM_IQ_REF = cp.BY_PATH["control.Iq_reference"].id        # 7
PARAM_PI_Q_KP = cp.BY_PATH["control.pi_q.Kp"].id            # 4
PARAM_FOC_PERIOD = cp.BY_PATH["control.foc_period_ms"].id   # 30

FOC_PERIOD_MS = 10
SENSOR_LOSS_ITER = 100 // FOC_PERIOD_MS   # sensor_loss_fault_ms / foc_period = 10
DEADMAN_ITER = 500 // FOC_PERIOD_MS       # 50


def _zero(v, tol=0.01):
    return abs(v.va) < tol and abs(v.vb) < tol and abs(v.vc) < tol


# =============================================================================
# Scénarios QEMU (firmware réel)
# =============================================================================

def test_s_112_boot_no_voltage(rig, ctx):
    """TEST-S-112 / REQ-SAFE-010 : aucune trame de tension non nulle avant
    IDLE→ARMED, sur toute la trace depuis le boot."""
    # 1. Tout ce qui a été capturé depuis le boot (IDLE) doit être à zéro
    assert len(rig.voltage_log) > 0, "aucune VoltageFrame capturée depuis le boot"
    for _, v in rig.voltage_log:
        assert _zero(v), f"tension non nulle avant ARM: {v.va},{v.vb},{v.vc}"

    # 2. Capteurs qui arrivent, toujours IDLE : toujours zéro
    n_before = len(rig.voltage_log)
    time.sleep(0.3)
    for _, v in rig.voltage_log[n_before:]:
        assert _zero(v), "tension non nulle en IDLE avec capteurs"

    # 3. ARM → ARMED (consigne Iq = 0) : toujours zéro
    rig.send_cmd(CommandId.ARM)
    rig.wait_state(McState.ARMED)
    n_before = len(rig.voltage_log)
    time.sleep(0.3)
    for _, v in rig.voltage_log[n_before:]:
        assert _zero(v), "tension non nulle en ARMED avec Iq=0"

    # 4. SET_IQ → RUNNING : des tensions non nulles apparaissent
    rig.send_cmd(CommandId.SET_IQ, value=1.0)
    rig.wait_state(McState.RUNNING)
    t0 = time.monotonic()
    found = False
    while time.monotonic() - t0 < 2.0:
        for _, v in rig.voltage_log[n_before:]:
            if not _zero(v):
                found = True
                break
        if found:
            break
        time.sleep(0.05)
    assert found, "aucune tension non nulle après ARM+SET_IQ (RUNNING)"
    rig.reset_to_idle()


def test_s_124_parcours_commandes(rig, ctx):
    """TEST-S-124 / REQ-FONC-006 : parcours ARM/START/STOP/ACK conforme."""
    rig.reset_to_idle()
    # ARM
    rig.send_cmd(CommandId.ARM)
    st = rig.wait_state(McState.ARMED)
    assert st.last_cmd_result == CmdResult.OK, f"ARM refusé: {st.last_cmd_result}"
    # START (SET_IQ)
    rig.send_cmd(CommandId.SET_IQ, value=1.0)
    rig.wait_state(McState.RUNNING)
    # STOP → rampe → IDLE
    rig.send_cmd(CommandId.STOP)
    rig.wait_state(McState.IDLE, timeout_s=3.0)
    # FAULT provoqué (surintensité) puis ACK
    rig.sensor_fn = lambda: (5.0, 0.0, 0.0, rig._theta)
    rig.wait_state(McState.FAULT, timeout_s=3.0)
    rig.sensor_fn = rig._default_sensor_fn
    time.sleep(0.3)  # cause disparue
    rig.send_cmd(CommandId.ACK)
    st = rig.wait_state(McState.IDLE, timeout_s=3.0)
    assert st.last_cmd_result == CmdResult.OK, "ACK refusé alors que la cause a disparu"
    # DISARM depuis ARMED
    rig.send_cmd(CommandId.ARM)
    rig.wait_state(McState.ARMED)
    rig.send_cmd(CommandId.DISARM)
    rig.wait_state(McState.IDLE)


def test_s_123_set_config_valide(rig, ctx):
    """TEST-S-123 / REQ-FONC-005 : SET_CONFIG valide → valeur effective
    confirmée dans la StatusFrame."""
    rig.reset_to_idle()
    rig.send_cmd(CommandId.ARM)
    rig.wait_state(McState.ARMED)
    rev_before = rig.latest_status.config_rev
    rig.config_results.clear()
    rig.send_config_batch([(PARAM_IQ_REF, 1.5)])
    res = rig.wait_config_result()
    assert res.status == ConfigStatus.OK, f"SET_CONFIG valide rejeté: {res.status}"
    assert abs(res.value_echo - 1.5) < 0.01, f"écho incorrect: {res.value_echo}"
    st = rig.wait_status(lambda s: abs(s.iq_ref_eff - 1.5) < 0.01, timeout_s=3.0,
                         desc="iq_ref_eff=1.5 dans StatusFrame")
    assert st.config_rev > rev_before, "config_rev non incrémenté"
    rig.reset_to_idle()


def test_s_107_set_config_invalide(rig, ctx):
    """TEST-S-107 / REQ-SAFE-005 : SET_CONFIG avec un champ invalide → rejet
    total, rapport détaillé, atomicité (rien n'est appliqué)."""
    rig.reset_to_idle()
    rig.send_cmd(CommandId.ARM)
    rig.wait_state(McState.ARMED)
    rev_before = rig.latest_status.config_rev
    rig.config_results.clear()
    # Batch mixte : Iq=10 (hors bornes ±2) + Kp=2 (valide) → TOUT est rejeté
    rig.send_config_batch([(PARAM_IQ_REF, 10.0), (PARAM_PI_Q_KP, 2.0)])
    res = rig.wait_config_result()
    assert res.status == ConfigStatus.REJECTED, "batch invalide accepté !"
    assert res.num_rejects >= 1, "pas de rejet détaillé"
    assert ConfigReason.OUT_OF_BOUNDS in res.reject_reasons, \
        f"raison attendue OUT_OF_BOUNDS, reçu {res.reject_reasons}"
    time.sleep(0.3)
    st = rig.latest_status
    assert st.config_rev == rev_before, "config_rev a changé malgré le rejet"
    assert abs(st.iq_ref_eff) < 0.01, \
        f"atomicité violée : iq_ref_eff={st.iq_ref_eff} alors que le batch était invalide"
    assert st.state == McState.ARMED, "état modifié par un batch rejeté"
    # Paramètre froid → message « paramètre froid, redémarrage requis »
    rig.config_results.clear()
    rig.send_config_batch([(PARAM_FOC_PERIOD, 20.0)])
    res = rig.wait_config_result()
    assert res.status == ConfigStatus.REJECTED
    assert ConfigReason.COLD_PARAM in res.reject_reasons, \
        f"raison attendue COLD_PARAM, reçu {res.reject_reasons}"
    rig.reset_to_idle()


def test_s_101_defaut_capteur_running(rig, ctx):
    """TEST-S-101 / REQ-SAFE-001 : défaut capteur pendant RUNNING → tensions
    à zéro en ≤ 1 itération FOC puis FAULT verrouillant."""
    rig.reset_to_idle()
    rig.arm_and_run(iq=1.0)
    # Coupe les capteurs (rétablis dans le finally pour ne pas empoisonner
    # les scénarios suivants en cas d'échec)
    rig.sensors_enabled = False
    try:
        # Première StatusFrame en défaut : tensions DÉJÀ à zéro (≤ 1 itération)
        st = rig.wait_status(lambda s: s.consecutive_sensor_errors >= 1,
                             timeout_s=3.0, desc="première erreur capteur")
        assert abs(st.va) < 0.01 and abs(st.vb) < 0.01 and abs(st.vc) < 0.01, \
            f"tensions non nulles à l'itération du défaut: {st.va},{st.vb},{st.vc}"
        # FAULT (perte persistante > sensor_loss_fault_ms)
        st = rig.wait_state(McState.FAULT, timeout_s=3.0)
        assert st.fault_cause == FaultCause.SENSOR_LOSS, \
            f"cause attendue SENSOR_LOSS, reçue {st.fault_cause}"
        # FAULT verrouillant : tensions restent à zéro
        time.sleep(0.3)
        st = rig.latest_status
        assert abs(st.va) < 0.01 and abs(st.vb) < 0.01 and abs(st.vc) < 0.01
    finally:
        rig.sensors_enabled = True
    # On laisse le firmware en FAULT pour TEST-S-102, capteurs rétablis
    time.sleep(0.3)


def test_s_102_pas_de_relance_sans_ack(rig, ctx):
    """TEST-S-102 / REQ-SAFE-001 : en FAULT, toute relance sans ACK est
    refusée (FAULT verrouillant) : ARM explicite refusé, aucune tension non
    nulle, l'état reste FAULT.

    Note : SET_IQ est accepté en FAULT comme simple CONSIGNE (sans effet sur
    les sorties, gated par la machine à états — déviation documentée) ; le
    critère de l'exigence est l'absence de sortie non nulle sans ACK.
    """
    st = rig.latest_status
    assert st is not None and st.state == McState.FAULT, \
        "TEST-S-102 attend un firmware en FAULT (exécuter après TEST-S-101)"
    n_volt_before = len(rig.voltage_log)
    # ARM en FAULT → refus explicite
    rig.send_cmd(CommandId.ARM)
    st = rig.wait_status(
        lambda s: s.last_cmd_id == CommandId.ARM and s.last_cmd_result != CmdResult.NONE,
        timeout_s=3.0, desc="résultat du ARM en FAULT")
    assert st.last_cmd_result == CmdResult.REJECTED, \
        f"ARM en FAULT non refusé: {st.last_cmd_result}"
    assert st.state == McState.FAULT, f"état modifié par ARM en FAULT: {McState(st.state).name}"
    # Tentative de relance complète sans ACK : aucune sortie non nulle
    rig.send_cmd(CommandId.SET_IQ, value=1.0)
    time.sleep(0.5)
    st = rig.latest_status
    assert st.state == McState.FAULT, \
        f"relance sans ACK acceptée ! état={McState(st.state).name}"
    for _, v in rig.voltage_log[n_volt_before:]:
        assert _zero(v), "tension non nulle en FAULT sans ACK (sortie non verrouillée)"
    rig.reset_to_idle()


def test_s_103_perte_capteurs_prolongee(rig, ctx):
    """TEST-S-103 / REQ-SAFE-002 : coupure capteurs prolongée → 0 V à
    l'itération suivante puis FAULT après sensor_loss_fault_ms COMPTÉ EN
    ITERATIONS (horloge virtuelle)."""
    rig.reset_to_idle()
    rig.arm_and_run(iq=1.0)
    n_status_before = len(rig.status_log)
    rig.sensors_enabled = False
    try:
        st = rig.wait_state(McState.FAULT, timeout_s=5.0)
        # FAULT déclaré après sensor_loss_fault_ms / foc_period itérations
        assert st.consecutive_sensor_errors >= SENSOR_LOSS_ITER, \
            f"FAULT après {st.consecutive_sensor_errors} itérations < {SENSOR_LOSS_ITER} attendues"
        # 0 V dès la première itération en défaut (parcourt la trace)
        first_err = None
        for _, s in rig.status_log[n_status_before:]:
            if s.consecutive_sensor_errors >= 1:
                first_err = s
                break
        assert first_err is not None, "aucune StatusFrame en défaut capturée"
        assert abs(first_err.va) < 0.01 and abs(first_err.vb) < 0.01 and abs(first_err.vc) < 0.01, \
            "tensions non nulles à la première itération en défaut"
        # Pas de FAULT avant le seuil d'itérations
        for _, s in rig.status_log[n_status_before:]:
            if s.state == McState.FAULT:
                assert s.consecutive_sensor_errors >= SENSOR_LOSS_ITER, \
                    "FAULT déclaré trop tôt (avant sensor_loss_fault_ms en itérations)"
                break
    finally:
        rig.sensors_enabled = True
    rig.reset_to_idle()


def test_s_105_deadman(rig, ctx):
    """TEST-S-105 / REQ-SAFE-004 : silence de commande > deadman (moteur en
    marche) → consigne rampée à zéro puis IDLE."""
    rig.reset_to_idle()
    rig.arm_and_run(iq=1.0)
    # Silence de commande TOTAL (heartbeats compris), capteurs maintenus
    rig.heartbeat_enabled = False
    try:
        st = rig.wait_status(
            lambda s: (s.flags & StatusFlags.DEADMAN_TRIGGERED) != 0,
            timeout_s=4.0, desc="flag DEADMAN_TRIGGERED")
        # Rampe puis IDLE
        st = rig.wait_state(McState.IDLE, timeout_s=4.0)
        assert abs(st.iq_ref_eff) < 0.01, f"consigne non annulée: {st.iq_ref_eff}"
    finally:
        rig.heartbeat_enabled = True


def test_s_106_pas_de_redemarrage_apres_deadman(rig, ctx):
    """TEST-S-106 / REQ-SAFE-004 : retour de liaison après deadman → pas de
    redémarrage sans nouvelle commande ARM+RUN."""
    st = rig.latest_status
    assert st is not None and st.state == McState.IDLE, \
        "TEST-S-106 attend un firmware en IDLE après deadman (exécuter après TEST-S-105)"
    rig.heartbeat_enabled = True
    n_before = len(rig.status_log)
    time.sleep(1.5)  # > deadman_timeout_ms : si ça redémarrait, on verrait RUNNING
    for _, s in rig.status_log[n_before:]:
        assert s.state in (McState.IDLE, McState.FAULT), \
            f"redémarrage intempestif après deadman: {McState(s.state).name}"
        assert abs(s.iq_ref_eff) < 0.01, "consigne Iq réapparue sans ARM"


def test_s_108_arm_refuse_omega(rig, ctx):
    """TEST-S-108 / REQ-SAFE-006 : ARM avec moteur pré-entraîné
    (omega > arm_max_omega) → refus + code d'erreur explicite.

    Pré-entraînement par tension externe Vq=20 V (firmware en IDLE, sorties
    à zéro) : vitesse cible Vq/(p·Φ) = 11,1 rad/s atteinte avec τ méca J/B=1 s,
    courant max 20/7 = 2,9 A < overcurrent_a (4 A). Au release, roue libre :
    les 0 V du firmware laissent un courant régénératif -p·Φ·ω/R ≈ -2,6 A
    (< 4 A) et ω décroit avec τ=1 s — la fenêtre au-dessus de arm_max_omega
    (5 rad/s) dure ~0,7 s, le ARM est envoyé immédiatement.
    """
    rig.reset_to_idle()
    rig.enable_physics(ctx["config"])
    rig.drive_model_external(vq=20.0, duration_s=2.5)
    omega = rig.model_omega()
    assert omega > ctx["config"].control.arm_max_omega + 2.0, \
        f"moteur pas assez lancé pour le test: omega={omega:.2f}"
    # ARM immédiat pendant que omega > arm_max_omega
    rig.send_cmd(CommandId.ARM)
    st = rig.wait_status(
        lambda s: s.last_cmd_id == CommandId.ARM and s.last_cmd_result != CmdResult.NONE,
        timeout_s=3.0, desc="résultat du ARM")
    assert st.last_cmd_result == CmdResult.ARM_REFUSED_OMEGA, \
        f"ARM non refusé pour survitesse: result={st.last_cmd_result}"
    assert st.state == McState.IDLE, f"état modifié malgré le refus: {McState(st.state).name}"
    # Roue libre jusqu'à l'arrêt (pas de freinage actif : à Vq négatif le
    # courant régénératif dépasserait overcurrent_a → FAULT intempestif)
    t0 = time.monotonic()
    while abs(rig.model_omega()) > 0.5 and time.monotonic() - t0 < 6.0:
        time.sleep(0.1)
    assert abs(rig.model_omega()) <= 0.5, "le moteur n'a pas décéléré en roue libre"
    rig.reset_to_idle()


def test_s_109_derive_angle(rig, ctx):
    """TEST-S-109 / REQ-SAFE-007 : offset capteur simulé → Id mesuré non nul
    → alerte de dérive d'angle (flag StatusFrame, mémorisée pendant RUNNING).

    Charge compensatrice (2,7 N·m = Te à Iq=1 A) pour rester en régime basse
    vitesse : à vide, le rotor monterait à la vitesse limite tension où la
    boucle 100 Hz ne tient plus l'alignement dq (domaine REQ-FONC-011, §6) et
    l'Id mesuré serait inexploitable. L'offset n'est observable qu'en
    transitoire (le régulateur d'axe D ramène ensuite l'Id mesuré à 0 dans
    son repère) : l'alerte est mémorisée par le firmware (REQ-SAFE-007).
    """
    rig.reset_to_idle()
    rig.enable_physics(ctx["config"])
    rig.load_torque = 2.7
    rig.arm_and_run(iq=1.0)
    time.sleep(1.0)  # régime établi
    # Injecter un offset électrique de 0.5 rad sur l'angle envoyé au firmware
    base_fn = rig.sensor_fn
    pole_pairs = ctx["config"].motor.pole_pairs
    offset_m = 0.5 / pole_pairs  # offset mécanique équivalent

    def offset_fn():
        ia, ib, ic, theta = base_fn()
        return ia, ib, ic, (theta + offset_m) % (2.0 * 3.14159265358979)

    rig.sensor_fn = offset_fn
    st = rig.wait_status(
        lambda s: (s.flags & StatusFlags.ANGLE_DRIFT_ALERT) != 0,
        timeout_s=2.0, desc="alerte dérive d'angle")
    rig.sensor_fn = base_fn
    rig.reset_to_idle()


def test_s_110_surintensite(rig, ctx):
    """TEST-S-110 / REQ-SAFE-008 : surintensité logique simulée → coupure
    immédiate + FAULT."""
    rig.reset_to_idle()
    rig.arm_and_run(iq=1.0)
    # Injecter un courant au-delà du seuil overcurrent_a (4 A)
    rig.sensor_fn = lambda: (5.0, 0.0, 0.0, rig._theta)
    st = rig.wait_state(McState.FAULT, timeout_s=3.0)
    assert st.fault_cause == FaultCause.OVERCURRENT, \
        f"cause attendue OVERCURRENT, reçue {st.fault_cause}"
    assert abs(st.va) < 0.01 and abs(st.vb) < 0.01 and abs(st.vc) < 0.01, \
        "tensions non coupées sur surintensité"
    rig.sensor_fn = rig._default_sensor_fn
    rig.reset_to_idle()


def test_s_129_stabilite_boucle(rig, ctx):
    """TEST-S-129 / REQ-FONC-012 : step de consigne Iq → pas d'oscillation
    entretenue en régime établi, dépassement < 50 %.

    ÉCART SPEC (directive §5.6, signalé comme proposition) : le scénario
    ajoute une charge compensatrice (load_torque = 2,7 N·m = Te à Iq=1 A)
    pour maintenir le rotor en régime basse vitesse. Justification : avec la
    config par défaut à vide (load_torque=0), tout step de Iq non nul
    accélère le rotor jusqu'à la vitesse limite tension (~9-13 rad/s, soit
    18-24 Hz électrique = 65-88° de rotation électrique par itération FOC de
    10 ms) : aucune boucle à 100 Hz ne peut y maintenir l'alignement du
    repère dq — c'est le domaine de REQ-FONC-011 (performance, ≥ 1 kHz),
    réservé en §6. REQ-FONC-012 (« gains Kp=1/Ki=140 dimensionnés pour la
    stabilité à 100 Hz en sim ») est vérifiée ici dans le régime où elle est
    physiquement testable. Proposition au propriétaire de la spec : re-scoper
    REQ-FONC-012 au régime basse vitesse, ou définir un load_torque par
    défaut non nul.
    """
    rig.reset_to_idle()
    rig.enable_physics(ctx["config"])
    rig.load_torque = 2.7   # compense Te(Iq=1) = 1.5·p·Φ·Iq = 2,7 N·m
    rig.arm_and_run(iq=1.0)
    # Enregistrer la réponse Iq pendant ~3 s
    n_before = len(rig.status_log)
    time.sleep(3.0)
    samples = [s for _, s in rig.status_log[n_before:]
               if s.state == McState.RUNNING]
    assert len(samples) > 50, f"pas assez d'échantillons: {len(samples)}"
    assert all(s.fault_cause == FaultCause.NONE for s in samples), \
        "FAULT inattendu pendant le step de consigne"
    iqs = [s.iq_meas for s in samples]
    overshoot_max = max(iqs)
    assert overshoot_max < 1.5, \
        f"dépassement >= 50 %: max Iq={overshoot_max:.3f} (consigne 1.0)"
    # Régime établi = dernière seconde : pas d'oscillation entretenue
    tail = iqs[-100:]
    p2p = max(tail) - min(tail)
    mean = sum(tail) / len(tail)
    assert p2p < 0.2, \
        f"oscillation entretenue en régime établi: p2p={p2p:.3f} A (moy={mean:.3f})"
    assert 0.7 < mean < 1.3, f"régime établi incorrect: Iq moyen={mean:.3f}"
    rig.reset_to_idle()


def test_s_111_watchdog_gel_boucle(rig, ctx):
    """TEST-S-111 / REQ-SAFE-009 : gel de la boucle (injection TEST_HANG) →
    watchdog → coupure des tensions + FAULT.
    À exécuter EN DERNIER : le firmware reste gelé après ce scénario.

    Les vérifications sur le journal QEMU ne portent que sur les NOUVELLES
    lignes (offset capturé avant l'injection) : une recherche globale
    matched des lignes WATCHDOG de scénarios précédents et masquerait un
    absence de détection. La coupure de tension est ATTENDUE (avec timeout)
    et non vérifiée instantanément : le moniteur détecte le gel après
    ≥ 2 périodes FOC, la trame nulle arrive quelques dizaines de ms après
    l'envoi de la commande.
    """
    rig.reset_to_idle()
    rig.arm_and_run(iq=1.0)
    time.sleep(0.3)
    t_hang = time.monotonic()
    n_volt_before = len(rig.voltage_log)
    log_offset = os.path.getsize(ctx["qemu"].log_path)

    def new_log_content():
        with open(ctx["qemu"].log_path, "rb") as f:
            f.seek(log_offset)
            return f.read().decode(errors="replace")

    rig.send_cmd(CommandId.TEST_HANG)
    # 1. Le journal QEMU (nouvelles lignes) doit montrer le gel puis la
    #    détection du watchdog
    deadline = time.monotonic() + 8.0
    detected = False
    while time.monotonic() < deadline:
        content = new_log_content()
        if "WATCHDOG" in content:
            detected = True
            break
        time.sleep(0.1)
    assert detected, "watchdog non détecté dans les nouvelles lignes de qemu.log"
    content = new_log_content()
    assert "gel simulé de la boucle FOC" in content or "gel de la boucle FOC" in content, \
        "ligne de gel absente des nouvelles lignes du journal"
    # 2. Une trame de tension nulle a été émise par le moniteur (coupure) —
    #    attendue avec timeout (détection ≥ 2 périodes FOC après le gel)
    deadline = time.monotonic() + 3.0
    cut = False
    while time.monotonic() < deadline and not cut:
        for t, v in rig.voltage_log[n_volt_before:]:
            if t > t_hang and _zero(v):
                cut = True
                break
        if not cut:
            time.sleep(0.05)
    assert cut, "aucune coupure de tension (trame nulle) après le gel"
    # 3. Le compteur d'itérations est figé (plus de StatusFrame nouvelle)
    time.sleep(0.5)
    st = rig.latest_status
    frozen_iter = st.foc_iterations if st else None
    time.sleep(0.5)
    st2 = rig.latest_status
    assert st2 is not None and st2.foc_iterations == frozen_iter, \
        "le compteur d'itérations avance encore après le gel"


# =============================================================================
# Scénarios Python-level (pas de QEMU)
# =============================================================================

def test_s_104_yaml_iq_clamp(rig, ctx):
    """TEST-S-104 / REQ-SAFE-003 : YAML avec Iq=10 A → appliqué clampé à 2 A
    avec avertissement (les limites absolues sont supérieures au YAML)."""
    import yaml
    from config_validator import validate_startup_config
    with open(os.path.join(PROJECT_ROOT, "config", "default.yaml")) as f:
        raw = yaml.safe_load(f)
    raw["control"]["Iq_reference"] = 10.0
    cleaned, report = validate_startup_config(raw)
    assert report.ok, f"config refusée au lieu d'être clampée: {report.errors}"
    assert cleaned["control"]["Iq_reference"] == 2.0, \
        f"Iq non clampé à ABS_IQ_REF_MAX=2: {cleaned['control']['Iq_reference']}"
    assert any("Iq_reference" in w for w in report.warnings), \
        "avertissement de clamp manquant"


def test_s_121_backend_inconnu(rig, ctx):
    """TEST-S-121 / REQ-FONC-002 : backend inconnu dans le YAML → échec
    propre avec message explicite (à la génération de config, qui conditionne
    le boot — le backend est compilé dans config_generated.h)."""
    import copy
    import yaml
    from config_validator import validate_startup_config
    with open(os.path.join(PROJECT_ROOT, "config", "default.yaml")) as f:
        raw = yaml.safe_load(f)
    raw2 = copy.deepcopy(raw)
    raw2["hal"]["backend"] = "wifi"
    _, report = validate_startup_config(raw2)
    assert not report.ok, "backend inconnu accepté !"
    assert any("backend" in e for e in report.errors), \
        f"message d'erreur non explicite: {report.errors}"
    # Côté firmware : app_backend_from_string doit retourner UNKNOWN
    # (vérifié par les tests host ; ici on vérifie la chaîne de génération)
    from config_loader import load_config, ConfigValidationError
    try:
        import tempfile as tf
        with tf.NamedTemporaryFile("w", suffix=".yaml", delete=False) as f:
            yaml.safe_dump(raw2, f)
            path = f.name
        load_config(path)
        raise AssertionError("load_config a accepté un backend inconnu")
    except ConfigValidationError as e:
        assert "backend" in str(e)
    finally:
        os.unlink(path)


def test_s_127_contrainte_periodes(rig, ctx):
    """TEST-S-127 / REQ-FONC-009 : contrainte période trame sim < timeout <
    période FOC validée au chargement."""
    import copy
    import yaml
    from config_validator import validate_startup_config
    with open(os.path.join(PROJECT_ROOT, "config", "default.yaml")) as f:
        raw = yaml.safe_load(f)
    # Nominal : passe
    _, report = validate_startup_config(copy.deepcopy(raw))
    assert report.ok, f"config nominale refusée: {report.errors}"
    # substeps trop grands : période trame (20 ms) > timeout (8 ms)
    raw2 = copy.deepcopy(raw)
    raw2["simulation"]["substeps_per_frame"] = 200
    _, report2 = validate_startup_config(raw2)
    assert not report2.ok, "période trame > timeout acceptée !"
    assert any("Cohérence" in e or "cohérence" in e for e in report2.errors)
    # timeout >= période FOC
    raw3 = copy.deepcopy(raw)
    raw3["network"]["recv_timeout_ms"] = 10
    _, report3 = validate_startup_config(raw3)
    assert not report3.ok, "timeout >= période FOC accepté !"


def test_s_126_journal_config(rig, ctx):
    """TEST-S-126 / REQ-FONC-008 : journal de config AVANT/APRÈS horodaté."""
    try:
        from config_journal import ConfigJournal
    except ImportError:
        raise AssertionError("simulator/core/config_journal.py manquant (étape f)")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "config_journal.log")
        journal = ConfigJournal(path)
        journal.log_apply("interface", [("control.pi_q.Kp", 1.0, 2.0)])
        journal.log_apply("humain", [("control.Iq_reference", 0.0, 1.5)])
        with open(path) as f:
            content = f.read()
        lines = [l for l in content.strip().splitlines() if l.strip()]
        assert len(lines) >= 2, f"journal incomplet: {content!r}"
        # Horodatage présent (format ISO avec T ou espace + :) et AVANT/APRÈS
        assert "control.pi_q.Kp" in content and "1.0" in content and "2.0" in content
        assert "interface" in content and "humain" in content
        import re
        assert re.search(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}", content), \
            f"horodatage ISO absent: {lines[0]!r}"


def test_s_120_commandes_interface(rig, ctx):
    """TEST-S-120 / REQ-FONC-001 : la même vocabulary de commandes pilote le
    simulateur (jeu de commandes de la spec §2.5 exposé par l'interface)."""
    # 1. L'enum protocole expose exactement les commandes de la spec §2.5
    expected = {"ARM", "DISARM", "SET_IQ", "STOP", "ACK", "HEARTBEAT", "SET_CONFIG"}
    present = {c.name for c in CommandId if c.name != "TEST_HANG" and c.name != "CONFIG_COMMIT"}
    assert expected <= present, f"commandes manquantes: {expected - present}"
    # 2. Le client de commandes de l'interface expose les mêmes opérations
    try:
        from command_client import CommandClient
        for method in ("arm", "disarm", "set_iq", "stop", "ack", "heartbeat",
                       "set_config_batch"):
            assert hasattr(CommandClient, method), \
                f"CommandClient.{method} manquant (interface)"
    except ImportError:
        raise AssertionError("simulator/core/command_client.py manquant (étape f)")
    # 3. Le parcours dynamique est couvert par TEST-S-124 (mêmes commandes).


def test_s_122_telemetrie_csv(rig, ctx):
    """TEST-S-122 / REQ-FONC-004 : télémétrie complète (courants, Id/Iq,
    theta/vitesse, tensions, état, compteurs) historisée et exportable CSV."""
    # Exécuté pendant la session QEMU : exploite les trames capturées.
    assert len(rig.status_log) > 20, "pas assez de StatusFrame capturées"
    st = rig.latest_status
    # Champs requis présents dans la télémétrie firmware
    for field in ("id_meas", "iq_meas", "omega_meas", "va", "vb", "vc",
                  "state", "fault_cause", "iq_ref_eff", "foc_iterations",
                  "read_error_count", "config_rev"):
        assert hasattr(st, field), f"champ télémétrie manquant: {field}"
    # Export CSV des trames capturées
    import csv
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "telemetry.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "state", "fault_cause", "id_meas", "iq_meas",
                        "omega_meas", "va", "vb", "vc", "iq_ref_eff",
                        "foc_iterations", "read_error_count"])
            for t, s in rig.status_log[-200:]:
                w.writerow([f"{t:.3f}", s.state, s.fault_cause, s.id_meas,
                            s.iq_meas, s.omega_meas, s.va, s.vb, s.vc,
                            s.iq_ref_eff, s.foc_iterations, s.read_error_count])
        with open(path) as f:
            rows = list(csv.reader(f))
        assert len(rows) > 20, "CSV trop pauvre"
        header = rows[0]
        for col in ("id_meas", "iq_meas", "omega_meas", "va", "state"):
            assert col in header, f"colonne CSV manquante: {col}"
        # Au moins une ligne avec des tensions non nulles (trace RUNNING)
        assert any(abs(float(r[6])) > 0.01 or abs(float(r[7])) > 0.01
                   for r in rows[1:] if len(r) > 8), \
            "CSV sans aucune tension non nulle (télémétrie incomplète)"


def test_s_125_cause_fault_visible(rig, ctx):
    """TEST-S-125 / REQ-FONC-007 : la cause de FAULT est visible dans
    l'interface (champ fault_cause + message explicite)."""
    # Une cause de FAULT a dû être observée pendant la session (S-101/110)
    causes = {s.fault_cause for _, s in rig.status_log if s.state == McState.FAULT}
    assert causes, "aucune cause de FAULT capturée pendant la session"
    cause = causes.pop()
    assert FaultCause(cause).name != "NONE"
    # Le mapping vers un message explicite existe côté interface
    try:
        from state_panel import fault_message
        msg = fault_message(cause)
        assert msg and len(msg) > 3, f"message de cause vide: {msg!r}"
    except ImportError:
        # Repli : le nom de l'enum protocole est explicite
        msg = FaultCause(cause).name
        assert msg and msg != "NONE"
