# motor_control v2 — v0.1 : contrôle FOC sécurisé d'un PMSM sur ESP32 (QEMU + simulateur)

Contrôle vectoriel (FOC) d'un moteur synchrone à aimants permanents (PMSM, direct drive type lave-linge, ~300 W) : firmware ESP32 (ESP-IDF) tournant sous QEMU, simulateur physique Python (PyQt6 + modèle C/ctypes), interface graphique unique, configuration à chaud validée, et exigences de sécurité traçables (REQ-XXX → tests automatisés).

**Périmètre v0.1** (spec `docs/spec-master-motor_control.md`) : QEMU + simulateur uniquement. Le matériel réel (backend REAL, onduleur, performance temps réel, procédures HIL) est hors périmètre — évolutions §6 de la spec.

## Vue d'ensemble

```
┌─────────────────────────────────────────────────────────────────┐
│                    Interface unique (Python/Qt)                  │
│  Vue moteur 2D │ Télémétrie │ Commandes moteur │ État machine    │
│  (24 FPS)      │ temps réel │ ARM/DISARM/      │ (état, cause    │
│                │ + export   │ START/STOP/ACK   │  FAULT) +       │
│                │ CSV        │ + config à chaud │ panneau config  │
└──────────────────────────┬──────────────────────────────────────┘
                           │ UDP
        capteurs 16 o      │      commandes 10 o (port 5002)
        (port 5000)        │      tensions 12 o / statut 48 o /
                           │      config 24 o (port 5001)
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│                    QEMU (émulation ESP32)                        │
│  ┌──────────────────────────────────────────────────────────┐ │
│  │ Firmware ESP-IDF                                          │ │
│  │  main.c (init + tâches) → foc_controller.c (boucle FOC)   │ │
│  │       │                    │                              │ │
│  │       │            safety_manager.c                       │ │
│  │       │            (machine à états, limites absolues,    │ │
│  │       │             deadman, watchdog, overcurrent)       │ │
│  │       │                    │                              │ │
│  │       │            command_link.c (réception CommandFrame)│ │
│  │       ▼                    ▼                              │ │
│  │  motor_hal.c (dispatcher de backends : UDP implémenté,    │ │
│  │  REAL en stub — évolution §6)                             │ │
│  │       │                                                   │ │
│  │       ▼                                                   │ │
│  │  foc_libs/ (maths C pures : Clarke/Park, PI anti-windup,  │ │
│  │  modèle PMSM — compilables hôte et cible)                 │ │
│  └──────────────────────────────────────────────────────────┘ │
└──────────────────────────┬──────────────────────────────────────┘
                           │
                           ▼
                ┌────────────────────┐
                │  Modèle moteur      │
                │  PMSM (C/.so)       │
                │  via ctypes         │
                └────────────────────┘
```

## Démarrage rapide

### Lancement (une seule commande)

```bash
./start.sh
```

Le script enchaîne : compilation (simulateur + firmware) → lancement de QEMU
(journal `qemu.log`) → ouverture de l'interface (la physique démarre seule).
Pour **tout arrêter** : fermer la fenêtre (QEMU est arrêté automatiquement).
Variantes : `./start.sh --no-build`, `make start`.

### Prérequis

- Python 3 avec PyQt6, pyqtgraph, numpy, pyyaml
  (`pip install PyQt6 pyqtgraph numpy pyyaml`)
- ESP-IDF v6.x (installation EIM ou classique) — QEMU xtensa inclus

### Commandes Make

| Commande | Description |
|----------|-------------|
| `make start` | Compile puis lance tout (QEMU + interface) — recommandé |
| `make build` | Compile tout (sim + firmware) |
| `make build-sim` | Compile uniquement le simulateur |
| `make run` / `make qemu` | Lance l'interface / QEMU seul |
| `make test` | Tests hôte Unity (C pur) + rapport de validation |
| `make test-sim` | Scénarios simulation contre le firmware réel sous QEMU + rapport consolidé |
| `make generate` | Régénère les headers C depuis `config/default.yaml` |
| `make clean` | Nettoie les builds |

## Tests et traçabilité (REQ-FONC-010)

