# SPEC-MASTER — motor_control v3

> **Document d'entrée unique pour l'agent de génération de code.**
> Projet : contrôle FOC d'un moteur PMSM (direct drive type lave-linge LG, ~300 W) sur ESP32, avec simulation QEMU, interface Python unique, configuration à chaud, et exigences de sécurité traçables.
> **Périmètre de cette spécification : QEMU + simulateur uniquement.** Tout ce qui touche au matériel réel (backend REAL, onduleur, performance temps réel, procédures HIL) est hors périmètre et listé en §6 « Évolutions futures ». Cette version de la spec ne contient que des exigences que HOST/SIM peuvent prouver ou faire échouer.
> Ce fichier constitue le CDC, la spec fonctionnelle, la spec technique et le plan de validation du périmètre QEMU+simu. Les numéros d'exigences (REQ-xxx) sont **figés** : l'agent doit les reprendre tels quels dans le code (commentaires, noms de tests) et dans la matrice de traçabilité.

---

## 0. Règles de lecture pour l'agent

1. Toute exigence REQ-XXX doit être **vérifiable** : au moins un test automatisé référencé, ou une procédure HIL documentée pour les exigences matérielles.
2. Règle d'or : **aucune exigence sans test**. Si un test est impossible, l'exigence doit être marquée `HIL` et couverte par une procédure.
3. Les limites absolues de sécurité (REQ-SAFE-003) sont **supérieures** à la configuration : elles s'appliquent même si le fichier YAML demande autre chose.
4. L'architecture existante de la v2 (voir §3) est **imposée**. L'agent complète, il ne réinvente pas.
5. En cas de contradiction entre documents, l'ordre de priorité est : sécurité (REQ-SAFE) > fonctionnel (REQ-FONC) > technique (SDD).

---

# 1. CAHIER DES CHARGES

## 1.1 Contexte

Le projet v2 a démontré la faisabilité : firmware ESP32 FOC (ESP-IDF), exécution sous QEMU via Ethernet OpenEth/UDP, simulateur physique Python (PyQt6, modèle PMSM en C/ctypes), interface unique `start.sh`. La v3 industrialise cette base : sécurité formelle, configuration à chaud, tests couvrant chaque exigence, et support d'un moteur réel.

**Acteurs** : le propriétaire du projet (spécification, validation), l'agent de génération de code (implémentation), le moteur réel (300 W, couple élevé, potentiellement dangereux si emballement).

**Motivation sécurité** : le projet passera un jour sur un moteur puissant. Ce dossier doit prouver que les risques ont été identifiés, exigés par spécification, et vérifiés par des tests, y compris si le contrôle du code est perdu en cours de route.

## 1.2 Périmètre

**Roadmap figée** :
- **Cette spec (v0.1) = QEMU + simulateur** : machine à états, sécurité, protocole de commande, config à chaud, tests host + sim, interface complète. Toutes les exigences ci-dessous sont prouvables par HOST ou SIM.
- **Évolutions futures (hors spec, §6)** : cible ESP32 réelle, onduleur, montée en fréquence FOC et performance d'asservissement, étalonnage capteur réel, procédures HIL. Elles ne sont pas spécifiées ici et feront l'objet de versions ultérieures du SPEC-MASTER. La raison est documentée : l'analyse v2 a montré que la performance exige ~1 kHz de boucle (τ électrique = 7,1 ms), ce que ni QEMU ni une liaison UDP ne peuvent garantir ; ces exigences n'ont pas aujourd'hui de moyen de test capable de les faire échouer.

**Dans le périmètre v0.1** :
- Firmware ESP32 (ESP-IDF) : boucle FOC, machine à états de sécurité, backends HAL (UDP-simulateur, REAL-hardware)
- Simulateur QEMU : même firmware, zéro modification
- Simulateur Python : physique + interface graphique unique (Qt)
- Configuration centralisée `config/default.yaml`, avec classification chaud/froid et validation
- Tests automatisés (host C/Unity, scénarios simulation) + procédures HIL documentées

