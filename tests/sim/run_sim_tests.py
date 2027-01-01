#!/usr/bin/env python3
# =============================================================================
# run_sim_tests.py — Exécuteur des scénarios simulation (make test-sim)
# =============================================================================
# Ordre d'exécution :
#   1. scénarios Python-level (validateur de config — pas de QEMU) ;
#   2. lancement de QEMU avec le firmware réel (le Rig capture les trames
#      DEPUIS le boot pour TEST-S-112) ;
#   3. scénarios QEMU dans l'ordre (TEST-S-111 en dernier : il gèle le
#      firmware) ;
#   4. arrêt de QEMU, écriture de build/sim_test_results.txt ;
#   5. génération du rapport consolidé build/test_report.md (+ contrôle
#      TEST-S-128 / REQ-FONC-010) via tools/generate_report.py.
#
# Codes de sortie : 0 = tous les scénarios passent, 1 = au moins un échec.
# =============================================================================

import os
import subprocess
import sys
import time

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "tests", "sim"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "shared"))
sys.path.insert(0, os.path.join(PROJECT_ROOT, "simulator", "core"))

from harness import Rig, QemuSession
import scenarios

# (test_id, req_ids, fonction, phase) — phase "py" = sans QEMU, "qemu" = avec
SCENARIOS = [
    ("TEST-S-104", ["REQ-SAFE-003"], scenarios.test_s_104_yaml_iq_clamp, "py"),
    ("TEST-S-121", ["REQ-FONC-002"], scenarios.test_s_121_backend_inconnu, "py"),
    ("TEST-S-127", ["REQ-FONC-009"], scenarios.test_s_127_contrainte_periodes, "py"),
    ("TEST-S-126", ["REQ-FONC-008"], scenarios.test_s_126_journal_config, "py"),
    ("TEST-S-120", ["REQ-FONC-001"], scenarios.test_s_120_commandes_interface, "py"),
    ("TEST-S-112", ["REQ-SAFE-010"], scenarios.test_s_112_boot_no_voltage, "qemu"),
    ("TEST-S-124", ["REQ-FONC-006"], scenarios.test_s_124_parcours_commandes, "qemu"),
    ("TEST-S-123", ["REQ-FONC-005"], scenarios.test_s_123_set_config_valide, "qemu"),
    ("TEST-S-107", ["REQ-SAFE-005"], scenarios.test_s_107_set_config_invalide, "qemu"),
    ("TEST-S-101", ["REQ-SAFE-001"], scenarios.test_s_101_defaut_capteur_running, "qemu"),
    ("TEST-S-102", ["REQ-SAFE-001"], scenarios.test_s_102_pas_de_relance_sans_ack, "qemu"),
    ("TEST-S-103", ["REQ-SAFE-002"], scenarios.test_s_103_perte_capteurs_prolongee, "qemu"),
    ("TEST-S-105", ["REQ-SAFE-004"], scenarios.test_s_105_deadman, "qemu"),
    ("TEST-S-106", ["REQ-SAFE-004"], scenarios.test_s_106_pas_de_redemarrage_apres_deadman, "qemu"),
    ("TEST-S-108", ["REQ-SAFE-006"], scenarios.test_s_108_arm_refuse_omega, "qemu"),
    ("TEST-S-109", ["REQ-SAFE-007"], scenarios.test_s_109_derive_angle, "qemu"),
    ("TEST-S-110", ["REQ-SAFE-008"], scenarios.test_s_110_surintensite, "qemu"),
    ("TEST-S-125", ["REQ-FONC-007"], scenarios.test_s_125_cause_fault_visible, "qemu"),
    ("TEST-S-122", ["REQ-FONC-004"], scenarios.test_s_122_telemetrie_csv, "qemu"),
    ("TEST-S-129", ["REQ-FONC-012"], scenarios.test_s_129_stabilite_boucle, "qemu"),
    ("TEST-S-111", ["REQ-SAFE-009"], scenarios.test_s_111_watchdog_gel_boucle, "qemu"),
]


def check_build_artifacts():
    missing = []
    if not os.path.isfile(os.path.join(PROJECT_ROOT, "firmware", "build", "esp32-pmsm-foc.bin")):
        missing.append("firmware/build/esp32-pmsm-foc.bin (make build)")
    if not os.path.isfile(os.path.join(PROJECT_ROOT, "simulator", "build", "libpmsm_sim_shared.so")):
        missing.append("simulator/build/libpmsm_sim_shared.so (make build-sim)")
    if missing:
        print("ARTEFACTS MANQUANTS :")
        for m in missing:
            print(f"  - {m}")
        return False
    return True