Chaque exigence REQ-XXX de la spec est couverte par au moins un test
automatisé (règle d'or §0 de la spec) :

- **`make test`** — tests hôte Unity (C pur, environnement HOST §4.0) :
  maths FOC, PI anti-windup, clamps absolus, validation de config, machine à
  états, protocole/CRC. Résultats : `build/host_test_results.txt`.
- **`make test-sim`** — scénarios de bout en bout contre le firmware réel
  sous QEMU (environnement SIM §4.0) : fail-safes capteurs, deadman, config
  invalide, surintensité, watchdog, stabilité de la boucle, etc. Les deadlines
  sont vérifiées **en itérations FOC** (horloge virtuelle exacte), jamais en
  ms mesurés au mur. Résultats : `build/sim_test_results.txt`.
- **Rapport consolidé** : `build/test_report.md` + matrice
  `docs/TRACEABILITY.md`, générés par `tools/generate_report.py` (appelé par
  `make test` et `make test-sim`). **Toute REQ sans ligne = échec de validation**
  (spec §4.4). Statuts : PASS / FAIL / HIL EN ATTENTE (§6) / RÉSERVÉ (§6).

Les IDs REQ-XXX / TEST-XXX apparaissent littéralement dans le code
(commentaires et noms de tests) pour permettre le grep de traçabilité (§5.3).

## Structure du projet

```
motor_control_v2/
├── config/default.yaml          # Configuration centralisée (SOURCE UNIQUE),
│                                #   classification chaud/froid §2.4
├── shared/
│   ├── protocol.py              # Protocole UDP (source unique) → protocol.h
│   ├── protocol.h               # Généré (tracké)
│   ├── config_params.py         # Table des paramètres §2.4 (source unique)
│   └── config_params.h          # Généré
├── foc_libs/                    # Maths C pures (Clarke/Park, PI, PMSM)
├── firmware/main/
│   ├── main.c                   # Init + tâches (FOC core 1, watchdog core 0)
│   ├── foc_controller.c         # Boucle FOC (lecture capteurs drain non
│   │                            #   bloquant, estimation vitesse, PI)
│   ├── safety_manager.c         # Machine à états, limites absolues,
│   │                            #   deadman, watchdog, overcurrent, dérive
│   ├── command_link.c           # Décodage CommandFrame (CRC16) + file
│   ├── motor_hal.c              # Dispatcher de backends (UDP implémenté)
│   ├── app_config.c / config_validate.c  # Config + validation bornes
│   ├── safety_limits.h          # Limites absolues COMPILÉES (REQ-SAFE-003)
│   └── config_generated.h       # Généré depuis default.yaml (tracké)
├── simulator/
│   ├── core/  config_loader.py, config_validator.py, motor_model.py,
│   │         physics_engine.py, udp_link.py, qemu_manager.py,
│   │         command_client.py, config_journal.py, telemetry_logger.py
│   ├── ui/    main_window.py, motor_view.py, telemetry_panel.py,
│   │         control_panel.py, state_panel.py, config_panel.py
│   └── app.py
├── tests/
│   ├── host/                    # Tests Unity C pur (+ unity vendored)
│   └── sim/                     # Scénarios QEMU (harness.py, scenarios.py,
│   │                            #   run_sim_tests.py, motor_model headless)
├── tools/                       # build_all.sh, run_qemu.sh, run_sim.sh,
│                                #   run_tests.sh, run_sim_tests.sh,
│                                #   generate_report.py, generate_config.sh,
│                                #   idf_env.sh, udp_probe.py, smoke_test.py
├── docs/                        # spec-master, CDC, SFD, SDD, SVP,
│                                #   TRACEABILITY.md (généré)
├── start.sh, Makefile, .gitignore, LICENSE (MIT)
```

## Configuration

Tous les paramètres sont dans **`config/default.yaml`** (source unique) :
`network`, `motor`, `control` (gains PI, périodes, sécurité), `simulation`,
`hal`, `qemu`. Après modification : `make generate`.

- **Classification chaud/froid** (spec §2.4) : les paramètres « chauds "
  (gains PI, consignes, `stop_ramp_ms`, `sensor_offset_elec`, paramètres sim)
  sont modifiables **à chaud** depuis l'interface, avec validation AVANT
  application et application **atomique** (REQ-SAFE-005) ; un paramètre
  « froid » modifié à chaud est rejeté avec « paramètre froid, redémarrage
  requis ».
- **Limites absolues** (REQ-SAFE-003) : `ABS_IQ_REF_MAX` (2 A),
  `ABS_OMEGA_MAX` (314 rad/s), `ABS_VMAX` (24 V) sont **compilées** dans
  `firmware/main/safety_limits.h` — jamais lisibles ni contournables par le
  YAML.
- **Journal de config** (REQ-FONC-008) : chaque application est journalisée
  (horodatage, auteur, valeurs AVANT/APRÈS) dans `config_journal.log`.

## Protocole UDP (source unique : `shared/protocol.py` → `protocol.h`)

| Trame | Direction | Taille | Contenu |
|-------|-----------|--------|---------|
| `SensorFrame` | Sim → ESP32 (port 5000) | 16 o | `ia, ib, ic, theta_m` |
| `CommandFrame` | Interface → ESP32 (port 5002) | 10 o | cmd, param_id, value, seq, **CRC16** |
| `VoltageFrame` | ESP32 → Sim (port 5001) | 12 o | `va, vb, vc` |
| `StatusFrame` | ESP32 → Sim (port 5001) | 48 o | état machine, cause FAULT, Id/Iq, omega, tensions, compteurs, config_rev |
| `ConfigApplyResult` | ESP32 → Sim (port 5001) | 24 o | succès ou liste détaillée des rejets |

Commandes : ARM, DISARM, SET_IQ, STOP, ACK, HEARTBEAT (deadman), SET_CONFIG +
CONFIG_COMMIT (batch atomique), TEST_HANG (hook de test compilé seulement si
`CONFIG_MC_TEST_HOOKS`, pour TEST-S-111).

## Sécurité (machine à états, spec §2.1)

`SELF_TEST → IDLE → ARMED → RUNNING`, `FAULT` verrouillant depuis tout état,
retour en IDLE par **ACK manuel uniquement** (si la cause a disparu).

| Exigence | Mécanisme |
|----------|-----------|
| REQ-SAFE-001 | FAULT verrouillant, tensions à zéro ≤ 10 ms, ACK manuel |
| REQ-SAFE-002 | Perte capteurs : 0 V à l'itération suivante, FAULT si > `sensor_loss_fault_ms` |
| REQ-SAFE-003 | Limites absolues compilées, clamps inconditionnels |
| REQ-SAFE-004 | Deadman : silence commande > `deadman_timeout_ms` → rampe à zéro → IDLE |
| REQ-SAFE-005 | Config à chaud validée avant application, atomique |
| REQ-SAFE-006 | ARM refusé si omega > `arm_max_omega` |
| REQ-SAFE-007 | Alerte dérive d'angle (offset capteur) |
| REQ-SAFE-008 | Surintensité **logique** > `overcurrent_a` → coupure + FAULT |
| REQ-SAFE-009 | Watchdog de la boucle FOC (tâche dédiée core 0) → coupure + FAULT |
| REQ-SAFE-010 | Séquence de démarrage stricte, aucune tension hors ARMED/RUNNING |

Placement temps réel (décision documentée, spec §3.2) : safety manager
séquentiel dans la tâche FOC (core 1) ; watchdog dans une tâche dédiée
core 0 ; réception commandes non bloquante (drain à chaque itération) ;
lecture capteurs **non bloquante** (drain de file en gardant la trame la plus
récente, perte déclarée après `recv_timeout_ms` de silence).

## Documentation

- `docs/spec-master-motor_control.md` — SPEC-MASTER (CDC + spec + plan de validation, source des REQ figées)
- `docs/CDC.md`, `SFD.md`, `SDD.md`, `SVP.md` — retranscription par domaine
- `docs/TRACEABILITY.md` — matrice REQ → tests → statut (**générée**, ne pas éditer)

## Évolutions futures (hors périmètre v0.1, spec §6)

Backend REAL (`motor_hal_real.c` : ADC, PWM triphasée, capteur), onduleur et
protections matérielles, étalonnage capteur réel, procédures HIL, et
REQ-FONC-011 (réservé) : performance d'asservissement à ≥ 1 kHz sur cible
réelle. À noter : sous QEMU/UDP, une boucle FOC à 100 Hz ne peut pas tenir
l'alignement du repère dq au-delà de ~10 Hz électrique (rotation > 30° par
itération) — c'est précisément le domaine de REQ-FONC-011.

## Licence

MIT — voir `LICENSE`.
