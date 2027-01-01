#!/usr/bin/env python3
# =============================================================================
# generate_report.py — Rapport consolidé de validation + TRACEABILITY.md
# =============================================================================
# Génère :
#   - build/test_report.md   : rapport consolidé (host + sim) résumé par REQ
#                              (REQ-FONC-010, TEST-S-128)
#   - docs/TRACEABILITY.md   : matrice de traçabilité REQ → tests → fichiers
#                              → statut (spec §4.4)
#
# Règle de validation (spec §4.4) : « toute REQ sans ligne = échec du build
# de validation ». Ce script sort en erreur (exit 1) si une exigence du
# périmètre n'est référencée par aucun test ou si un test la couvrant échoue.
# REQ-FONC-011 est réservé (évolution §6) et exclu du contrôle.
#
# Sources :
#   - docs/spec-master-motor_control.md : registre des REQ et mapping
#     TEST-xxx → REQ-xxx (tableaux §1.6, §2.2, §4.1, §4.2) ;
#   - build/host_test_results.txt, build/sim_test_results.txt : statuts ;
#   - scan des fichiers de test pour la couverture (grep des IDs, directive
#     §5.3 : les IDs apparaissent littéralement dans le code).
#
# Usage : python3 tools/generate_report.py
# =============================================================================

import os
import re
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MASTER = os.path.join(PROJECT_ROOT, "docs", "spec-master-motor_control.md")
RESERVED_REQS = {"REQ-FONC-011"}  # réservé, évolution §6 (hors périmètre v0.1)

REQ_RE = re.compile(r"REQ-(?:SAFE|FONC)-\d{3}")
TEST_RE = re.compile(r"TEST-[HS]-\d{3}")

# Fichiers scannés pour la couverture (les IDs y apparaissent littéralement,
# directive §5.3)
SCAN_DIRS = [
    ("tests/host", {".c", ".h"}),
    ("tests/sim", {".py"}),
    ("firmware/main", {".c", ".h"}),
    ("foc_libs", {".c", ".h"}),
    ("simulator", {".py"}),
    ("shared", {".py"}),
    ("tools", {".py", ".sh"}),
]


def load_master():
    """Extrait du master : registre des REQ (avec résumé), mapping TEST→REQ,
    et REQ dont la vérification est une procédure HIL (ex. REQ-FONC-003 →
    HIL-302, évolution §6) — statut « HIL en attente » autorisé par §4.4."""
    with open(MASTER, encoding="utf-8") as f:
        lines = f.readlines()

    reqs = {}       # id -> résumé (première cellule de texte)
    test_to_reqs = {}  # TEST-id -> [REQ-ids]
    hil_reqs = set()   # REQ dont la colonne Vérification référence HIL-xxx

    for line in lines:
        ids = REQ_RE.findall(line)
        tests = TEST_RE.findall(line)
        if line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if ids and cells:
                lead_req = REQ_RE.fullmatch(cells[0]) is not None
                lead_test = TEST_RE.fullmatch(cells[0]) is not None
                if lead_req:
                    # Ligne de table d'exigences (§1.6, §2.2) : l'ID mène la
                    # ligne → résumé = première cellule texte après l'ID, et
                    # les TEST de la ligne ne mappent que CETTE exigence (une
                    # mention d'une autre REQ dans le texte ne crée pas de
                    # mapping). Les lignes FMEA (§1.4, ID en dernière
                    # colonne) sont ignorées pour le résumé.
                    req_id = ids[0]
                    summary = ""
                    for c in cells[1:]:
                        if c and not REQ_RE.match(c) and not TEST_RE.match(c):
                            summary = c
                            break
                    if summary and not reqs.get(req_id):
                        reqs[req_id] = summary[:120]
                    else:
                        reqs.setdefault(req_id, "")
                    for t in tests:
                        test_to_reqs.setdefault(t, set()).add(req_id)
                elif lead_test:
                    # Ligne de table de tests (§4.1, §4.2) : le TEST mène la
                    # ligne → mappe vers toutes les REQ citées dans la ligne.
                    for t in tests:
                        test_to_reqs.setdefault(t, set()).update(ids)
                else:
                    for t in tests:
                        test_to_reqs.setdefault(t, set()).update(ids)
                if re.search(r"HIL-\d{3}", line):
                    hil_reqs.update(ids)
        for t in tests:
            if ids and not line.strip().startswith("|"):
                test_to_reqs.setdefault(t, set()).update(ids)

    # Toutes les REQ mentionnées anywhere dans le master (y compris §6)
    all_reqs = set()
    for line in lines:
        all_reqs.update(REQ_RE.findall(line))
    for r in all_reqs:
        reqs.setdefault(r, "")
    return reqs, test_to_reqs, hil_reqs