def main():
    os.chdir(PROJECT_ROOT)
    env = dict(os.environ)
    env.pop("LD_LIBRARY_PATH", None)

    if not check_build_artifacts():
        print("Compilez d'abord : make build (ou ./tools/build_all.sh)")
        return 1

    from config_loader import load_config
    config = load_config()

    results = []  # (test_id, req_ids, status, message)

    def run_scenario(test_id, req_ids, fn, ctx):
        t0 = time.monotonic()
        try:
            fn(ctx.get("rig"), ctx)
            dt = time.monotonic() - t0
            results.append((test_id, req_ids, "PASS", f"{dt:.1f}s"))
            print(f"  PASS {test_id} ({dt:.1f}s)")
            return True
        except Exception as e:
            dt = time.monotonic() - t0
            msg = f"{type(e).__name__}: {e}"
            results.append((test_id, req_ids, "FAIL", msg))
            print(f"  FAIL {test_id} ({dt:.1f}s) — {msg}")
            return False

    # --- 1. Scénarios Python-level ----------------------------------------
    print("=== Scénarios Python-level (validateur de config) ===")
    ctx = {"config": config}
    for test_id, req_ids, fn, phase in SCENARIOS:
        if phase == "py":
            run_scenario(test_id, req_ids, fn, ctx)

    # --- 2./3. Scénarios QEMU ----------------------------------------------
    print("=== Scénarios QEMU (firmware réel) ===")
    rig = Rig()
    rig.start()  # capture depuis le boot (TEST-S-112)
    qemu = QemuSession()
    ctx = {"config": config, "rig": rig, "qemu": qemu}
    try:
        print("  Lancement de QEMU...")
        qemu.launch()
        print("  Firmware prêt.")
        for test_id, req_ids, fn, phase in SCENARIOS:
            if phase == "qemu":
                ok = run_scenario(test_id, req_ids, fn, ctx)
                if test_id == "TEST-S-111":
                    break  # le firmware est gelé : dernier scénario de toute façon
    finally:
        qemu.stop()
        rig.stop()

    # --- 4. Résultats -------------------------------------------------------
    os.makedirs(os.path.join(PROJECT_ROOT, "build"), exist_ok=True)
    results_path = os.path.join(PROJECT_ROOT, "build", "sim_test_results.txt")
    with open(results_path, "w") as f:
        f.write("# Résultats des scénarios simulation (make test-sim)\n")
        for test_id, req_ids, status, msg in results:
            f.write(f"{status} {test_id} [{' '.join(req_ids)}] {msg}\n")
    n_pass = sum(1 for r in results if r[2] == "PASS")
    n_fail = sum(1 for r in results if r[2] == "FAIL")
    print(f"\n=== {n_pass} PASS / {n_fail} FAIL — résultats: {results_path} ===")

    # --- 5. Rapport consolidé + contrôle TEST-S-128 -------------------------
    sys.path.insert(0, os.path.join(PROJECT_ROOT, "tools"))
    import generate_report as gr

    report_rc = gr.main()
    report_path = os.path.join(PROJECT_ROOT, "build", "test_report.md")
    reqs, _, _ = gr.load_master()
    s128_ok = gr.report_covers_all_reqs(report_path, reqs) and report_rc == 0
    results.append(("TEST-S-128", ["REQ-FONC-010"],
                    "PASS" if s128_ok else "FAIL",
                    f"rapport_couvre_toutes_REQ={s128_ok}"))
    print(f"  {'PASS' if s128_ok else 'FAIL'} TEST-S-128 "
          f"(rapport consolidé build/test_report.md couvre toutes les REQ)")

    # Réécrit les résultats avec TEST-S-128 inclus
    with open(results_path, "w") as f:
        f.write("# Résultats des scénarios simulation (make test-sim)\n")
        for test_id, req_ids, status, msg in results:
            f.write(f"{status} {test_id} [{' '.join(req_ids)}] {msg}\n")

    n_fail = sum(1 for r in results if r[2] == "FAIL")
    return 0 if n_fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
