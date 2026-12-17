"""The game world: every entity in the arena, advanced in fixed time steps.

Pure Python + NumPy (no pygame), so the same World can run in a window, on a
LAN host, or headless inside tests.
"""
from __future__ import annotations

import numpy as np

from ..input.controls import ControlState
from ..math3d import random_rotation
from .arena import Arena
from .ship import Ship

TICK_RATE = 60
DT = 1.0 / TICK_RATE


class World:
    def __init__(self, arena: Arena | None = None, seed: int | None = None):
        self.arena = arena or Arena()
        self.rng = np.random.default_rng(seed)
        self.ships: dict[int, Ship] = {}
        self.time = 0.0
        self.tick = 0
        self._next_id = 1

    def add_ship(self, name: str, team: int = 0, color: int = 0,
                 pos: np.ndarray | None = None, R: np.ndarray | None = None) -> Ship:
        ship = Ship(
            id=self._next_id, name=name, team=team, color=color,
            pos=self.arena.random_point(self.rng) if pos is None else np.asarray(pos, float),
            R=random_rotation(self.rng) if R is None else np.asarray(R, float),
        )
        self._next_id += 1
        self.ships[ship.id] = ship
        return ship

    def step(self, inputs: dict[int, ControlState], dt: float = DT) -> list:
        """Advance one tick. Returns a list of game events (none yet in phase 1)."""
        events: list = []
        idle = ControlState()
        for ship in self.ships.values():
            ship.step(inputs.get(ship.id, idle), dt, self.arena)
        self.time += dt
        self.tick += 1
        return events
