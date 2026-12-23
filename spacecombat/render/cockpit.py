"""The cockpit's instrument panel: a wireframe console at the bottom centre of
the screen (cockpit view only), with a clear view on both sides of it.

It holds the radar scope and, beside it, the readouts (shields, target,
missiles). This draws the console; the HUD draws the instruments' contents
over it.
"""
from __future__ import annotations

import pygame

FRAME = (40, 130, 60)       # main structure lines
DETAIL = (25, 70, 35)       # lip, bezels
PANEL_FRACTION = 0.25


def readout_box(w: int, radar_y: int, r: int) -> pygame.Rect:
    """The space for the readouts, just right of centre. The radar (radius r)
    is its neighbour on the left."""
    top = radar_y - r - 20                       # level with the radar's label
    return pygame.Rect(w // 2 + 14, top, 2 * r + 24, radar_y + r - top)


class PanelLayout:
    """Where everything goes for one screen size."""

    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.top = int(h * (1.0 - PANEL_FRACTION))
        ph = h - self.top
        self.radar_r = int(max(36, min(90, ph * 0.27)))
        r = self.radar_r
        self.radar_y = int(self.top + ph * 0.57)
        self.radar = (w // 2 - r - 14, self.radar_y)
        self.readouts = readout_box(w, self.radar_y, r)
        half = 2 * r + 46                            # half width of the console's top
        self.hood_l, self.hood_r = w // 2 - half, w // 2 + half
        lean = int(w * 0.03)                         # the sides lean out toward you
        self.outline = [(self.hood_l - lean, h), (self.hood_l, self.top),
                        (self.hood_r, self.top), (self.hood_r + lean, h)]


class CockpitPanel:
    KEY = (255, 0, 255)

    def __init__(self):
        self.layout: PanelLayout | None = None

    def layout_for(self, surf: pygame.Surface) -> PanelLayout:
        w, h = surf.get_size()
        if self.layout is None or (self.layout.w, self.layout.h) != (w, h):
            self.layout = PanelLayout(w, h)
            self.static = self._draw_static(self.layout)
        return self.layout

    def _draw_static(self, L: PanelLayout) -> pygame.Surface:
        """Everything that never changes, drawn once per screen size: the black
        console (it hides the view behind it) and every line inside it."""
        top = L.top
        layer = pygame.Surface((L.w, L.h - top))
        layer.fill(self.KEY)
        layer.set_colorkey(self.KEY)
        pygame.draw.polygon(layer, (0, 0, 0), [(x, y - top) for x, y in L.outline])
        pygame.draw.line(layer, DETAIL, (L.hood_l, 6), (L.hood_r, 6))        # lip

        # Radar bezel, and a rectangular one around the readouts.
        r = L.radar_r
        cx, cy = L.radar[0], L.radar[1] - top
        pygame.draw.circle(layer, DETAIL, (cx, cy), r + 6, 1)
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            pygame.draw.circle(layer, DETAIL, (cx + dx * (r + 4), cy + dy * (r + 4)), 2, 1)
        pygame.draw.rect(layer, DETAIL, L.readouts.move(0, -top).inflate(12, 12), 1)
        return layer

    def draw(self, surf: pygame.Surface) -> PanelLayout:
        L = self.layout_for(surf)
        surf.blit(self.static, (0, L.top))
        pygame.draw.aalines(surf, FRAME, False, L.outline)   # on the edge: drawn live
        return L