**Hors périmètre** (documenté en hypothèses, voir §1.5) :
- Conception matérielle de l'onduleur et de ses protections (deux options documentées)
- Conformité normative (CE, IEC 61508) : rigueur "maison traçable" uniquement

## 1.3 Contraintes

- ESP32 classique (dual core), ESP-IDF v6.x, QEMU `qemu-system-xtensa` avec OpenEth
- Python 3, PyQt6/pyqtgraph/numpy/pyyaml
- Le firmware doit rester compilable et testable côté hôte pour `foc_libs` (C pur sans dépendance ESP-IDF)
- Une seule commande (`./start.sh` ou `make start`) doit démarrer l'ensemble

## 1.4 Analyse de risques (FMEA simplifiée)

Gravité : C = Critique (blessure/dégât matériel), M = Majeur, m = mineur.

| # | Risque | Cause possible | Effet | Grav. | Parade (REQ) |
|---|--------|----------------|-------|-------|--------------|
| R1 | Emballement moteur | Iq ou vitesse demandée hors bornes, config erronée appliquée à chaud | Rupture mécanique, projection | C | REQ-SAFE-003, REQ-SAFE-005 |
| R2 | Perte capteurs pendant rotation | Timeout UDP, ADC débranché, capteur HS | Couple non contrôlé | C | REQ-SAFE-002, REQ-SAFE-001 |
| R3 | Config invalide ou absurde à chaud | YAML corrompu, borne absurde (Ki négatif), application partielle | Instabilité, emballement | C | REQ-SAFE-005 |
| R4 | Mauvais calage du capteur de position | Offset d'angle faux entre capteur et rotor électrique | Couple inverse, surintensité | C | REQ-SAFE-007 |
| R5 | Perte de la liaison interface↔ESP32 moteur en marche | Coupure réseau/WiFi/USB pendant RUNNING | Commande impossible à distance | M | REQ-SAFE-004 |
| R6 | Moteur déjà en rotation au démarrage | Rotation résiduelle / entraînement externe | Surintensité, couple brutal | M | REQ-SAFE-006 |
| R7 | Surintensité sur moteur réel | Court-circuit, défaut onduleur, bug PWM | Échauffement, feu | C | REQ-SAFE-008 |
| R8 | Gel de la boucle FOC | Deadlock, exception, tâche bloquée | Tensions figées non nulles | C | REQ-SAFE-009 |
| R9 | Démarrage intempestif | Tensions non nulles avant validation | Couple au moment de l'alimentation | M | REQ-SAFE-010 |
| R10 | Config non traçable lors d'un incident | Impossible de savoir quelle config tournait | Analyse d'incident impossible | m | REQ-FONC-008 |

## 1.5 Hypothèses sur le matériel (hors périmètre)

Le moteur réel, son onduleur et ses protections matérielles sont **hors périmètre de cette spec** (évolution future, §6). Tant qu'ils ne sont pas spécifiés, le firmware se limite à la détection **logique** de surintensité sur les courants mesurés (REQ-SAFE-008), sans prétendre remplacer une protection matérielle. Les protections physiques (fusible, coupure bus, overcurrent matériel) seront exigées par la version future du SPEC-MASTER qui couvrira le hardware.

## 1.6 Exigences de sécurité (figées)

