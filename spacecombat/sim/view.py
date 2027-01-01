"""What a pilot sees: where the camera sits and how wide it looks. No pygame here.

The renderer and the target selection share this, so "the enemy nearest the
centre of the screen" means the same thing to both.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..math3d import attitude, bank_of, heading_climb

CAMERA_BANK = 0.4                       # the view banks this much of the ship's bank
NEAR = 2.0                              # anything nearer the camera's plane than this isn't drawn


@dataclass(frozen=True)
class View:
    half_w: float = math.tan(math.radians(75.0) / 2)            # tan of half the field of view
    half_h: float = math.tan(math.radians(75.0) / 2) * 9 / 16
    back: float = 0.0               # chase camera: how far behind and above the ship
    up: float = 0.0

    def to_wire(self) -> list:
        return [round(x, 4) for x in (self.half_w, self.half_h, self.back, self.up)]

    @staticmethod
    def from_wire(w) -> "View":
        """Raises ValueError or TypeError for anything malformed."""
        half_w, half_h, back, up = (float(x) for x in w)
        if not all(math.isfinite(x) for x in (half_w, half_h, back, up)):
            raise ValueError("bad view")
        return View(half_w, half_h, back, up)


def pilot_camera(arena, pos: np.ndarray, R: np.ndarray, back: float = 0.0, up: float = 0.0):
    """(position, orientation) of the camera of a pilot whose ship is at `pos`, `R`."""
    # The view banks less than the ship, so the ground stays readable in a turn.
    heading, climb = heading_climb(R[2])
    R = attitude(heading, climb, bank_of(R) * CAMERA_BANK)
    if back or up:
        pos = arena.inside(arena.wrap(pos - R[2] * back + R[1] * up), 8.0)     # never through a wall ...
        pos[1] = max(pos[1], 8.0)                          # ... under the ground ...
        if arena.roof:
            pos[1] = min(pos[1], arena.ceiling - 8.0)      # ... or in the roof
    return pos, R
