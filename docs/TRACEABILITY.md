# TRACEABILITY — Matrice de traçabilité (GÉNÉRÉ)

> **Généré automatiquement par `tools/generate_report.py`** — ne pas éditer à la main.
> Source des exigences : `docs/spec-master-motor_control.md` (SPEC-MASTER v1.0).
> Règle (spec §4.4) : toute REQ sans ligne = échec du build de validation.

| Exigence | Résumé | Tests | Fichiers référençant | Statut |
|----------|--------|-------|---------------------|--------|
| **REQ-FONC-001** | Une interface graphique unique (Qt) permet de contrôler indifféremment un moteur | TEST-S-120 | `tests/sim/run_sim_tests.py`, `tests/sim/scenarios.py` | PASS |
| **REQ-FONC-002** | Le backend HAL est sélectionné par `hal.backend` dans le YAML (fix du TODO v2) : | TEST-S-121 | `firmware/main/app_config.c`, `firmware/main/app_config.h`, `firmware/main/config_generated.h`, `firmware/main/main.c` (+7) | PASS |
| **REQ-FONC-003** | Le même binaire firmware tourne sur ESP32 réel et sous QEMU sans recompilation ( | — | `tools/generate_report.py` | HIL EN ATTENTE (§6) |
| **REQ-FONC-004** | Télémétrie temps réel : courants ia/ib, Id/Iq estimés, theta, vitesse, tensions  | TEST-H-207, TEST-S-122 | `firmware/main/foc_controller.c`, `firmware/main/foc_controller.h`, `firmware/main/motor_hal.h`, `shared/protocol.py` (+6) | PASS |
| **REQ-FONC-005** | L'interface permet de modifier à chaud tout paramètre classé "chaud" (§2.4), ave | TEST-S-107, TEST-S-123 | `firmware/main/app_config.h`, `shared/protocol.py`, `simulator/core/command_client.py`, `simulator/ui/config_panel.py` (+3) | PASS |
| **REQ-FONC-006** | Commandes de l'interface : ARM, DISARM, START (consigne Iq), STOP (rampe à zéro) | TEST-S-124 | `firmware/main/command_link.c`, `firmware/main/command_link.h`, `firmware/main/safety_manager.c`, `firmware/main/safety_manager.h` (+8) | PASS |
| **REQ-FONC-007** | L'interface affiche la machine à états en temps réel (état, dernière transition, | TEST-S-125 | `firmware/main/safety_manager.c`, `firmware/main/safety_manager.h`, `shared/protocol.py`, `simulator/ui/main_window.py` (+3) | PASS |
| **REQ-FONC-008** | Journalisation : chaque application de config (chaud ou démarrage) est journalis | TEST-S-126 | `firmware/main/safety_manager.c`, `simulator/core/config_journal.py`, `simulator/ui/config_panel.py`, `simulator/ui/main_window.py` (+2) | PASS |
| **REQ-FONC-009** | La physique du simulateur reste découplée de l'affichage (thread dédié, `physics | TEST-S-127 | `tests/sim/run_sim_tests.py`, `tests/sim/scenarios.py` | PASS |
| **REQ-FONC-010** | Les tests host s'exécutent par `make test` ; les scénarios simulation par `make  | TEST-S-128 | `tests/sim/run_sim_tests.py`, `tools/generate_report.py`, `tools/run_tests.sh` | RÉFÉRENCÉ (test à exécuter) |
| **REQ-FONC-011** |  | — | `tests/sim/scenarios.py`, `tools/generate_report.py` | RÉSERVÉ (§6) |
| **REQ-FONC-012** | La configuration **par défaut** produit une boucle fermée **stable en sim** : ap | TEST-S-129 | `simulator/core/config_loader.py`, `tests/sim/run_sim_tests.py`, `tests/sim/scenarios.py` | PASS |
| **REQ-SAFE-001** | L'état FAULT est verrouillant : toutes tensions de commande sont mises à zéro da | TEST-H-206, TEST-S-101, TEST-S-102 | `firmware/main/foc_controller.c`, `firmware/main/foc_controller.h`, `firmware/main/safety_manager.c`, `firmware/main/safety_manager.h` (+7) | PASS |
| **REQ-SAFE-002** | En cas de perte capteurs (timeout `recv_timeout_ms`), les tensions passent à zér | TEST-H-201, TEST-S-103 | `firmware/main/app_config.h`, `firmware/main/motor_hal.c`, `firmware/main/motor_hal.h`, `firmware/main/safety_manager.c` (+12) | PASS |
| **REQ-SAFE-003** | Limites absolues compilées, indépendantes de toute configuration : `ABS_IQ_REF_M | TEST-H-202, TEST-H-203, TEST-S-104 | `firmware/main/config_generated.h`, `firmware/main/config_validate.c`, `firmware/main/config_validate.h`, `firmware/main/foc_controller.c` (+16) | PASS |
| **REQ-SAFE-004** | Deadman : si aucune trame de commande valide (consigne ou heartbeat) n'est reçue | TEST-S-105, TEST-S-106 | `firmware/main/app_config.h`, `firmware/main/command_link.c`, `firmware/main/command_link.h`, `firmware/main/safety_manager.c` (+14) | PASS |
| **REQ-SAFE-005** | Toute configuration à chaud est validée AVANT application : schéma (types, clés) | TEST-H-204, TEST-S-107 | `firmware/main/app_config.h`, `firmware/main/command_link.h`, `firmware/main/config_generated.h`, `firmware/main/config_validate.c` (+22) | PASS |
| **REQ-SAFE-006** | Le passage IDLE→ARMED est refusé si la vitesse mesurée dépasse `arm_max_omega` ( | TEST-S-108 | `firmware/main/app_config.h`, `firmware/main/safety_manager.c`, `firmware/main/safety_manager.h`, `shared/config_params.py` (+9) | PASS |
| **REQ-SAFE-007** | L'offset électrique du capteur de position est un paramètre de configuration (`s | TEST-H-205, TEST-S-109 | `firmware/main/app_config.h`, `firmware/main/foc_controller.c`, `firmware/main/foc_controller.h`, `firmware/main/safety_manager.c` (+7) | PASS |
| **REQ-SAFE-008** | Overcurrent **logique** (détection par les courants mesurés, ne remplace pas une | TEST-S-110 | `firmware/main/app_config.h`, `firmware/main/motor_hal.h`, `firmware/main/safety_manager.c`, `firmware/main/safety_manager.h` (+7) | PASS |
| **REQ-SAFE-009** | Un watchdog de tâche (esp_task_wdt ou équivalent hôte) surveille la boucle FOC : | TEST-S-111 | `firmware/main/main.c`, `firmware/main/motor_hal.c`, `firmware/main/safety_manager.c`, `firmware/main/safety_manager.h` (+5) | PASS |
| **REQ-SAFE-010** | Séquence de démarrage stricte : init réseau/config → HAL → auto-test (clarke/par | TEST-H-206, TEST-S-112 | `firmware/main/foc_controller.c`, `firmware/main/foc_controller.h`, `firmware/main/main.c`, `firmware/main/safety_manager.c` (+6) | PASS |

Statuts : PASS = tous les tests mappés passent ; FAIL = au moins un échoue ; 
HIL EN ATTENTE = vérification par procédure HIL uniquement (évolution §6,
statut autorisé par §4.4 — jamais marquée PASS sur un moyen incapable de
l'observer, §4.0) ; RÉFÉRENCÉ = le code/les tests citent la REQ mais aucun
résultat enregistré ; NON COUVERT = aucune référence (échec de validation,
spec §4.4) ; RÉSERVÉ = numéro réservé pour une évolution (§6), hors périmètre v0.1.
