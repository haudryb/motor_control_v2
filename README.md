# motor_control v2 — Simulation FOC pour moteur PMSM sur ESP32

Simulation et contrôle vectoriel (FOC) d'un moteur synchrone à aimants permanents (PMSM) avec un firmware ESP32 tournant sous QEMU et un simulateur graphique Python.

## Vue d'ensemble

```
┌─────────────────────────────────────────────────────────────────┐
│                    Interface tout-en-un (Python/Qt)              │
│  ┌─────────────┐  ┌──────────────┐  ┌────────────────────────┐ │
│  │ Vue moteur  │  │ Télémétrie   │  │ Commandes              │ │
│  │ 2D (24 FPS) │  │ temps réel   │  │ Start/Stop/Iq/QEMU     │ │
│  └─────────────┘  └──────────────┘  └────────────────────────┘ │
│  ┌──────────────────────────────────────────────────────────┐ │
│  │ Console (logs QEMU + système)                            │ │
│  └──────────────────────────────────────────────────────────┘ │
└──────────────────────────┬──────────────────────────────────────┘
                           │ UDP
              sensors (16o) │ voltages (12o)
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│                    QEMU (émulation ESP32)                        │
│  ┌──────────────────────────────────────────────────────────┐ │
│  │ Firmware ESP-IDF                                          │ │
│  │  ┌────────────┐  ┌─────────────┐  ┌──────────────────┐  │ │
│  │  │ main.c     │  │ FOC         │  │ HAL              │  │ │
│  │  │ (init +    │→ │ Controller  │→ │ (UDP/Real)       │  │ │
│  │  │  tâches)   │  │ (Clarke/Park│  │                  │  │ │
│  │  └────────────┘  │  + PI)      │  └──────────────────┘  │ │
│  │                  └─────────────┘           │              │ │
│  │                         │                  │              │ │
│  │                  ┌──────┴──────┐          │              │ │
│  │                  │  foc_libs   │          │              │ │
│  │                  │ (maths C)   │          │              │ │
│  │                  └─────────────┘          │              │ │
│  └───────────────────────────────────────────┼──────────────┘ │
└──────────────────────────────────────────────┼─────────────────┘
                                               │
                                               ▼
                                    ┌──────────────────┐
                                    │  Modèle moteur   │
                                    │  PMSM (C/.so)    │
                                    │  appelé via      │
                                    │  ctypesPython)  │
                                    └──────────────────┘
```

## Structure du projet

```
motor_control_v2/
├── config/
│   └── default.yaml          # Configuration centralisée (SOURCE UNIQUE)
├── shared/
│   ├── protocol.py           # Définition du protocole UDP (source unique)
│   ├── protocol.h            # Généré automatiquement depuis protocol.py
│   └── CMakeLists.txt        # Composant ESP-IDF pour le header
├── foc_libs/                 # Mathématiques FOC partagées (C)
│   ├── include/
│   │   ├── foc_math.h        # Transformées de Clarke/Park
│   │   ├── foc_pi.h          # Régulateur PI avec anti-windup
│   │   └── pmsm_sim.h        # Modèle physique du moteur
│   ├── src/
│   └── CMakeLists.txt        # Composant ESP-IDF
├── firmware/                 # Firmware ESP32 (ESP-IDF)
│   ├── main/
│   │   ├── main.c            # Point d'entrée, init, tâches FreeRTOS
│   │   ├── motor_hal.h/c     # HAL commutable (UDP / Real)
│   │   ├── foc_controller.h/c # Boucle de contrôle FOC
│   │   ├── config_generated.h # Généré depuis default.yaml
│   │   └── CMakeLists.txt
│   └── CMakeLists.txt
├── simulator/                # Simulateur Python (PyQt6)
│   ├── core/
│   │   ├── config_loader.py  # Chargement de default.yaml
│   │   ├── motor_model.py    # Wrapper ctypes pour le modèle C
│   │   ├── udp_link.py       # Communication UDP encapsulée
│   │   ├── physics_engine.py # Boucle physique découplée (thread dédié)
│   │   └── qemu_manager.py   # Contrôle du processus QEMU
│   ├── ui/
│   │   ├── main_window.py    # Fenêtre principale tout-en-un
│   │   ├── motor_view.py     # Vue 2D du moteur (24 FPS max)
│   │   ├── telemetry_panel.py # Affichage temps réel
│   │   └── control_panel.py  # Boutons et consignes
│   ├── app.py                # Point d'entrée unique
│   └── CMakeLists.txt        # Build de la .so C
├── tools/
│   ├── build_all.sh          # Build unifié
│   ├── idf_env.sh            # Charge l'environnement ESP-IDF (EIM/classique)
│   ├── run_qemu.sh           # Lance QEMU (via idf.py qemu)
│   ├── run_sim.sh            # Lance le simulateur
│   ├── udp_probe.py          # Sonde UDP de diagnostic
│   └── generate_config.sh    # Régénère les headers C
├── tests/
├── docs/
├── start.sh                  # LANCE TOUT : build + QEMU + interface
├── Makefile                  # Raccourcis make
└── README.md
```

