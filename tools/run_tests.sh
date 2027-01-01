#!/usr/bin/env bash
# =============================================================================
# run_tests.sh — Tests hôte Unity du firmware motor_control_v2 (spec §5.1 (d))
#
# Compile chaque tests/host/test_*.c avec Unity vendored (tests/host/unity/)
# et les modules C purs du firmware, exécute chaque binaire, agrège les
# résultats dans build/host_test_results.txt et sort en erreur (exit 1) si
# un test échoue (ou si un fichier de test compile avec des warnings).
#
# Usage : ./tools/run_tests.sh
# =============================================================================

set -e
cd "$(dirname "$0")/.."

CC=${CC:-gcc}
CFLAGS="-std=c99 -Wall -Wextra"
INCLUDES="-I foc_libs/include -I firmware/main -I shared -I tests/host -I tests/host/unity"
UNITY_SRC="tests/host/unity/unity.c"
# Modules C purs testés (PAS motor_hal.c / foc_controller.c / main.c : ESP-IDF)
COMMON_SRCS="foc_libs/src/foc_math.c foc_libs/src/foc_pi.c foc_libs/src/pmsm_sim.c \
firmware/main/app_config.c firmware/main/config_validate.c \
firmware/main/command_link.c firmware/main/safety_manager.c"

BUILD_DIR="build/host_tests"
RESULTS="build/host_test_results.txt"
mkdir -p "$BUILD_DIR"
: > "$RESULTS"

fail=0
total=0

echo "==============================================================="
echo " Tests hôte Unity — motor_control_v2 (spec §5.1 étape (d))"
echo "==============================================================="

for src in tests/host/test_*.c; do
    name=$(basename "$src" .c)
    bin="$BUILD_DIR/$name"
    build_log="$BUILD_DIR/$name.build.log"
    run_log="$BUILD_DIR/$name.run.log"
    total=$((total + 1))

    echo "--- $name : compilation"
    # env -u LD_LIBRARY_PATH : l'environnement de l'agent pollue parfois
    # LD_LIBRARY_PATH (erreurs GLIBCXX à la compilation).
    if ! env -u LD_LIBRARY_PATH "$CC" $CFLAGS $INCLUDES \
            "$src" $UNITY_SRC $COMMON_SRCS -lm -o "$bin" \
            > "$build_log" 2>&1; then
        echo "FAIL $name (compilation) — voir $build_log"
        echo "FAIL $name compilation echouee (voir $build_log)" >> "$RESULTS"
        fail=1
        continue
    fi

    # Exigence « -Wall -Wextra sans warning » sur les fichiers de test
    # ( Unity vendored peut émettre ses propres warnings, tolérés ).
    if grep -E "warning:" "$build_log" | grep -q "tests/host/test_"; then
        echo "FAIL $name (warnings dans le fichier de test) — voir $build_log"
        grep -E "warning:" "$build_log" | grep "tests/host/test_" || true
        echo "FAIL $name warnings de compilation (voir $build_log)" >> "$RESULTS"
        fail=1
        continue
    fi

    echo "--- $name : exécution"
    if "$bin" > "$run_log" 2>&1; then
        summary=$(grep -E "Tests [0-9]+ Failures [0-9]+ Ignored" "$run_log" | tail -1 | sed 's/^ *//;s/ *$//')
        verdict=$(tail -n 1 "$run_log" | sed 's/^ *//;s/ *$//')
        echo "PASS $name $summary $verdict" | tee -a "$RESULTS"
    else
        summary=$(grep -E "Tests [0-9]+ Failures [0-9]+ Ignored" "$run_log" | tail -1 | sed 's/^ *//;s/ *$//')
        echo "FAIL $name $summary (voir $run_log)" | tee -a "$RESULTS"
        sed 's/^/    /' "$run_log" | tail -25
        fail=1
    fi
done

echo "==============================================================="
echo " Résultats agrégés : $RESULTS"
cat "$RESULTS"
echo "==============================================================="

if [ "$fail" -ne 0 ]; then
    echo "ÉCHEC : au moins un test hôte a échoué ($total fichiers de test)."
    exit 1
fi
echo "SUCCÈS : tous les tests hôte passent ($total fichiers de test)."

# -----------------------------------------------------------------------------
# Rapport consolidé + matrice de traçabilité (REQ-FONC-010 / TEST-S-128,
# spec §4.4) : build/test_report.md + docs/TRACEABILITY.md. Toute REQ sans
# ligne = échec du build de validation → on propage le code de sortie.
# -----------------------------------------------------------------------------
echo "==============================================================="
echo " Rapport consolidé + TRACEABILITY.md (spec §4.4)"
echo "==============================================================="
if ! env -u LD_LIBRARY_PATH python3 tools/generate_report.py; then
    echo "ÉCHEC : rapport de validation incomplet (REQ non couverte ou en échec)."
    exit 1
fi
exit 0
