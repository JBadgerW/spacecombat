"""The cockpit's instrument panel: a wireframe console across the bottom
quarter of the screen (cockpit view only).

The centre hood holds the two radar scopes. The side consoles carry a row of
warning lights; the throttle, shield and target readouts are HUD, projected
on the canopy glass, so they are drawn over the panel unchanged.
"""
from __future__ import annotations

import pygame

FRAME = (40, 130, 60)       # main structure lines
DETAIL = (25, 70, 35)       # seams, lip, bezels
LIGHT_OFF = (25, 70, 35)
PANEL_FRACTION = 0.25


class PanelLayout:
    """Where everything goes for one screen size."""

    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.top = int(h * (1.0 - PANEL_FRACTION))
        ph = h - self.top
        self.radar_r = int(max(36, min(90, ph * 0.27)))
        r = self.radar_r
        self.radar_y = int(self.top + ph * 0.57)
        self.radar_fwd = (w // 2 - r - 14, self.radar_y)
        self.radar_aft = (w // 2 + r + 14, self.radar_y)
        hood = 2 * r + 46                            # half width of the hood top
        # Side consoles sit lower than the hood, below the HUD's target readout
        # (which ends 136 px above the bottom of the screen).
        self.side_y = int(max(self.top + ph * 0.16, h - 136))
        self.hood_l, self.hood_r = w // 2 - hood, w // 2 + hood
        bevel = int(w * 0.04)
        self.bevel_l, self.bevel_r = self.hood_l - bevel, self.hood_r + bevel
        self.outline = [(0, self.side_y), (self.bevel_l, self.side_y), (self.hood_l, self.top),
                        (self.hood_r, self.top), (self.bevel_r, self.side_y), (w, self.side_y)]
        self.fill = [(0, h)] + self.outline + [(w, h)]
        # The warning lights go where no HUD readout is (those hug the corners).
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

        # Radar bezels.
        r = L.radar_r
        for cx, cy in (L.radar_fwd, L.radar_aft):
            cy -= top
            pygame.draw.circle(layer, DETAIL, (cx, cy), r + 6, 1)
            for dx, dy in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                pygame.draw.circle(layer, DETAIL, (cx + dx * (r + 4), cy + dy * (r + 4)), 2, 1)

        # Side-console seams (kept out of the corners, where the HUD's gauges are).
        seam_y = int(L.side_y + (h - L.side_y) * 0.62) - top
        if L.bevel_l - lean > 170:
            pygame.draw.aaline(layer, DETAIL, (170, seam_y), (L.bevel_l - lean, seam_y))
        if w - 280 > L.bevel_r + lean:
            pygame.draw.aaline(layer, DETAIL, (L.bevel_r + lean, seam_y), (w - 280, seam_y))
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