## Démarrage rapide

### Lancement (une seule commande)

```bash
./start.sh
```

C'est tout. Le script enchaîne automatiquement :
1. la compilation (simulateur + firmware, incrémentale si déjà compilé) ;
2. le lancement de QEMU avec le firmware ESP32 (arrière-plan, journal dans `qemu.log`) ;
3. l'ouverture de l'interface de simulation — la simulation physique démarre toute seule.

Pour **tout arrêter** : fermer la fenêtre de l'interface (QEMU est arrêté
automatiquement), ou Ctrl+C dans le terminal.

Variantes : `./start.sh --no-build` saute la compilation (si rien n'a changé),
`make start` fait la même chose.

### Prérequis

- Python 3 avec PyQt6, pyqtgraph, numpy, pyyaml
  (`pip install PyQt6 pyqtgraph numpy pyyaml`)
- ESP-IDF (installation EIM ou classique) — QEMU pour ESP32 fait partie des
  outils ESP-IDF, rien à installer à part

### Compilation manuelle (optionnel)

```bash
# Tout compiler (simulateur + firmware)
make build

# Ou uniquement le simulateur (si pas d'ESP-IDF)
make build-sim
```

## Configuration

Tous les paramètres sont dans **`config/default.yaml`** :

| Section | Description |
|---------|-------------|
| `network` | Ports UDP, IP QEMU, timeouts |
| `motor` | Paramètres physiques (R, L, Φm, p, J, B) |
| `control` | Gains PI, périodes, consignes Id/Iq |
| `simulation` | Pas de temps, substeps, FPS d'affichage |
| `hal` | Backend matériel (`udp` ou `real`) |
| `qemu` | Options de lancement QEMU |

Après modification, régénérez les headers C :

```bash
make generate
# ou
./tools/generate_config.sh
```

## Architecture technique

### Découplage physique / affichage

- **Physique** : thread dédié à haute fréquence (10 kHz avec `physics_dt=100µs`)
- **Affichage** : QTimer à 24 FPS max (limite perceptible par l'œil humain)
- **Communication** : buffer thread-safe entre les deux

### Protocole UDP

Défini une seule fois dans `shared/protocol.py`, généré en C dans `shared/protocol.h` :

| Trame | Direction | Taille | Contenu |
|-------|-----------|--------|---------|
| `SensorFrame` | Sim → ESP32 | 16 octets | `ia, ib, ic, theta_m` (4 floats) |
| `VoltageFrame` | ESP32 → Sim | 12 octets | `va, vb, vc` (3 floats) |

### HAL commutable

Le firmware supporte plusieurs backends matériels :

| Backend | Description | État |
|---------|-------------|------|
| `HAL_BACKEND_UDP` | Communication UDP avec simulateur | Implémenté |
| `HAL_BACKEND_REAL` | GPIO/ADC/PWM pour hardware réel | Standby (non implémenté) |

Pour implémenter le backend réel, créer `motor_hal_real.c` et décommenter la section dans `motor_hal.c`.

## Commandes Make

| Commande | Description |
|----------|-------------|
| `make start` | Compile puis lance tout (QEMU + interface) — recommandé |
| `make build` | Compile tout (sim + firmware) |
| `make build-sim` | Compile uniquement le simulateur |
| `make run` | Lance l'interface graphique |
| `make qemu` | Lance QEMU manuellement |
| `make generate` | Régénère les headers C |
| `make clean` | Nettoie les builds |
| `make help` | Affiche l'aide |

## Différences avec la v1

| Aspect | v1 (spaghetti) | v2 (refactorisé) |
|--------|---------------|-------------------|
| Configuration | Dispersée dans le code | Centralisée dans `default.yaml` |
| Protocole | Dupliqué C/Python | Source unique + génération |
| Point d'entrée | 3 lancements manuels | Interface tout-en-un |
| Physique/Affichage | Couplés (60 FPS) | Découplés (10 kHz / 24 FPS) |
| HAL | Codé en dur UDP | Commutable (UDP/Real) |
| Build | Manuel, étape par étape | `make build` |
| Documentation | Minimale | Docstrings générueuses |

## License

Ce projet est fourni à des fins éducatives.
