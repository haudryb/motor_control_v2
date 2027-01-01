# =============================================================================
# motor_model.py — Wrapper Python pour le modèle moteur PMSM en C
# =============================================================================
# Ce module encapsule l'appel à la bibliothèque C compilée (libpmsm_sim.so)
# via ctypes. Il expose une interface Python propre et typée pour :
#   - Initialiser l'état du moteur
#   - Exécuter un pas de simulation physique
#   - Lire l'état courant (courants, vitesse, couple, angle)
#
# La bibliothèque C est compilée depuis foc_libs/src/pmsm_sim.c et
# foc_libs/src/foc_math.c. Elle contient le modèle mathématique du moteur
# synchrone à aimants permanents (PMSM) dans le repère (d, q).
#
# Équations simulées (repère tournant d-q) :
#   did/dt = (Vd - R*Id + p*ωm*L*Iq) / L
#   diq/dt = (Vq - R*Iq - p*ωm*(L*Id + Φm)) / L
#   dωm/dt = (Te - Tload - B*ωm) / J
#   dθe/dt = p * ωm
#   Te = 1.5 * p * Φm * Iq
# =============================================================================

import ctypes
import os
from dataclasses import dataclass
from typing import Optional


# -----------------------------------------------------------------------------
# Structures ctypes miroir des structures C
# -----------------------------------------------------------------------------
# Ces classes DOIVENT correspondre exactement aux structures C définies dans
# foc_libs/include/pmsm_sim.h. Toute modification côté C nécessite une mise
# à jour miroir ici.
# -----------------------------------------------------------------------------

class PMSMState(ctypes.Structure):
    """Miroir ctypes de pmsm_state_t (foc_libs/include/pmsm_sim.h).

    Représente l'état dynamique complet du moteur à un instant donné.
    Les champs sont dans le même ordre qu'en C pour permettre le passage
    par référence via ctypes.
    """
    _fields_ = [
        ("Id", ctypes.c_float),       # Courant axe D (flux) en A
        ("Iq", ctypes.c_float),       # Courant axe Q (couple) en A
        ("Ia", ctypes.c_float),       # Courant phase A en A (reconstitué)
        ("Ib", ctypes.c_float),       # Courant phase B en A (reconstitué)
        ("Ic", ctypes.c_float),       # Courant phase C en A (reconstitué)
        ("omega_m", ctypes.c_float),  # Vitesse mécanique en rad/s
        ("theta_e", ctypes.c_float),  # Angle électrique en rad [0, 2π]
        ("Te", ctypes.c_float),       # Couple électromagnétique en N.m
    ]


class PMSMParams(ctypes.Structure):
    """Miroir ctypes de pmsm_params_t (foc_libs/include/pmsm_sim.h).

    Représente les paramètres physiques constants du moteur.
    Ces valeurs sont typiquement issues de la fiche technique constructeur.
    """
    _fields_ = [
        ("R", ctypes.c_float),       # Résistance statorique en Ohms
        ("L", ctypes.c_float),       # Inductance statorique en Henry
        ("Phi_m", ctypes.c_float),   # Flux aimants en Weber
        ("p", ctypes.c_int),         # Nombre de paires de pôles
        ("J", ctypes.c_float),       # Inertie en kg.m^2
        ("B", ctypes.c_float),       # Frottements en N.m.s/rad
    ]


# -----------------------------------------------------------------------------
# Chargeur de bibliothèque partagée
# -----------------------------------------------------------------------------

