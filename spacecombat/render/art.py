"""Wireframe pictures for the menus: small arrangements of the game's own models.

A Picture is a list of (vertices, edges, color). draw() turns it about the
vertical axis, looks down on it a little and fits it to a rectangle.
"""
from __future__ import annotations

import math

import numpy as np
import pygame

from .models import CAPITAL, CRAFT_MODELS, DART, GUN_BARREL, GUN_BASE, PALETTE, STRUCTURE_COLOR, structure_model
from .vecfont import STROKES

GREEN, RED, BLUE, YELLOW, MAGENTA, CYAN = (PALETTE[i] for i in (0, 1, 2, 3, 4, 5))
TILT = math.radians(28)             # how far above the scene we look from


def _turn(verts, heading: float = 0.0, climb: float = 0.0, bank: float = 0.0):
    """Rotate local points: bank about z, climb about x, then heading about y."""
    cb, sb, cc, sc, ch, sh = (f(a) for a in (bank, climb, heading) for f in (math.cos, math.sin))
    x, y, z = np.asarray(verts, float).T
    x, y = x * cb - y * sb, x * sb + y * cb
    y, z = y * cc + z * sc, z * cc - y * sc
    x, z = x * ch + z * sh, z * ch - x * sh
    return np.stack([x, y, z], axis=1)


def _put(model, color, at=(0, 0, 0), heading=0.0, climb=0.0, bank=0.0, scale=1.0):
    return _turn(model.verts * scale, heading, climb, bank) + np.asarray(at, float), model.edges, color


def _path(points, color, closed: bool = False, dashed: bool = False):
    n = len(points)
    edges = [(i, (i + 1) % n) for i in range(0, n if closed else n - 1, 2 if dashed else 1)]
    return np.asarray(points, float), np.array(edges), color


def _circle(r: float, color, y: float = 0.0, dashed: bool = False):
    a = np.linspace(0, 2 * math.pi, 48, endpoint=False)
    return _path(np.stack([r * np.cos(a), np.full(48, y), r * np.sin(a)], axis=1), color, True, dashed)


def _line(a, b, color, dashes: int = 0):
    return _path(np.linspace(a, b, 2 * dashes if dashes else 2), color, dashed=bool(dashes))


def _block(x, z, half, height: float, roof: float, kind: int = 0, hangs: bool = False):
    """A structure standing at -roof, or hanging from +roof."""
    m = structure_model((half, height / 2, half), kind, hangs)
    return _put(m, STRUCTURE_COLOR, (x, roof if hangs else -roof, z))


def _slab(r: float, y: float, color):
    return _path([(-r, y, -r), (r, y, -r), (r, y, r), (-r, y, r)], color, closed=True)


