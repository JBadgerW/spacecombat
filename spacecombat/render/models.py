"""Wireframe models: vertices in local space (x right, y up, z forward) + edges."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class Model:
    name: str
    verts: np.ndarray   # (V, 3)
    edges: np.ndarray   # (E, 2) vertex indices
    radius: float

    @staticmethod
    def build(name: str, verts, edges) -> "Model":
        v = np.array(verts, dtype=float)
        e = np.array(edges, dtype=int)
        return Model(name, v, e, float(np.linalg.norm(v, axis=1).max()))


# "Dart": the standard fighter. A swept arrowhead with a dorsal fin.
DART = Model.build(
    "dart",
    verts=[
        (0, 0, 24),        # 0 nose
        (0, 4.5, 4),       # 1 canopy top
        (-5, 0, 2),        # 2 left shoulder
        (5, 0, 2),         # 3 right shoulder
        (0, -3.5, 4),      # 4 belly
        (-5, 2.5, -14),    # 5 tail upper-left
        (5, 2.5, -14),     # 6 tail upper-right
        (5, -2.5, -14),    # 7 tail lower-right
        (-5, -2.5, -14),   # 8 tail lower-left
        (-22, -1, -16),    # 9 left wingtip
        (22, -1, -16),     # 10 right wingtip
        (0, 10, -17),      # 11 fin tip
        (0, 3, -6),        # 12 fin root front
    ],
    edges=[
        (0, 1), (0, 2), (0, 3), (0, 4),          # nose cone
        (1, 2), (1, 3), (4, 2), (4, 3),          # cockpit ring
        (2, 5), (2, 8), (3, 6), (3, 7),          # fuselage
        (1, 5), (1, 6), (4, 7), (4, 8),
        (5, 6), (6, 7), (7, 8), (8, 5),          # engine block
        (2, 9), (9, 8), (3, 10), (10, 7),        # wings
        (12, 11), (11, 5), (11, 6),              # dorsal fin
    ],
)

# Missile: a slim body with four tail fins.
MISSILE_MODEL = Model.build(
    "missile",
    verts=[
        (0, 0, 7),                                         # 0 nose
        (1.2, 0, 3), (0, 1.2, 3), (-1.2, 0, 3), (0, -1.2, 3),          # 1-4 front ring
        (1.2, 0, -5), (0, 1.2, -5), (-1.2, 0, -5), (0, -1.2, -5),      # 5-8 tail ring
        (3.5, 0, -6), (0, 3.5, -6), (-3.5, 0, -6), (0, -3.5, -6),      # 9-12 fin tips
    ],
    edges=[(0, 1), (0, 2), (0, 3), (0, 4), (1, 2), (2, 3), (3, 4), (4, 1),
           (1, 5), (2, 6), (3, 7), (4, 8),
           (5, 9), (6, 10), (7, 11), (8, 12), (9, 1), (10, 2), (11, 3), (12, 4)],
)

# A simple octahedron "beacon", handy for markers and debug.
BEACON = Model.build(
    "beacon",
    verts=[(0, 8, 0), (0, -8, 0), (8, 0, 0), (-8, 0, 0), (0, 0, 8), (0, 0, -8)],
    edges=[(0, 2), (0, 3), (0, 4), (0, 5), (1, 2), (1, 3), (1, 4), (1, 5),
           (2, 4), (4, 3), (3, 5), (5, 2)],
)

# Vector-display palette. Index 0 is the player's own green.
PALETTE = [
    (80, 255, 120),    # green
    (255, 80, 80),     # red
    (90, 160, 255),    # blue
    (255, 220, 70),    # yellow
    (255, 120, 255),   # magenta
    (80, 240, 255),    # cyan
    (255, 160, 60),    # orange
    (230, 230, 230),   # white
]


def _capital() -> Model:
    """The capital ship (carrier): about 520 long. A tapered hexagonal hull,
    a bridge tower aft, an engine block, and four turrets (two above, two below)."""
    verts, edges = [], []

    def add(*pts):
        start = len(verts)
        verts.extend(pts)
        return list(range(start, start + len(pts)))

    def loop(ids):
        edges.extend((ids[i], ids[(i + 1) % len(ids)]) for i in range(len(ids)))

    def hexring(z, w, h):
        return add((w, 0, z), (w / 2, h, z), (-w / 2, h, z), (-w, 0, z), (-w / 2, -h, z), (w / 2, -h, z))

    bow = add((0, 0, 260))[0]
    a = hexring(170, 40, 25)
    b = hexring(-150, 60, 40)
    c = hexring(-230, 54, 36)
    for ring in (a, b, c):
        loop(ring)
    edges.extend((bow, i) for i in a)
    edges.extend(zip(a, b))
    edges.extend(zip(b, c))
    # Flight-deck stripes along each flank.
    for side in (1, -1):
        s1, s2 = add((side * 52, 0, 60), (side * 52, 0, -120))
        edges.append((s1, s2))
    # Bridge tower.
    base = add((15, 37, -70), (-15, 37, -70), (-15, 38, -130), (15, 38, -130))
    top = add((10, 75, -82), (-10, 75, -82), (-10, 75, -122), (10, 75, -122))
    loop(base)
    loop(top)
    edges.extend(zip(base, top))
    # Engine block and nozzles.
    eng = add((40, 24, -262), (-40, 24, -262), (-40, -24, -262), (40, -24, -262))
    loop(eng)
    edges.extend([(c[1], eng[0]), (c[2], eng[1]), (c[4], eng[2]), (c[5], eng[3])])
    for x in (-22, 0, 22):
        n = add((x - 7, 7, -263), (x + 7, 7, -263), (x + 7, -7, -263), (x - 7, -7, -263))
        loop(n)
    # Turrets: a small pyramid with a barrel pointing forward.
    from ..sim.capital import CapitalSpec
    for (x, y, z) in CapitalSpec().turrets:
        sgn = 1 if y > 0 else -1
        t = add((x - 9, y - sgn * 4, z - 9), (x + 9, y - sgn * 4, z - 9), (x + 9, y - sgn * 4, z + 9),
                (x - 9, y - sgn * 4, z + 9), (x, y + sgn * 6, z), (x, y + sgn * 6, z + 24))
        loop(t[:4])
        edges.extend((t[k], t[4]) for k in range(4))
        edges.append((t[4], t[5]))
    return Model.build("capital", verts, edges)


CAPITAL = _capital()


# Power-ups: a different shape per kind, so they read at a glance.
POWERUP_MODELS = {
    "shield": Model.build(                                   # octahedron
        "pu_shield",
        verts=[(14, 0, 0), (-14, 0, 0), (0, 14, 0), (0, -14, 0), (0, 0, 14), (0, 0, -14)],
        edges=[(0, 2), (0, 3), (0, 4), (0, 5), (1, 2), (1, 3), (1, 4), (1, 5),
               (2, 4), (4, 3), (3, 5), (5, 2)],
    ),
    "rapid": Model.build(                                    # cube
        "pu_rapid",
        verts=[(x, y, z) for x in (-9, 9) for y in (-9, 9) for z in (-9, 9)],
        edges=[(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7),
               (0, 4), (1, 5), (2, 6), (3, 7)],
    ),
    "missiles": Model.build(                                 # square pyramid, point up
        "pu_missiles",
        verts=[(0, 16, 0), (-10, -8, -10), (10, -8, -10), (10, -8, 10), (-10, -8, 10)],
        edges=[(0, 1), (0, 2), (0, 3), (0, 4), (1, 2), (2, 3), (3, 4), (4, 1)],
    ),
}
POWERUP_COLORS = {"shield": (100, 220, 255), "rapid": (255, 220, 70), "missiles": (255, 150, 60)}


# ---- the base -------------------------------------------------------------
STRUCTURE_COLOR = (70, 190, 220)


def structure_model(half, kind: int) -> Model:
    """A structure: a box standing on its base (local y = 0 is the ground).
    Towers get a band near the top; bunkers a cross on the roof."""
    hx, hy, hz = (float(v) for v in half)
    h = 2 * hy
    verts = [(x, y, z) for y in (0.0, h) for x, z in ((-hx, -hz), (hx, -hz), (hx, hz), (-hx, hz))]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
             (0, 4), (1, 5), (2, 6), (3, 7)]
    if kind == 0:
        y = h - min(30.0, h * 0.15)
        verts += [(-hx, y, -hz), (hx, y, -hz), (hx, y, hz), (-hx, y, hz)]
        edges += [(8, 9), (9, 10), (10, 11), (11, 8)]
    else:
        edges += [(4, 6), (5, 7)]
    return Model.build("structure", verts, edges)


def _gun() -> Model:
    """A ground gun: a squat base, a domed turret and a barrel pointing forward.
    The ship's position is the centre of the turret, 13 above its footing."""
    b, base_y = 17.0, -13.0
    verts = [(x, base_y, z) for x, z in ((-b, -b), (b, -b), (b, b), (-b, b))]
    verts += [(x, -4.0, z) for x, z in ((-12, -12), (12, -12), (12, 12), (-12, 12))]
    verts += [(0.0, 9.0, 0.0), (0.0, 4.0, 4.0), (0.0, 7.0, 30.0)]
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4),
             (0, 4), (1, 5), (2, 6), (3, 7), (4, 8), (5, 8), (6, 8), (7, 8), (9, 10)]
    return Model.build("gun", verts, edges)


GUN = _gun()