| ID | Exigence | Vérification |
|----|----------|--------------|
| REQ-SAFE-001 | L'état FAULT est verrouillant : toutes tensions de commande sont mises à zéro dans les 10 ms suivant la détection, et aucune sortie non nulle n'est possible sans acquittement manuel explicite (commande ACK depuis l'interface). | TEST-S-101, TEST-S-102 |
| REQ-SAFE-002 | En cas de perte capteurs (timeout `recv_timeout_ms`), les tensions passent à zéro immédiatement à l'itération suivante (≤ 1 période FOC). Si la perte persiste au-delà de `sensor_loss_fault_ms` (défaut 100 ms), passage en FAULT. | TEST-H-201, TEST-S-103 |
| REQ-SAFE-003 | Limites absolues compilées, indépendantes de toute configuration : `ABS_IQ_REF_MAX` (défaut 2 A), `ABS_OMEGA_MAX` (défaut 314 rad/s), `ABS_VMAX` (défaut 24 V). Toute consigne ou sortie est clampée par ces bornes quoi que dise le YAML. | TEST-H-202, TEST-H-203, TEST-S-104 |
| REQ-SAFE-004 | Deadman : si aucune trame de commande valide (consigne ou heartbeat) n'est reçue de l'interface pendant `deadman_timeout_ms` (défaut 500 ms, fonctionnalités ON par défaut, paramètre froid), le firmware annule la consigne de couple (rampe à zéro en `stop_ramp_ms`, défaut 50 ms) puis passe en IDLE. Si la liaison revient, le moteur ne repart pas sans nouvelle commande ARM+RUN. | TEST-S-105, TEST-S-106 |
| REQ-SAFE-005 | Toute configuration à chaud est validée AVANT application : schéma (types, clés), bornes min/max par paramètre (§2.4), cohérence (par ex. période sim < timeout < période FOC). Application **atomique** : si une seule valeur est invalide, rien n'est appliqué et un rapport d'erreur détaillé est renvoyé à l'interface. | TEST-H-204, TEST-S-107 |
| REQ-SAFE-006 | Le passage IDLE→ARMED est refusé si la vitesse mesurée dépasse `arm_max_omega` (défaut 5 rad/s). Message d'erreur explicite. | TEST-S-108 |
| REQ-SAFE-007 | L'offset électrique du capteur de position est un paramètre de configuration (`sensor_offset_elec`, chaud). Le firmware journalise une alerte si l'erreur d'angle estimée (via Id mesuré non nul à consigne Id=0 en régime établi) dépasse `angle_drift_warn_rad` (défaut 0.3 rad). L'étalonnage sur capteur réel est une évolution (§6). | TEST-H-205, TEST-S-109 |
| REQ-SAFE-008 | Overcurrent **logique** (détection par les courants mesurés, ne remplace pas une protection matérielle) : si un courant dépasse `overcurrent_a` (défaut 4 A), coupure immédiate + FAULT. | TEST-S-110 |
| REQ-SAFE-009 | Un watchdog de tâche (esp_task_wdt ou équivalent hôte) surveille la boucle FOC : si la boucle ne s'exécute pas pendant 2 périodes consécutives, coupure des tensions et FAULT. | TEST-S-111 |
| REQ-SAFE-010 | Séquence de démarrage stricte : init réseau/config → HAL → auto-test (clarke/park connus, PI bornés) → IDLE. Aucune écriture de tension possible hors des états ARMED/RUNNING. | TEST-H-206, TEST-S-112 |

**Supprimée de cette version** : REQ-FONC-011 (performance d'asservissement) — déplacée en §6 évolutions, faute de moyen de test QEMU+simu capable de la faire échouer. Son numéro reste réservé pour ne pas casser la traçabilité future.

---

# 2. SPÉCIFICATION FONCTIONNELLE

## 2.1 Machine à états du contrôleur

```mermaid
stateDiagram-v2
    [*] --> SELF_TEST
    SELF_TEST --> IDLE : auto-test OK
    SELF_TEST --> FAULT : échec auto-test
    IDLE --> ARMED : ARM (si omega < arm_max_omega)
    ARMED --> RUNNING : consigne Iq non nulle
    RUNNING --> IDLE : consigne nulle ou STOP
    ARMED --> IDLE : DISARM
    IDLE --> FAULT : défaut
    ARMED --> FAULT : défaut
    RUNNING --> FAULT : défaut
    FAULT --> IDLE : ACK manuel uniquement
```

Règles :
- Transition vers FAULT : depuis tout état, sur tout défaut REQ-SAFE-002/004/008/009.
- ACK n'est accepté que si la cause du défaut a disparu.
- L'état complet (état courant, cause du dernier FAULT, compteurs) est exposé en télémétrie.

## 2.2 Exigences fonctionnelles (figées)

| ID | Exigence | Vérification |
|----|----------|--------------|
| REQ-FONC-001 | Une interface graphique unique (Qt) permet de contrôler indifféremment un moteur réel ou simulé : mêmes boutons, mêmes courbes, même protocole. Le choix sim/réel est une propriété du backend actif, pas de l'interface. | TEST-S-120 |
| REQ-FONC-002 | Le backend HAL est sélectionné par `hal.backend` dans le YAML (fix du TODO v2) : `udp` ou `real`. Un backend inconnu provoque un échec propre au démarrage avec message explicite. | TEST-S-121 |
| REQ-FONC-003 | Le même binaire firmware tourne sur ESP32 réel et sous QEMU sans recompilation (réseau OpenEth + redirection UDP). | HIL-302 |
| REQ-FONC-004 | Télémétrie temps réel : courants ia/ib, Id/Iq estimés, theta, vitesse, tensions appliquées, état machine, compteurs d'erreurs — affichés ≥ 20 Hz, historisés par l'interface (export CSV). | TEST-S-122 |
| REQ-FONC-005 | L'interface permet de modifier à chaud tout paramètre classé "chaud" (§2.4), avec retour visuel : appliqué (valeur effective) ou rejeté (liste des rejets avec raisons). | TEST-S-107, TEST-S-123 |
| REQ-FONC-006 | Commandes de l'interface : ARM, DISARM, START (consigne Iq), STOP (rampe à zéro), ACK FAULT, ajustement Iq en temps réel (clampé par REQ-SAFE-003). | TEST-S-124 |
| REQ-FONC-007 | L'interface affiche la machine à états en temps réel (état, dernière transition, cause de FAULT). | TEST-S-125 |
| REQ-FONC-008 | Journalisation : chaque application de config (chaud ou démarrage) est journalisée avec horodatage, auteur (interface/humain), valeurs AVANT/APRÈS. Fichier journal `config_journal.log` persistant. | TEST-S-126 |
| REQ-FONC-009 | La physique du simulateur reste découplée de l'affichage (thread dédié, `physics_dt`, substeps) et la fréquence capteurs envoyée à l'ESP32 reste inférieure au timeout firmware (contrainte validée par REQ-SAFE-005). | TEST-S-127 |
| REQ-FONC-010 | Les tests host s'exécutent par `make test` ; les scénarios simulation par `make test-sim` ; un rapport consolidé (résumé par REQ) est généré dans `build/test_report.md`. | TEST-S-128 |
| REQ-FONC-012 | La configuration **par défaut** produit une boucle fermée **stable en sim** : après un step de consigne Iq, pas d'oscillation entretenue du courant en régime établi, dépassement borné (< 50 %). Exigence de stabilité logique (observable sous QEMU), pas de performance : les gains par défaut (Kp=1, Ki=140) sont dimensionnés pour la stabilité à 100 Hz en sim et SERONT re-dimensionnés sur cible (évolution §6, REQ-FONC-011). | TEST-S-129 |

## 2.3 Modes dégradés

- Perte de l'affichage (crash Qt) : la physique et le firmware continuent (la sim n'est pas un composant de sécurité), le deadman ne s'applique qu'à la liaison commande si le moteur est en marche.
- Interface relancée : elle se reconnecte, récupère l'état (télémétrie), mais toute consigne en cours est considérée perdue si le deadman a expiré : nouvelle ARM nécessaire.

## 2.4 Classification des paramètres de configuration

Bornes = valeurs de validation imposées par REQ-SAFE-005. Hors bornes → rejet.

| Paramètre | Classe | Bornes (min/max) | Défaut |
|-----------|--------|------------------|--------|
| `control.pi_d.Kp`, `pi_q.Kp` | chaud | 0 / 500 | 1.0 |
| `control.pi_d.Ki`, `pi_q.Ki` | chaud | 0 / 50000 | 140.0 |
| `control.pi_*.Vmax` | chaud | 0 / ABS_VMAX (24) | 24.0 |
| `control.Iq_reference` | chaud | -ABS_IQ_REF_MAX / +ABS_IQ_REF_MAX (-2/+2) | 1.0 |
| `control.Id_reference` | chaud | -2 / +2 | 0.0 |
| `control.stop_ramp_ms` | chaud | 0 / 2000 | 50 |
| `motor.sensor_offset_elec` | chaud | -2π / +2π | 0.0 |
| `simulation.physics_dt` | chaud | 1e-5 / 1e-3 | 1e-4 |
| `simulation.substeps_per_frame` | chaud | 1 / 500 | 50 |
| `simulation.load_torque` | chaud | -10 / +10 | 0.0 |
| `simulation.display_fps` | chaud | 1 / 60 | 24 |
| `network.recv_timeout_ms` | froid | 1 / foc_period_ms/2 | 8 |
| `network.esp_port`, `sim_port` | froid | 1024 / 65535 | 5000/5001 |
| `motor.pole_pairs` | froid | 1 / 48 | 12 |
| `motor.R`, `L`, `Phi_m`, `J`, `B` | froid | > 0 | voir v2 |
| `control.foc_period_ms` | froid | 1 / 100 | 10 |
| `control.deadman_timeout_ms` | froid | 50 / 10000 | 500 |
| `control.sensor_loss_fault_ms` | froid | 10 / 5000 | 100 |
| `control.arm_max_omega` | froid | 0 / ABS_OMEGA_MAX | 5 |
| `hal.backend` | froid | udp / real | udp |
| Limites absolues (REQ-SAFE-003) | **compilées** | — | — |

Un paramètre froid modifié "à chaud" doit être rejeté avec le message : "paramètre froid, redémarrage requis", sans effet de bord.

## 2.5 Protocole de commande (extension du protocole v2)

Le protocole existant (SensorFrame 16 o, VoltageFrame 12 o, générés depuis `shared/protocol.py`) est conservé et étendu :

- `CommandFrame` (interface → ESP32) : type de commande (ARM/DISARM/SET_IQ/STOP/ACK/HEARTBEAT/SET_CONFIG), valeur éventuelle, CRC ou compteur de séquence.
- `StatusFrame` (ESP32 → interface, ≥ 10 Hz) : état machine, Id/Iq mesurés, omega, drapeaux de défaut, valeurs effectives des paramètres chauds.
- `ConfigApplyResult` : succès ou liste détaillée des rejets.

Le protocole reste à source unique (`protocol.py` → `protocol.h` généré).

---

# 3. SPÉCIFICATION TECHNIQUE (SDD)

## 3.1 Architecture imposée (héritée v2, à conserver)

- `config/default.yaml` : source unique → `config_generated.h` (+ désormais validation de schéma/bornes côté Python).
- `shared/protocol.py` : source unique du protocole → `protocol.h` généré.
- `foc_libs/` : maths C pures (clarke, park, PI anti-windup, modèle PMSM) compilables hôte **et** cible. Zéro dépendance ESP-IDF.
- `firmware/main/` : `main.c` (init + tâches), `motor_hal.c` (dispatcher de backends, UDP implémenté, REAL à implémenter), `foc_controller.c` (boucle), **nouveau** `safety_manager.c` (machine à états, limites absolues, deadman), **nouveau** `command_link.c` (réception CommandFrame).
- `simulator/` : PyQt6, thread physique 10 kHz, affichage 24 FPS, `qemu_manager.py`, `udp_link.py`, + nouveau panneau état machine et panneau config à chaud.
- `tools/` : `build_all.sh`, `run_qemu.sh`, `run_sim.sh`, `generate_config.sh`, `udp_probe.py`.

## 3.2 Placement temps réel

- Boucle FOC : core 1, priorité 20, `vTaskDelayUntil`, période `foc_period_ms`.
- Safety manager (deadman, watchdog, états) : même tâche que la boucle FOC (appel séquentiel) pour éviter la concurrence, ou tâche dédiée core 0 si mesurable sans jitter — au choix de l'agent, mais la décision doit être documentée.
- Command link : réception non bloquante (poll à chaque itération FOC), jamais bloquante dans la boucle temps réel.
- Les `read_error_count` et états partagés inter-cœurs sont `volatile` ou protégés explicitement.

## 3.3 Écriture des tensions

Sur le backend REAL, les tensions abc deviennent des rapports cycliques PWM (MCPWM/LEDC), mise à jour synchrone (shadow registers si possible). Toute transition vers IDLE/FAULT force les sorties PWM à 0 %.

## 3.4 Arborescence cible

```text
motor_control_v2/
├── config/default.yaml              (étendu : deadman, bornes, classes chaud/froid)
├── shared/                          (protocol étendu)
├── foc_libs/                        (inchangé + tests)
├── firmware/main/                   (+ safety_manager, command_link — le backend REAL reste en stub comme en v2)
├── simulator/                       (+ panneaux état machine / config chaude)
├── tools/                           (+ run_tests.sh)
├── tests/
│   ├── host/                        (Unity : test_foc_math.c, test_foc_pi.c, test_config_validate.c, test_abs_limits.c)
│   ├── sim/                         (scénarios Python : nominal, pertes UDP, deadman, config invalide, overcurrent logique)
├── docs/                            (CDC.md, SFD.md, SDD.md, SVP.md, TRACEABILITY.md générés depuis ce master)
├── .gitignore, LICENSE, Makefile, start.sh, README.md
```

---

# 4. PLAN DE VALIDATION (SVP)

## 4.0 Environnements de validation et règle d'attribution

Principe directeur : **chaque exigence est validée par le moyen le plus bas capable de la faire échouer.** Un test qui ne peut pas échouer dans son environnement n'est pas une preuve. Interdiction de faire porter à un moyen une exigence qu'il ne peut pas observer.

| Environnement | UUT | Ce qu'il peut prouver | Ce qu'il ne peut PAS prouver |
|---------------|-----|------------------------|------------------------------|
| **HOST** (C pur, Unity) | foc_libs, validateur config, logique d'états extraite | Logique déterministe : maths, anti-windup, clamps, bornes de validation, table de transitions | Tout ce qui touche au matériel, au réseau, au temps |
| **SIM/QEMU** (firmware réel, horloge virtuelle) | Le firmware compilé complet | Séquencement embarqué : machine à états dans le vrai code, protocole, fail-safes **en nombre de périodes FOC sur horloge virtuelle**, deadman en trames manquantes | **Deadlines en temps réel (ms mesurées au mur)** : QEMU ne garantit pas le temps réel ; la tenue réseau à fréquence élevée |
| **TARGET/HIL** (ESP32 réel + onduleur) | Le système physique complet | Deadlines en ms réelles, gigue, performance d'asservissement (REQ-FONC-011), protections matérielles, étalonnage capteur | Rien, mais coût et risque maximal : réservé à ce que rien d'autre ne peut prouver |

**Règle des deadlines, simplement** : sous QEMU, « le temps » avance à une vitesse qui dépend de la charge de l'ordinateur hôte, pas de la vraie horloge. Mesurer des millisecondes au mur y est donc sans valeur : la même exécution peut « durer » 2 s ou 30 s selon la machine. En revanche, le firmware compte ses propres itérations de boucle (horloge virtuelle) de façon **exacte et reproductible**. Donc :
- sous QEMU, on vérifie « en combien d'**itérations de boucle FOC** le réaction arrive » (ex. : tensions à zéro en ≤ 1 itération après le défaut) ;
- sur la cible réelle (évolution §6), on vérifiera « en combien de **millisecondes mesurées** » (ex. : ≤ 10 ms).
La valeur en ms reste l'intention de conception (1 itération à 10 ms de période = 10 ms nominaux), mais elle n'est un critère de test que quand l'horloge qui la mesure est réelle. La matrice de traçabilité sépare ces deux lignes pour une même exigence.

**Conséquence v0.1** : la v0.1 valide sur HOST+SIM tout ce qui est logique et séquencement ; les mesures en temps réel et la performance restent des évolutions (§6). Une exigence ne peut jamais être marquée PASSÉE sur la base d'un moyen incapable de l'observer.

## 4.1 Tests host (Unity, C pur, `make test`)

| ID | Test | Exigences |
|----|------|-----------|
| TEST-H-201 | PI : saturation et anti-windup vérifiés (grand pas d'erreur, l'intégrateur gèle, la sortie redevient exacte après sortie de saturation) | REQ-SAFE-002 (mécanisme), SDD |
| TEST-H-202 | Clamps absolus : toute consigne Iq > ABS_IQ_REF_MAX est clampée | REQ-SAFE-003 |
| TEST-H-203 | Clamps absolus : tensions | ABS_VMAX | clampées | REQ-SAFE-003 |
| TEST-H-204 | Validation config : fichiers YAML valides/invalides, bornes min/max, cohérence des périodes, atomicité (une erreur → rien d'appliqué) | REQ-SAFE-005 |
| TEST-H-205 | Offset capteur : theta_e corrigé par sensor_offset_elec | REQ-SAFE-007 |
| TEST-H-206 | Machine à états : table de transitions complète, FAULT verrouillants, ACK conditionnel | REQ-SAFE-001, REQ-SAFE-010 |
| TEST-H-207 | Clarke/Park/inverses : valeurs exactes sur cas connus (rotations 0/90°, vecteurs équilibrés), conservation d'amplitude | SDD, REQ-FONC-004 |
| TEST-H-208 | Modèle PMSM : régime permanent analytique (courant établi, couple = 1.5·p·Φ·Iq) | SDD |

## 4.2 Scénarios simulation (Python/QEMU, `make test-sim`, automatisés de bout en bout avec assertion sur télémétrie)

| ID | Scénario | Assertion | Exigences |
|----|----------|-----------|-----------|
| TEST-S-101 | Injection d'un défaut capteur pendant RUNNING | FAULT, tensions 0 en ≤ 1 période FOC (horloge virtuelle) | REQ-SAFE-001 |
| TEST-S-102 | Tentative de relance sans ACK | refusée | REQ-SAFE-001 |
| TEST-S-103 | Coupure UDP capteurs prolongée (200 ms) | 0 V à l'itération suivante puis FAULT après sensor_loss_fault_ms/périodes (horloge virtuelle) | REQ-SAFE-002 |
| TEST-S-104 | YAML avec Iq=10 A | appliqué clampé à 2 A, avertissement | REQ-SAFE-003 |
| TEST-S-105 | Silence de commande > deadman (moteur en marche) | consigne rampe 0 puis IDLE | REQ-SAFE-004 |
| TEST-S-106 | Retour de liaison après deadman | pas de redémarrage sans ARM | REQ-SAFE-004 |
| TEST-S-107 | SET_CONFIG avec un champ invalide | rejet total, rapport détaillé | REQ-SAFE-005 |
| TEST-S-108 | ARM avec moteur pré-entraîné (omega > arm_max) | refus + message | REQ-SAFE-006 |
| TEST-S-109 | Id mesuré ≠ 0 en régime établi (offset simulé) | alerte dérive d'angle | REQ-SAFE-007 |
| TEST-S-110 | Surintensité logique simulée | coupure + FAULT | REQ-SAFE-008 (B) |
| TEST-S-111 | Gel de la boucle (injection) | watchdog → FAULT | REQ-SAFE-009 |
| TEST-S-112 | Démarrage : aucune trame tension avant IDLE→ARMED | vrai sur toute la trace | REQ-SAFE-010 |
| TEST-S-120 | Régression interface : mêmes commandes sur sim | OK | REQ-FONC-001 |
| TEST-S-121 | backend inconnu dans YAML | échec propre au boot | REQ-FONC-002 |
| TEST-S-122 | Télémétrie complète et historisée | CSV exportable | REQ-FONC-004 |
| TEST-S-123 | SET_CONFIG valide | valeur effective confirmée dans StatusFrame | REQ-FONC-005 |
| TEST-S-124 | Parcours ARM/START/STOP/ACK | transitions conformes | REQ-FONC-006 |
| TEST-S-125 | Cause de FAULT visible dans l'interface | vrai | REQ-FONC-007 |
| TEST-S-126 | Journal de config AVANT/APRÈS horodaté | vrai | REQ-FONC-008 |
| TEST-S-127 | Contrainte substeps < timeout < période FOC | validée au chargement | REQ-FONC-009 |
| TEST-S-128 | make test + make test-sim | rapport `build/test_report.md` | REQ-FONC-010 |
| TEST-S-129 | Step de consigne Iq avec config par défaut, observation de la trace Iq sur horloge virtuelle | pas d'oscillation entretenue en régime établi, dépassement < 50 % | REQ-FONC-012 |

## 4.3 Matériel réel

Hors périmètre de cette version. Les procédures HIL (surintensité matérielle, parité binaire QEMU/cible, étalonnage capteur, checklist go/no-go) seront spécifiées dans la version du SPEC-MASTER couvrant le hardware (§6).

## 4.4 Matrice de traçabilité

`docs/TRACEABILITY.md` (généré, dernière étape) : pour chaque REQ-SAFE/REQ-FONC : la ou les vérifications, le fichier de test, le statut (PASS/FAIL/HIL en attente). **Le rapport est généré par `make test` et rendu obligatoire : toute REQ sans ligne = échec du build de validation.**

---

# 5. DIRECTIVES DE GÉNÉRATION (pour l'agent de code)

1. **Ordre** : (a) docs/ (retranscription fidèle de ce master en 5 fichiers), (b) extensions du protocole et du YAML + validateur, (c) safety_manager + command_link firmware, (d) tests host Unity, (e) scénarios sim, (f) interface (panneaux état/config), (g) TRACEABILITY.md généré. **Ne pas générer** (évolutions §6) : `motor_hal_real.c` complet, procédures HIL, exigence REQ-FONC-011.
2. **Compatibilité v2** : le comportement nominal existant (start.sh tout-en-un, 24 FPS, physique 10 kHz) doit continuer de fonctionner au terme de chaque étape ; toute régression = retour arrière.
3. Les IDs REQ-XXX et TEST-XXX apparaissent littéralement dans le code (commentaires `// REQ-SAFE-003`, noms de fonctions de test `test_req_safe_003_iq_clamp`) pour permettre le grep de traçabilité.
4. Aucune limite absolue n'est lisible dans le YAML : elles sont dans `safety_limits.h` (compilées), avec un test qui vérifie que le YAML ne peut pas les contourner.
5. Définition de done par étape : le code compile (firmware + hôte), `make test` et `make test-sim` passent, la matrice est à jour, aucune REQ nouvellement couverte n'est marquée en attente sans motif.
6. Les bornes de §2.4 et les défauts des paramètres de sécurité sont les valeurs de la spec ; si l'agent estime devoir en changer, il doit le signaler comme proposition, jamais l'appliquer silencieusement.
7. Le repo reste propre : `.gitignore` complet (build/, __pycache__/, *.log, .vscode/ sauf settings partagés, sdkconfig), LICENSE MIT, pas de fichiers générés commités hormis `protocol.h`/`config_generated.h` (sources de vérité Python).

---

# 6. ÉVOLUTIONS FUTURES (hors périmètre de cette version)

Éléments identifiés mais **non spécifiés ici** : ils feront l'objet d'une version ultérieure du SPEC-MASTER, avec leurs propres exigences numérotées et leurs propres moyens de test (cible réelle / banc HIL). Leurs numéros sont réservés pour ne pas casser la traçabilité :

- **REQ-FONC-011 (réservé)** — performance d'asservissement sur cible réelle : dépassement < 20 %, pas d'oscillation entretenue, erreur statique < 5 %, à ≥ 1 kHz de boucle FOC avec gains re-dimensionnés. Motif du report : QEMU/UDP ne peuvent pas la faire échouer.
- **Backend REAL** — `motor_hal_real.c` : ADC courants, PWM triphasée (MCPWM/LEDC + dead time), capteur position, mesures sur cible ESP32 réelle.
- **Onduleur** — construction discrète (MOSFETs + gate driver IC), bus DC isolé 24-48 V, protections matérielles (fusible, coupure bus, overcurrent hardware), mesure de courant à trancher (étude comparative shunt+INA240 vs Hall).
- **Étalonnage capteur** — procédure d'alignement rotor/calage sur moteur réel.
- **Procédures HIL** — checklists go/no-go, critères mesurables en ms réelles (re-vérification des deadlines de REQ-SAFE-001/002/004), rapport horodaté.

---

*SPEC-MASTER v1.0 — rédigé à partir de l'état constaté du repo motor_control_v2 (main). Toute évolution des exigences passe par une mise à jour versionnée de ce document.*