def _find_library() -> str:
    """Localise la bibliothèque partagée libpmsm_sim.so.

    Cherche dans l'ordre :
    1. Variable d'environnement PMSM_SIM_LIB
    2. Répertoire build/ du simulateur
    3. Répertoire build/ à la racine du projet

    Returns:
        str: Chemin absolu vers la bibliothèque

    Raises:
        FileNotFoundError: si la bibliothèque n'est pas trouvée
    """
    # 1. Variable d'environnement
    env_path = os.environ.get("PMSM_SIM_LIB")
    if env_path and os.path.isfile(env_path):
        return env_path

    # 2. Chercher par rapport à ce fichier
    script_dir = os.path.dirname(os.path.abspath(__file__))
    # simulator/core/ -> simulator/ -> root/
    simulator_dir = os.path.dirname(script_dir)
    project_root = os.path.dirname(simulator_dir)

    candidates = [
        os.path.join(simulator_dir, "build", "libpmsm_sim_shared.so"),
        os.path.join(project_root, "build", "libpmsm_sim_shared.so"),
        os.path.join(project_root, "simulator", "build", "libpmsm_sim_shared.so"),
    ]

    for path in candidates:
        if os.path.isfile(path):
            return path

    raise FileNotFoundError(
        "Bibliothèque libpmsm_sim_shared.so introuvable. "
        "Compilez-la avec : cd simulator && mkdir build && cd build && cmake .. && make"
    )


def _load_library() -> ctypes.CDLL:
    """Charge la bibliothèque C et configure les signatures de fonctions.

    Returns:
        ctypes.CDLL: Bibliothèque chargée avec argtypes/restype configurés
    """
    lib_path = _find_library()
    lib = ctypes.CDLL(lib_path)

    # --- pmsm_sim_init(pmsm_state_t *state) ---
    lib.pmsm_sim_init.argtypes = [ctypes.POINTER(PMSMState)]
    lib.pmsm_sim_init.restype = None

    # --- pmsm_sim_step(state, params, Va, Vb, Vc, T_load, dt) ---
    lib.pmsm_sim_step.argtypes = [
        ctypes.POINTER(PMSMState),   # state
        ctypes.POINTER(PMSMParams),  # params
        ctypes.c_float,              # Va
        ctypes.c_float,              # Vb
        ctypes.c_float,              # Vc
        ctypes.c_float,              # T_load
        ctypes.c_float,              # dt
    ]
    lib.pmsm_sim_step.restype = None

    return lib


# Charger la bibliothèque une fois pour toutes au niveau module
_pmsm_lib = _load_library()


# -----------------------------------------------------------------------------
# Classe wrapper de haut niveau
# -----------------------------------------------------------------------------

@dataclass
class MotorSnapshot:
    """Instantanné de l'état du moteur à un instant donné.

    Utilisé pour transmettre l'état du moteur à l'interface graphique
    sans exposer les détails ctypes.
    """
    id_current: float      # Courant D en A
    iq_current: float      # Courant Q en A
    ia: float              # Courant phase A en A
    ib: float              # Courant phase B en A
    ic: float              # Courant phase C en A
    omega_m: float         # Vitesse mécanique en rad/s
    omega_rpm: float       # Vitesse mécanique en tr/min
    theta_e: float         # Angle électrique en rad
    theta_m: float         # Angle mécanique en rad
    torque: float          # Couple en N.m


