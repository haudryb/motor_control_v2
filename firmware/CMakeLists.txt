# =============================================================================
# CMakeLists.txt — Projet ESP-IDF principal (firmware ESP32)
# =============================================================================
# Ce fichier est le point d'entrée du build ESP-IDF.
#
# Pour compiler le firmware :
#   cd firmware/
#   idf.py build
#
# Pour flasher sur un ESP32 réel :
#   idf.py -p /dev/ttyUSB0 flash
#
# Pour lancer sous QEMU :
#   ../tools/run_qemu.sh
# =============================================================================

cmake_minimum_required(VERSION 3.16)

# Ajouter foc_libs comme composant externe ESP-IDF
# (permet à ESP-IDF de trouver les headers et sources partagés)
list(APPEND EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/../foc_libs")

# Ajouter le répertoire shared pour le header protocol.h
list(APPEND EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/../shared")

include($ENV{IDF_PATH}/tools/cmake/project.cmake)
project(esp32-pmsm-foc)
