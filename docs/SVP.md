# SVP — Plan de validation (motor_control v3)

> **Référence** : Extrait de docs/spec-master-motor_control.md (SPEC-MASTER v1.0)
> **Section source** : §4 « Plan de validation (SVP) » (sections 4.0 à 4.4)
> **Nature du document** : retranscription fidèle du master, sans ajout ni omission. Le master (docs/spec-master-motor_control.md) reste la source de vérité.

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
| TEST-H-203 | Clamps absolus : tensions ABS_VMAX clampées | REQ-SAFE-003 |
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