ROOF = (120, 110, 190)
FLOOR = (55, 150, 110)
WALL = (70, 130, 165)
H = math.pi / 2
PICTURES = {
    "ship": [_put(DART, GREEN)],
    **{craft: [_put(model, GREEN)] for craft, model in CRAFT_MODELS.items()},
    "gun": [_put(GUN_BASE, GREEN), _put(GUN_BARREL, GREEN, climb=0.35)],
    "single": [_put(DART, GREEN, bank=0.25)],
    "host": [_put(DART, GREEN)] + [_circle(r, GREEN, -4, dashed=r > 40) for r in (34, 46, 58)],
    "join": [_put(DART, GREEN, (-32, 0, -6)), _put(DART, CYAN, (32, 0, -6)),
             _line((-32, 0, 22), (-32, 0, 38), GREEN), _line((32, 0, 22), (32, 0, 38), GREEN),
             _line((-32, 0, 38), (32, 0, 38), GREEN, dashes=6)],
    # Three pilots chasing each other round in a circle.
    "dogfight": [_put(DART, c, (52 * math.cos(a), 6 * math.sin(3 * a + 1), 52 * math.sin(a)),
                      heading=math.pi - a, bank=-0.5)       # (the way draw() turns them, banked inward)
                 for c, a in ((GREEN, 0.3), (YELLOW, 0.3 + 2 * math.pi / 3), (MAGENTA, 0.3 + 4 * math.pi / 3))],
    "team": [_put(DART, RED, (-48, 0, z), heading=H) for z in (-26, 26)]
            + [_put(DART, BLUE, (48, 0, z), heading=-H) for z in (-26, 26)],
    "carriers": [_put(CAPITAL, RED, (-90, 0, 0)), _put(CAPITAL, BLUE, (90, 0, 0), heading=math.pi)],
    "strike": [_put(CAPITAL, BLUE, (0, -40, 0), scale=0.9)]
              + [_put(DART, RED, (x, 70 + 0.3 * abs(x), z), heading=math.atan2(-x, -z), climb=-0.4, scale=2.2)
                 for x, z in ((-150, 90), (-165, -40), (150, 40), (120, 170))]
              + [_line((s * 125, 60, z), (s * 30, -15, z * 0.4), GREEN, dashes=5)
                 for s, z in ((-1, 60), (1, 30))],
    "cavern": [_slab(75, -50, FLOOR), _slab(75, 50, ROOF),
               *[_line((x, -50, z), (x, 50, z), WALL) for x in (-75, 75) for z in (-75, 75)],
               _block(-45, 40, 11, 70, 50), _block(40, -45, 13, 45, 50),
               _block(45, 35, 11, 72, 50, hangs=True), _block(-35, -40, 14, 50, 50, hangs=True),
               _put(DART, GREEN, (-10, -8, 5), heading=0.9, bank=0.4),
               _put(DART, YELLOW, (30, 12, -8), heading=1.2, scale=0.8)],
    "cavern_carriers": [_slab(230, -130, FLOOR), _slab(230, 130, ROOF),
                        *[_line((x, -130, z), (x, 130, z), WALL) for x in (-230, 230) for z in (-230, 230)],
                        *[_path([(x - 35, y, z), (x - 35, y2, z), (x + 35, y2, z), (x + 35, y, z)], c)
                          for x, y, y2, c in ((-80, -130, -50, RED), (80, 130, 50, BLUE)) for z in (-230, 230)],
                        _put(CAPITAL, RED, (-80, -85, 0), scale=0.8),
                        _put(CAPITAL, BLUE, (80, 85, 0), heading=math.pi, bank=math.pi, scale=0.8)],
}


def draw(surf: pygame.Surface, name: str, rect: pygame.Rect, angle: float = 0.6,
         brightness: float = 1.0) -> None:
    """Draw a picture, turned to `angle`, as large as fits in `rect` at any angle."""
    parts = PICTURES[name]
    every = np.concatenate([v for v, _, _ in parts])
    wide = float(np.hypot(every[:, 0], every[:, 2]).max())
    tall = float(np.abs(every[:, 1]).max()) * math.cos(TILT) + wide * math.sin(TILT)
    k = min(rect.w / 2 / wide, rect.h / 2 / tall)
    ca, sa, ct, st = math.cos(angle), math.sin(angle), math.cos(TILT), math.sin(TILT)
    for verts, edges, color in parts:
        x, y, z = verts.T
        x, z = x * ca + z * sa, z * ca - x * sa
        sx = rect.centerx + x * k
        sy = rect.centery - (y * ct + z * st) * k
        col = tuple(int(c * brightness) for c in color)
        for a, b in edges:
            pygame.draw.aaline(surf, col, (sx[a], sy[a]), (sx[b], sy[b]))


def draw_title(surf: pygame.Surface, text: str, rect: pygame.Rect, color) -> None:
    """Huge stroke lettering, stretched to fill `rect`."""
    ux, uy = rect.w / (6 * len(text) - 2), rect.h / 6
    thick = max(2, round(rect.h / 45))
    for i, ch in enumerate(text):
        for stroke in STROKES.get(ch, ()):
            pts = [(rect.x + (6 * i + x) * ux, rect.y + y * uy) for x, y in stroke]
            pygame.draw.lines(surf, color, False, pts, thick)
            for p in pts:                                    # (round off the corners)
                pygame.draw.circle(surf, color, p, thick / 2)
