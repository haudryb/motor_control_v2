# =============================================================================
# motor_view.py — Vue 2D du moteur (stator + rotor)
# =============================================================================
# Ce widget affiche une représentation graphique simplifiée du moteur :
#   - Un cercle blanc représentant le stator
#   - Trois axes en pointillés verts pour les phases A, B, C (0°, 120°, 240°)
#   - Une ligne rouge représentant le rotor, qui tourne selon theta_m
#
# L'affichage est plafonné à display_fps (24 FPS par défaut) car :
#   - L'œil humain ne distingue pas au-delà de ~24 images/seconde
#   - Au-delà, on gaspille du CPU sans bénéfice visuel
#   - Cela libère du temps CPU pour la simulation physique
#
# Le widget utilise pyqtgraph pour des performances optimales.
# =============================================================================

import numpy as np
import pyqtgraph as pg
from PyQt6 import QtCore


class MotorView(pg.GraphicsLayoutWidget):
    """Widget d'affichage 2D du moteur PMSM.

    Affiche une vue de dessus simplifiée avec :
      - Le stator (cercle fixe)
      - Les axes des trois phases (lignes pointillées)
      - Le rotor (ligne mobile qui tourne)

    La mise à jour de l'angle rotor est appelée par un QTimer externe
    à la fréquence d'affichage configurée (24 FPS par défaut).

    Example:
        >>> view = MotorView()
        >>> view.set_rotor_angle(1.23)  # radians
    """

    def __init__(self, parent=None):
        """Initialise la vue moteur.

        Args:
            parent: Widget parent Qt (optionnel)
        """
        super().__init__(parent)

        # --- Configuration du graphique ---
        self.plot = self.addPlot()
        self.plot.setAspectLocked(True)       # Conserver le ratio 1:1
        self.plot.showGrid(x=True, y=True, alpha=0.3)
        self.plot.setXRange(-1.5, 1.5)
        self.plot.setYRange(-1.5, 1.5)
        self.plot.setLabel('left', 'Y')
        self.plot.setLabel('bottom', 'X')
        self.plot.setTitle('Vue du moteur (dessus)')

        # --- Construction des éléments fixes ---
        self._init_stator()
        self._init_phase_axes()

        # --- Construction de l'élément mobile (rotor) ---
        # Ligne rouge du centre (0,0) vers (0.8, 0) — position initiale à 0°
        self.rotor_item = self.plot.plot(
            [0, 0.8], [0, 0],
            pen=pg.mkPen('r', width=3)
        )

        # --- Indicateur de position angulaire (arc) ---
        # Petit cercle sur le pourtour pour visualiser l'angle
        self.angle_indicator = self.plot.plot(
            [1.1], [0],
            symbol='o', symbolSize=10, symbolBrush='y'
        )

    def _init_stator(self) -> None:
        """Dessine le cercle du stator (fixe)."""
        theta = np.linspace(0, 2 * np.pi, 200)
        x_stator = np.cos(theta)
        y_stator = np.sin(theta)
        self.plot.plot(x_stator, y_stator, pen=pg.mkPen('w', width=2))

    def _init_phase_axes(self) -> None:
        """Dessine les axes des trois phases A (0°), B (120°), C (240°)."""
        angles = [0, 2 * np.pi / 3, 4 * np.pi / 3]
        labels = ['A', 'B', 'C']
        colors = ['r', 'g', 'b']

        for angle, label, color in zip(angles, labels, colors):
            # Ligne pointillée du centre vers l'extérieur
            x_axis = [0, 1.2 * np.cos(angle)]
            y_axis = [0, 1.2 * np.sin(angle)]
            self.plot.plot(
                x_axis, y_axis,
                pen=pg.mkPen(color, width=1, style=QtCore.Qt.PenStyle.DashLine)
            )

            # Label de la phase à l'extrémité de l'axe
            label_item = pg.TextItem(label, color=color, anchor=(0.5, 0.5))
            label_item.setPos(1.35 * np.cos(angle), 1.35 * np.sin(angle))
            self.plot.addItem(label_item)

    def set_rotor_angle(self, theta_m: float) -> None:
        """Met à jour la position angulaire du rotor.

        Args:
            theta_m: Angle mécanique du rotor en radians [0, 2π]

        Note:
            Cette méthode est prévue pour être appelée à une fréquence
            limitée (24 FPS max) par un QTimer externe. Elle est optimisée
            pour un appel fréquent : seule la ligne du rotor et l'indicateur
            d'angle sont mis à jour, pas les éléments fixes.
        """
        # Mettre à jour la ligne du rotor
        x = 0.8 * np.cos(theta_m)
        y = 0.8 * np.sin(theta_m)
        self.rotor_item.setData([0, x], [0, y])

        # Mettre à jour l'indicateur d'angle sur le pourtour
        x_ind = 1.1 * np.cos(theta_m)
        y_ind = 1.1 * np.sin(theta_m)
        self.angle_indicator.setData([x_ind], [y_ind])
