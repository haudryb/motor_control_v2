#!/bin/bash
# Arrête proprement l'instance QEMU de CE projet (lancée par run_qemu_test.sh
# ou start.sh). Utilise le motif de l'image flash dédiée pour ne toucher
# que le QEMU de ce projet.
PATTERN='qemu-system-xtensa.*qemu_flash\.bin'
pkill -TERM -f "$PATTERN" 2>/dev/null
pkill -TERM -f 'run_qemu_test\.sh' 2>/dev/null
pkill -TERM -f 'run_qemu\.sh' 2>/dev/null
exit 0