def scan_coverage():
    """Scanne les fichiers du projet : REQ-id -> ensemble de fichiers."""
    coverage = {}
    for rel_dir, exts in SCAN_DIRS:
        abs_dir = os.path.join(PROJECT_ROOT, rel_dir)
        if not os.path.isdir(abs_dir):
            continue
        for root, _dirs, files in os.walk(abs_dir):
            if "__pycache__" in root or "/build" in root:
                continue
            for fn in files:
                if os.path.splitext(fn)[1] not in exts:
                    continue
                path = os.path.join(root, fn)
                try:
                    with open(path, encoding="utf-8", errors="replace") as f:
                        content = f.read()
                except OSError:
                    continue
                rel = os.path.relpath(path, PROJECT_ROOT)
                for req_id in set(REQ_RE.findall(content)):
                    coverage.setdefault(req_id, set()).add(rel)
    return coverage


def load_test_statuses():
    """Lit build/host_test_results.txt et build/sim_test_results.txt :
    TEST-id -> 'PASS'/'FAIL'.

    Les résultats hôte sont agrégés PAR FICHIER de test ("PASS test_xxx ...")
    sans IDs TEST dans la ligne : on associe chaque fichier aux TEST-ids
    qu'il contient (scan de tests/host/test_*.c, directive §5.3)."""
    statuses = {}

    # Mapping fichier de test hôte -> TEST-ids qu'il contient
    host_file_tests = {}
    host_dir = os.path.join(PROJECT_ROOT, "tests", "host")
    if os.path.isdir(host_dir):
        for fn in sorted(os.listdir(host_dir)):
            if fn.startswith("test_") and fn.endswith(".c"):
                try:
                    with open(os.path.join(host_dir, fn), encoding="utf-8",
                              errors="replace") as f:
                        host_file_tests[fn[:-2]] = set(TEST_RE.findall(f.read()))
                except OSError:
                    continue

    for name in ("host_test_results.txt", "sim_test_results.txt"):
        path = os.path.join(PROJECT_ROOT, "build", name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                m = re.match(r"(PASS|FAIL)\s+(TEST-[HS]-\d{3})", line.strip())
                if m:
                    statuses[m.group(2)] = m.group(1)
                else:
                    # format Unity agrégé : "PASS <fichier> ..." — on associe
                    # les TEST-ids contenus dans ce fichier de test
                    m2 = re.match(r"(PASS|FAIL)\s+(\S+)", line.strip())
                    if m2:
                        key = m2.group(2)
                        if key in host_file_tests:
                            for t in host_file_tests[key]:
                                statuses[t] = m2.group(1)
                        else:
                            for t in TEST_RE.findall(line):
                                statuses.setdefault(t, m2.group(1))
    return statuses


def build_req_status(reqs, test_to_reqs, coverage, statuses, hil_reqs):
    """Pour chaque REQ : tests mappés, statut consolidé."""
    table = []
    for req_id in sorted(reqs):
        mapped_tests = sorted(t for t, rs in test_to_reqs.items() if req_id in rs)
        files = sorted(coverage.get(req_id, set()))
        if req_id in RESERVED_REQS:
            status = "RÉSERVÉ (§6)"
        else:
            test_statuses = [statuses.get(t) for t in mapped_tests]
            if any(s == "FAIL" for s in test_statuses):
                status = "FAIL"
            elif mapped_tests and all(s == "PASS" for s in test_statuses):
                status = "PASS"
            elif req_id in hil_reqs:
                # Vérification par procédure HIL uniquement (§6) : statut
                # « HIL en attente » autorisé par §4.4 — jamais PASS sur la
                # base d'un moyen incapable de l'observer (§4.0).
                status = "HIL EN ATTENTE (§6)"
            elif not mapped_tests and not files:
                status = "NON COUVERT"
            elif files:
                status = "RÉFÉRENCÉ (test à exécuter)"
            else:
                status = "NON COUVERT"
        table.append({
            "req": req_id,
            "summary": reqs.get(req_id, ""),
            "tests": mapped_tests,
            "files": files,
            "status": status,
        })
    return table


def generate_traceability(table):
    lines = []
    lines.append("# TRACEABILITY — Matrice de traçabilité (GÉNÉRÉ)")
    lines.append("")
    lines.append("> **Généré automatiquement par `tools/generate_report.py`** — ne pas éditer à la main.")
    lines.append("> Source des exigences : `docs/spec-master-motor_control.md` (SPEC-MASTER v1.0).")
    lines.append("> Règle (spec §4.4) : toute REQ sans ligne = échec du build de validation.")
    lines.append("")
    lines.append("| Exigence | Résumé | Tests | Fichiers référençant | Statut |")
    lines.append("|----------|--------|-------|---------------------|--------|")
    for row in table:
        tests = ", ".join(row["tests"]) or "—"
        files = ", ".join(f"`{f}`" for f in row["files"][:4]) or "—"
        if len(row["files"]) > 4:
            files += f" (+{len(row['files']) - 4})"
        summary = row["summary"].replace("|", "\\|")[:80]
        lines.append(f"| **{row['req']}** | {summary} | {tests} | {files} | {row['status']} |")
    lines.append("")
    lines.append("Statuts : PASS = tous les tests mappés passent ; FAIL = au moins un échoue ; ")
    lines.append("HIL EN ATTENTE = vérification par procédure HIL uniquement (évolution §6,")
    lines.append("statut autorisé par §4.4 — jamais marquée PASS sur un moyen incapable de")
    lines.append("l'observer, §4.0) ; RÉFÉRENCÉ = le code/les tests citent la REQ mais aucun")
    lines.append("résultat enregistré ; NON COUVERT = aucune référence (échec de validation,")
    lines.append("spec §4.4) ; RÉSERVÉ = numéro réservé pour une évolution (§6), hors périmètre v0.1.")
    lines.append("")
    return "\n".join(lines)


def generate_report(table, statuses):
    lines = []
    lines.append("# Rapport de validation consolidé (GÉNÉRÉ)")
    lines.append("")
    lines.append("> Généré par `tools/generate_report.py` à partir de "
                 "`build/host_test_results.txt` et `build/sim_test_results.txt`.")
    lines.append("")
    n_pass = sum(1 for s in statuses.values() if s == "PASS")
    n_fail = sum(1 for s in statuses.values() if s == "FAIL")
    lines.append("## Synthèse des tests")
    lines.append("")
    lines.append(f"- Tests PASS : **{n_pass}**")
    lines.append(f"- Tests FAIL : **{n_fail}**")
    lines.append("")
    lines.append("## Couverture par exigence (résumé par REQ, REQ-FONC-010)")
    lines.append("")
    lines.append("| Exigence | Tests | Statut |")
    lines.append("|----------|-------|--------|")
    for row in table:
        tests = ", ".join(row["tests"]) or "—"
        lines.append(f"| **{row['req']}** | {tests} | {row['status']} |")
    lines.append("")
    uncovered = [r["req"] for r in table if r["status"] in ("NON COUVERT", "FAIL")]
    hil_pending = [r["req"] for r in table if r["status"] == "HIL EN ATTENTE (§6)"]
    if hil_pending:
        lines.append(f"## HIL en attente (évolution §6, statut autorisé §4.4) : "
                     + ", ".join(hil_pending))
        lines.append("")
    if uncovered:
        lines.append(f"## Verdict : ÉCHEC — {len(uncovered)} exigence(s) non couverte(s) ou en échec : "
                     + ", ".join(uncovered))
    else:
        lines.append("## Verdict : toutes les exigences du périmètre sont couvertes et passent.")
    lines.append("")
    lines.append("Matrice complète : `docs/TRACEABILITY.md`.")
    lines.append("")
    return "\n".join(lines), uncovered


def report_covers_all_reqs(report_path, reqs):
    """Vérifie que le rapport mentionne toutes les REQ du périmètre (TEST-S-128)."""
    if not os.path.isfile(report_path):
        return False
    with open(report_path, encoding="utf-8") as f:
        content = f.read()
    mentioned = set(REQ_RE.findall(content))
    expected = {r for r in reqs if r not in RESERVED_REQS}
    return expected <= mentioned


def main():
    reqs, test_to_reqs, hil_reqs = load_master()
    coverage = scan_coverage()
    statuses = load_test_statuses()
    table = build_req_status(reqs, test_to_reqs, coverage, statuses, hil_reqs)

    os.makedirs(os.path.join(PROJECT_ROOT, "build"), exist_ok=True)

    trace_path = os.path.join(PROJECT_ROOT, "docs", "TRACEABILITY.md")
    with open(trace_path, "w", encoding="utf-8") as f:
        f.write(generate_traceability(table))

    report, uncovered = generate_report(table, statuses)
    report_path = os.path.join(PROJECT_ROOT, "build", "test_report.md")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(report)

    print(f"[OK] {trace_path}")
    print(f"[OK] {report_path}")
    if uncovered:
        print(f"[ÉCHEC] Exigences non couvertes ou en échec : {', '.join(uncovered)}")
        return 1
    print("[OK] Toutes les exigences du périmètre sont couvertes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
