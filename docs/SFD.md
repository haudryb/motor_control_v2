# SFD — Spécification fonctionnelle détaillée (motor_control v3)

> **Référence** : Extrait de docs/spec-master-motor_control.md (SPEC-MASTER v1.0)
> **Section source** : §2 « Spécification fonctionnelle » (sections 2.1 à 2.5)
> **Nature du document** : retranscription fidèle du master, sans ajout ni omission. Le master (docs/spec-master-motor_control.md) reste la source de vérité.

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

> **Note** : REQ-FONC-011 (performance d'asservissement) est **réservé / hors périmètre** de cette version — déplacée en §6 évolutions, faute de moyen de test QEMU+simu capable de la faire échouer. Son numéro reste réservé pour ne pas casser la traçabilité future.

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
