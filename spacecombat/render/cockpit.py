"""The cockpit's instrument panel: a wireframe console across the bottom
quarter of the screen (cockpit view only).

The centre hood holds the radar scope and, beside it, the readouts (shields,
target, missiles). The left console carries a row of warning lights. This
draws the console; the HUD draws the instruments' contents over it.
"""
from __future__ import annotations

import pygame

FRAME = (40, 130, 60)       # main structure lines
DETAIL = (25, 70, 35)       # seams, lip, bezels
LIGHT_OFF = (25, 70, 35)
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
        hood = 2 * r + 46                            # half width of the hood top
        # Side consoles sit lower than the hood, for a better view.
        self.side_y = int(max(self.top + ph * 0.16, h - 136))
        self.hood_l, self.hood_r = w // 2 - hood, w // 2 + hood
        bevel = int(w * 0.04)
        self.bevel_l, self.bevel_r = self.hood_l - bevel, self.hood_r + bevel
        self.outline = [(0, self.side_y), (self.bevel_l, self.side_y), (self.hood_l, self.top),
                        (self.hood_r, self.top), (self.bevel_r, self.side_y), (w, self.side_y)]
        self.fill = [(0, h)] + self.outline + [(w, h)]
        # The warning lights go where no HUD readout is (the throttle is in the corner).
        self.lights_x = (170, self.bevel_l - 24)
        self.lights_y = int(self.side_y + (h - self.side_y) * 0.30)


class CockpitPanel:
    LIGHTS = (("LOCK", (80, 255, 120)), ("MSL", (255, 70, 60)),
              ("SHLD", (255, 220, 70)), ("SPWN", (120, 200, 255)))

    def __init__(self):
        self.layout: PanelLayout | None = None

    def layout_for(self, surf: pygame.Surface) -> PanelLayout:
        w, h = surf.get_size()
        if self.layout is None or (self.layout.w, self.layout.h) != (w, h):
            self.layout = PanelLayout(w, h)
            self.static = self._draw_static(self.layout)
        return self.layout

    KEY = (255, 0, 255)

    def _draw_static(self, L: PanelLayout) -> pygame.Surface:
        """Everything that never changes, drawn once per screen size: the black
        console (it hides the view behind it) and every line inside it."""
        w, h, top = L.w, L.h, L.top
        layer = pygame.Surface((w, h - top))
        layer.fill(self.KEY)
        layer.set_colorkey(self.KEY)
        up = lambda pts: [(x, y - top) for x, y in pts]
        pygame.draw.polygon(layer, (0, 0, 0), up(L.fill))
        pygame.draw.aalines(layer, DETAIL, False, up([(x, y + 6) for x, y in L.outline]))   # lip

        # Hood front edges, leaning out toward you.
        lean = int(w * 0.03)
        for x, d in ((L.hood_l, -1), (L.hood_r, 1)):
            pygame.draw.aaline(layer, FRAME, (x, 6), (x + d * lean, h - top))
        for x, d in ((L.bevel_l, -1), (L.bevel_r, 1)):
            pygame.draw.aaline(layer, DETAIL, (x, L.side_y + 6 - top), (x + d * lean * 2, h - top))

        # Radar bezel, and a rectangular one around the readouts.
        r = L.radar_r
        cx, cy = L.radar[0], L.radar[1] - top
        pygame.draw.circle(layer, DETAIL, (cx, cy), r + 6, 1)
        for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            pygame.draw.circle(layer, DETAIL, (cx + dx * (r + 4), cy + dy * (r + 4)), 2, 1)
        pygame.draw.rect(layer, DETAIL, L.readouts.move(0, -top).inflate(12, 12), 1)

        # Side-console seams (the left one stops short of the throttle gauge).
        seam_y = int(L.side_y + (h - L.side_y) * 0.62) - top
        if L.bevel_l - lean > 170:
            pygame.draw.aaline(layer, DETAIL, (170, seam_y), (L.bevel_l - lean, seam_y))
        pygame.draw.aaline(layer, DETAIL, (L.bevel_r + lean, seam_y), (w, seam_y))
        return layer

    def draw(self, surf: pygame.Surface, player, font, blink: bool) -> PanelLayout:
        L = self.layout_for(surf)
        surf.blit(self.static, (0, L.top))
        pygame.draw.aalines(surf, FRAME, False, L.outline)   # on the edge: drawn live
        self._lights(surf, L, player, font, blink)
        return L

    def _lights(self, surf, L: PanelLayout, player, font, blink: bool) -> None:
        x0, x1 = L.lights_x
        n = len(self.LIGHTS)
        cell = (x1 - x0) / n if x1 > x0 else 0
        if cell < 44:
            return                                   # screen too narrow: no lights
        state = {
            "LOCK": player.alive and player.lock_progress >= 1.0,
            "MSL": player.alive and player.incoming > 0 and blink,
            "SHLD": player.alive and player.shields < 0.25 * player.spec.max_shields,
            "SPWN": player.alive and player.invulnerable > 0,
        }
        bw, bh = int(min(cell - 12, 54)), 14
        for i, (name, color) in enumerate(self.LIGHTS):
            x = int(x0 + cell * i + (cell - bw) / 2)
            box = pygame.Rect(x, L.lights_y, bw, bh)
            if state[name]:
                pygame.draw.rect(surf, color, box)
            else:
                pygame.draw.rect(surf, LIGHT_OFF, box, 1)
            img = font.render(name, True, color if state[name] else LIGHT_OFF)
            surf.blit(img, img.get_rect(midtop=(box.centerx, box.bottom + 4)))
