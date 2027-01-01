#!/bin/bash
# Lance QEMU avec le firmware pour les tests (utilisé par les scénarios sim
# et pour la vérification manuelle). Journal sur stdout.
# NOTE : pas de "exec" ici — idf.py est une fonction shell définie par
# idf_env.sh, et exec ne sait lancer que des programmes externes.
set -e
cd "$(dirname "$0")/.."
. tools/idf_env.sh
cd firmware
idf.py qemu --qemu-extra-args="-nic user,model=open_eth,hostfwd=udp:127.0.0.1:5000-:5000,hostfwd=udp:127.0.0.1:5002-:5002"
