"""Heads-up display: crosshair, mouse stick, throttle, speed, sector, messages, debug."""
from __future__ import annotations

import pygame

HUD_GREEN = (80, 255, 120)
HUD_DIM = (40, 130, 60)


class Hud:
    def __init__(self):
        self.font = pygame.font.SysFont("dejavusansmono,monospace", 16)
        self.big = pygame.font.SysFont("dejavusansmono,monospace", 28, bold=True)
        self.toasts: list[list] = []     # [text, seconds left]

    def toast(self, msg: str, seconds: float = 4.0) -> None:
        self.toasts.append([msg, seconds])
        del self.toasts[:-4]

    def update(self, dt: float) -> None:
        for t in self.toasts:
            t[1] -= dt
        self.toasts = [t for t in self.toasts if t[1] > 0]

    def text(self, surf, s, pos, color=HUD_GREEN, big=False, center=False):
        img = (self.big if big else self.font).render(s, True, color)
        r = img.get_rect()
        if center:
            r.center = pos
        else:
            r.topleft = pos
        surf.blit(img, r)

    def draw(self, surf: pygame.Surface, ship, fps: float, debug: bool, extra: list[str] = (),
             stick: tuple[float, float] | None = None):
        w, h = surf.get_size()
        cx, cy = w // 2, h // 2

        # Crosshair
        g = 12
        for (x0, y0, x1, y1) in ((cx - 2 * g, cy, cx - g // 2, cy), (cx + g // 2, cy, cx + 2 * g, cy),
                                 (cx, cy - 2 * g, cx, cy - g // 2), (cx, cy + g // 2, cx, cy + 2 * g)):
            pygame.draw.aaline(surf, HUD_GREEN, (x0, y0), (x1, y1))
        pygame.draw.circle(surf, HUD_DIM, (cx, cy), 2)

        # Mouse virtual stick: a faint ring with a dot showing the deflection.
        if stick is not None:
            ring = 90
            pygame.draw.circle(surf, (25, 70, 35), (cx, cy), ring, 1)
            sx, sy = stick
            if abs(sx) > 0.01 or abs(sy) > 0.01:
                px, py = cx + sx * ring, cy - sy * ring
                pygame.draw.aaline(surf, HUD_DIM, (cx, cy), (px, py))
                pygame.draw.circle(surf, HUD_GREEN, (int(px), int(py)), 3)

        # Throttle bar (left side)
        bx, by, bh = 30, h - 220, 160
        pygame.draw.rect(surf, HUD_DIM, (bx, by, 14, bh), 1)
        fill = int(bh * ship.throttle)
        pygame.draw.rect(surf, HUD_GREEN, (bx + 3, by + bh - fill, 8, fill))
        self.text(surf, "THR", (bx - 4, by + bh + 6), HUD_DIM)
        self.text(surf, f"SPD {ship.speed:4.0f}", (bx + 24, by + bh - 16))

        sx, sy, sz = ship.sector.tolist()
        self.text(surf, f"SECTOR {sx:+d} {sy:+d} {sz:+d}", (w - 230, 20), HUD_DIM)

        for i, (msg, _) in enumerate(self.toasts):
            self.text(surf, msg, (cx, h - 60 - 22 * i), HUD_GREEN, center=True)

        if debug:
            lines = [f"FPS {fps:5.1f}",
                     f"POS {ship.pos[0]:6.0f} {ship.pos[1]:6.0f} {ship.pos[2]:6.0f}"] + list(extra)
            for i, s in enumerate(lines):
                self.text(surf, s, (20, 20 + 18 * i), HUD_DIM)
