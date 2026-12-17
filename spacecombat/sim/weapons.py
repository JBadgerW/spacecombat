"""Weapons. Lasers are stored as arrays (struct-of-arrays) so hit tests are vectorised."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .arena import Arena
from .collision import segments_hit_sphere


@dataclass(frozen=True)
class LaserSpec:
    speed: float = 2600.0         # added to the firing ship's own velocity
    life: float = 0.9             # seconds -> range of roughly 2400-2900 units
    damage: float = 12.0
    cooldown: float = 0.12        # seconds between shots (cannons alternate)
    length: float = 110.0         # how long a bolt looks on screen
    # Cannon muzzles in ship-local coordinates (x right, y up, z forward).
    muzzles: tuple = ((-13.0, -1.0, 6.0), (13.0, -1.0, 6.0))


LASER = LaserSpec()


class LaserBank:
    """Every laser bolt in flight."""

    def __init__(self):
        self.pos = np.zeros((0, 3))
        self.vel = np.zeros((0, 3))
        self.life = np.zeros(0)
        self.owner = np.zeros(0, dtype=int)
        self.team = np.zeros(0, dtype=int)

    def __len__(self) -> int:
        return len(self.life)

    def add(self, pos, vel, owner: int, team: int, life: float = LASER.life) -> None:
        self.pos = np.vstack((self.pos, pos))
        self.vel = np.vstack((self.vel, vel))
        self.life = np.append(self.life, life)
        self.owner = np.append(self.owner, owner)
        self.team = np.append(self.team, team)

    def _keep(self, mask: np.ndarray) -> None:
        self.pos, self.vel = self.pos[mask], self.vel[mask]
        self.life, self.owner, self.team = self.life[mask], self.owner[mask], self.team[mask]

    def step(self, dt: float, arena: Arena, ships) -> list[tuple[int, object, np.ndarray]]:
        """Move every bolt; return hits as (owner_id, ship, hit_position).

        Bolts never hit their owner, and never hit teammates (team != 0).
        Each bolt hits at most one ship: the first one along its path.
        """
        n = len(self)
        if n == 0:
            return []
        moves = self.vel * dt
        best_t = np.full(n, np.inf)
        best_ship = np.full(n, -1)
        ship_list = [s for s in ships if s.alive]
        for i, s in enumerate(ship_list):
            hit, t = segments_hit_sphere(arena, self.pos, moves, s.pos, s.spec.radius)
            hit &= self.owner != s.id
            if s.team:
                hit &= self.team != s.team
            better = hit & (t < best_t)
            best_t[better] = t[better]
            best_ship[better] = i

        hits = []
        for k in np.nonzero(best_ship >= 0)[0]:
            hp = arena.wrap(self.pos[k] + moves[k] * best_t[k])
            hits.append((int(self.owner[k]), ship_list[best_ship[k]], hp))

        self.pos = arena.wrap(self.pos + moves)
        self.life -= dt
        self._keep((self.life > 0) & (best_ship < 0))
        return hits
