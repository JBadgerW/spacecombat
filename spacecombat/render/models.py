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