class MotorModel:
    """Wrapper de haut niveau pour le modèle moteur PMSM.

    Cette classe encapsule les appels ctypes et fournit une interface
    Python naturelle pour faire évoluer la simulation du moteur.

    Example:
        >>> model = MotorModel(R=7.0, L=0.05, Phi_m=0.15, pole_pairs=12, J=0.01, B=0.01)
        >>> model.step(va=10.0, vb=-5.0, vc=-5.0, dt=0.0001)
        >>> snapshot = model.get_snapshot()
        >>> print(f"Vitesse: {snapshot.omega_rpm:.1f} tr/min")
    """

    def __init__(self, R: float, L: float, Phi_m: float,
                 pole_pairs: int, J: float, B: float):
        """Initialise le modèle moteur avec les paramètres physiques.

        Args:
            R: Résistance statorique en Ohms
            L: Inductance statorique en Henry
            Phi_m: Flux des aimants en Weber
            pole_pairs: Nombre de paires de pôles
            J: Inertie du rotor en kg.m^2
            B: Coefficient de frottements en N.m.s/rad
        """
        self._state = PMSMState()
        self._params = PMSMParams(
            R=R,
            L=L,
            Phi_m=Phi_m,
            p=pole_pairs,
            J=J,
            B=B,
        )

        # Angle mécanique accumulé pour l'affichage
        # (l'angle électrique theta_e boucle sur [0, 2π], ce qui causerait
        # des sauts visuels ; on intègre donc omega_m séparément)
        self._theta_m_display: float = 0.0

        # Initialiser l'état C à zéro
        _pmsm_lib.pmsm_sim_init(ctypes.byref(self._state))

    def reset(self) -> None:
        """Réinitialise l'état du moteur (arrêt complet).

        Remet tous les courants, la vitesse, les angles et le couple à zéro.
        Utile pour repartir d'une situation initiale connue.
        """
        _pmsm_lib.pmsm_sim_init(ctypes.byref(self._state))
        self._theta_m_display = 0.0

    def set_mechanical_angle(self, theta_m: float) -> None:
        """Positionne l'angle mécanique sans toucher aux autres états.

        Utilisé pour assurer la CONTINUITÉ d'angle lorsqu'un nouveau modèle
        remplace un précédent dans une boucle de simulation : le contrôleur
        distant estime la vitesse par différence finie d'angles consécutifs ;
        un saut d'angle à la permutation serait interprété comme une vitesse
        instantanée enorme. L'angle électrique interne est aligné sur
        theta_e = theta_m * p (mod 2π), cohérent avec ce que le contrôleur
        calcule à partir de theta_m.
        """
        two_pi = 2.0 * 3.14159265358979
        self._theta_m_display = theta_m % two_pi
        self._state.theta_e = (theta_m * self._params.p) % two_pi

    def step(self, va: float, vb: float, vc: float,
             load_torque: float, dt: float) -> None:
        """Exécute un pas d'intégration physique.

        Avance la simulation du moteur d'un pas de temps dt en appliquant
        les tensions triphasées spécifiées.

        Args:
            va: Tension phase A en Volts
            vb: Tension phase B en Volts
            vc: Tension phase C en Volts
            load_torque: Couple de charge résistante en N.m (0 = à vide)
            dt: Pas de temps d'intégration en secondes

        Note:
            Pour une simulation stable, dt doit être petit devant la plus
            petite constante de temps du système (typiquement L/R).
            Avec L=50mH et R=7Ω, la constante de temps électrique est ~7ms,
            donc dt=100µs est largement suffisant.
        """
        _pmsm_lib.pmsm_sim_step(
            ctypes.byref(self._state),
            ctypes.byref(self._params),
            va, vb, vc,
            load_torque,
            dt,
        )

        # Intégrer l'angle mécanique pour l'affichage
        # (évite les sauts dus au bouclage de theta_e sur [0, 2π])
        self._theta_m_display += self._state.omega_m * dt
        self._theta_m_display %= (2.0 * 3.14159265358979)

    def get_snapshot(self) -> MotorSnapshot:
        """Retourne un instantané de l'état actuel du moteur.

        Returns:
            MotorSnapshot: Copie des valeurs actuelles (thread-safe)
        """
        omega_rpm = self._state.omega_m * 60.0 / (2.0 * 3.14159265358979)
        theta_m = self._state.theta_e / self._params.p

        return MotorSnapshot(
            id_current=self._state.Id,
            iq_current=self._state.Iq,
            ia=self._state.Ia,
            ib=self._state.Ib,
            ic=self._state.Ic,
            omega_m=self._state.omega_m,
            omega_rpm=omega_rpm,
            theta_e=self._state.theta_e,
            theta_m=theta_m,
            torque=self._state.Te,
        )

    @property
    def theta_m_display(self) -> float:
        """Angle mécanique accumulé pour l'affichage (sans sauts de bouclage).

        Returns:
            float: Angle en radians dans [0, 2π]
        """
        return self._theta_m_display

    @property
    def pole_pairs(self) -> int:
        """Nombre de paires de pôles du moteur."""
        return self._params.p
