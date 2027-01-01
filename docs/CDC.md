# CDC — Cahier des charges (motor_control v3)

> **Référence** : Extrait de docs/spec-master-motor_control.md (SPEC-MASTER v1.0)
> **Section source** : §0 « Règles de lecture pour l'agent » et §1 « Cahier des charges » (sections 1.1 à 1.6)
> **Nature du document** : retranscription fidèle du master, sans ajout ni omission. Le master (docs/spec-master-motor_control.md) reste la source de vérité.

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
