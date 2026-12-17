"""Computer-controlled pilots.

Phase 1 only has WanderBot, a harmless drone that drifts around the arena so
there is something to look at. Real combat bots arrive in phase 4.
"""
from __future__ import annotations

import numpy as np

from ..input.controls import ControlState


class WanderBot:
    def __init__(self, ship_id: int, rng: np.random.Generator):
        self.ship_id = ship_id
        self.rng = rng
        self.state = ControlState()
        self.timer = 0.0

    def think(self, world, dt: float) -> ControlState:
        self.timer -= dt
        if self.timer <= 0.0:
            self.timer = float(self.rng.uniform(1.0, 3.5))
            p, y, r = self.rng.uniform(-0.6, 0.6, size=3)
            self.state = ControlState(pitch=p, yaw=y, roll=r * 0.5,
                                      throttle=float(self.rng.uniform(-0.3, 0.3)))
        return self.state
