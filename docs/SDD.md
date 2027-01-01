# SDD — Spécification technique (motor_control v3)

> **Référence** : Extrait de docs/spec-master-motor_control.md (SPEC-MASTER v1.0)
> **Section source** : §3 « Spécification technique (SDD) » (sections 3.1 à 3.4), §5 « Directives de génération » et §6 « Évolutions futures »
> **Nature du document** : retranscription fidèle du master, sans ajout ni omission. Le master (docs/spec-master-motor_control.md) reste la source de vérité.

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
