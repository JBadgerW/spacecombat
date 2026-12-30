"""Weapons. Lasers are stored as arrays (struct-of-arrays) so hit tests are vectorised."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .arena import Arena
from .collision import segments_hit_sphere


@dataclass(frozen=True)
class LaserSpec:
    speed: float = 2600.0         # added to the firing ship's own velocity
    life: float = 0.6             # seconds -> range of about 1600-1800 (inside view range)
    damage: float = 12.0
    hit_radius: float = 30.0      # bolts hit within this of a ship's center (the
                                  # wireframe is ~22 across: arcade-generous)
    cooldown: float = 0.12        # seconds between shots at the full rate (cannons alternate)
    length: float = 110.0         # how long a bolt looks on screen
    heat_time: float = 3.0        # seconds of steady fire until the guns overheat and lock
    cool_time: float = 5.0        # seconds to cool from full heat to none ...
    cool_growth: float = 2.0      # ... times this for each overheat after the first (per life)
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
        self.gun = np.zeros(0, dtype=int)      # the gun a gunner fired it from (else 0)

    def __len__(self) -> int:
        return len(self.life)

    def add(self, pos, vel, owner: int, team: int, life: float = LASER.life,
            gun: int = 0) -> None:
        self.pos = np.vstack((self.pos, pos))
        self.vel = np.vstack((self.vel, vel))
        self.life = np.append(self.life, life)
        self.owner = np.append(self.owner, owner)
        self.team = np.append(self.team, team)
        self.gun = np.append(self.gun, gun)

    def _keep(self, mask: np.ndarray) -> None:
        self.pos, self.vel = self.pos[mask], self.vel[mask]
        self.life, self.owner, self.team = self.life[mask], self.owner[mask], self.team[mask]
        self.gun = self.gun[mask]

    def step(self, dt: float, arena: Arena, ships, hit_radius: float = LASER.hit_radius,
             spheres=None, blocker=None, blocked: list | None = None,
             redirect=None) -> list[tuple[int, object, np.ndarray, int]]:
        """Move every bolt; return hits as (owner_id, ship, hit_position, gun_id).

        Bolts never hit their owner, and never hit teammates (team != 0),
        except a carrier turret with a pilot in it: only the other guns on the
        same carrier are sure to miss that.
        Each bolt hits at most one ship: the first one along its path.
        `spheres(ship)` gives a ship's hit volume as (centres (k,3), radius);
        by default it's one sphere of `hit_radius` at the ship's position.
        `blocker(starts, moves)` -> (hit (n,), t (n,)) finds obstacles (the
        ground, structures): a bolt that reaches one before any ship stops
        there, and its position is added to `blocked`.
        `redirect(ship, pos, vel)` -> (ship, pos) may pass a hit on to
        something mounted on the ship (a capital ship's turrets).
        """
        n = len(self)
        if n == 0:
            return []
        moves = self.vel * dt
        best_t = np.full(n, np.inf)
        best_ship = np.full(n, -1)
        ship_list = [s for s in ships if s.alive]
        if ship_list:
            # Ships no bolt can reach this tick are skipped (most of them, usually).
            reach = float(np.sqrt(np.einsum("ij,ij->i", moves, moves).max()))
            gap = np.linalg.norm(arena.delta(self.pos[:, None, :],
                                             np.array([s.pos for s in ship_list])[None, :, :]), axis=2)
            nearest = gap.min(axis=0)
        for i, s in enumerate(ship_list):
            centers, radius = spheres(s) if spheres else (s.pos[None, :], hit_radius)
            if len(centers) == 1 and nearest[i] > reach + radius:
                continue
            if len(centers) == 1:
                hit, t = segments_hit_sphere(arena, self.pos, moves, centers[0], radius)
            else:
                # Long hull: only bolts that reach its bounding sphere test each part.
                bound = float(np.linalg.norm(arena.delta(s.pos, centers), axis=1).max()) + radius
                near, _ = segments_hit_sphere(arena, self.pos, moves, s.pos, bound)
                hit = np.zeros(n, dtype=bool)
                t = np.full(n, np.inf)
                idx = np.nonzero(near)[0]
                if len(idx):
                    for c in centers:
                        h, tc = segments_hit_sphere(arena, self.pos[idx], moves[idx], c, radius)
                        closer = h & (tc < t[idx])
                        t[idx[closer]] = tc[closer]
                        hit[idx[h]] = True
            hit &= (self.owner != s.id) & (self.gun != s.id)
            if s.manned_by and s.carrier is not None:
                mates = [o.id for o in ships if o.carrier is s.carrier]
                hit &= ~np.isin(np.where(self.gun > 0, self.gun, self.owner), mates)
            elif s.team:
                hit &= self.team != s.team
            better = hit & (t < best_t)
            best_t[better] = t[better]
            best_ship[better] = i

        stopped = np.zeros(n, dtype=bool)
        if blocker is not None:
            rock_hit, rock_t = blocker(self.pos, moves)
            stopped = rock_hit & (rock_t < best_t)
            best_ship[stopped] = -1
            if blocked is not None:
                for k in np.nonzero(stopped)[0]:
                    blocked.append(arena.wrap(self.pos[k] + moves[k] * rock_t[k]))

        hits = []
        for k in np.nonzero(best_ship >= 0)[0]:
            hp = arena.wrap(self.pos[k] + moves[k] * best_t[k])
            ship = ship_list[best_ship[k]]
            if redirect is not None:
                ship, hp = redirect(ship, hp, self.vel[k])
            hits.append((int(self.owner[k]), ship, hp, int(self.gun[k])))

        self.pos = arena.wrap(self.pos + moves)
        self.life -= dt
        self._keep((self.life > 0) & (best_ship < 0) & ~stopped)
        return hits


# ---------------------------------------------------------------------------
# Homing missiles
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class MissileSpec:
    carried: int = 4              # a full rack
    lock_time: float = 1.0        # seconds the target must stay in the lock cone
    lock_cone: float = 0.21       # radians (~12 deg) to build a lock
    keep_cone: float = 0.35       # radians (~20 deg) to keep a finished lock
    lock_range: float = 1800.0    # = view range
    cooldown: float = 0.8         # seconds between launches
    launch_boost: float = 130.0   # starts at the ship's speed plus this ...
    accel: float = 1200.0         # ... and accelerates (units/s^2) ...
    max_speed: float = 550.0      # ... up to this: faster than any ship, but
    turn_rate: float = 0.6        # it turns slowly. A target at full throttle
                                  # that turns hard while the missile is still
                                  # far off usually escapes; a slow or late one
                                  # doesn't.
    life: float = 5.8             # seconds of fuel
    arm_time: float = 0.3         # can't hit anything right after launch
    damage: float = 45.0          # two hits leave a fresh ship alive: lasers still matter
    fuse: float = 4.0             # proximity fuse: added to the ship's radius
    length: float = 9.0
    # Where they leave the ship from, in turn (ship-local: x right, y up, z forward).
    rails: tuple = ((0.0, -4.0, 8.0),)


MISSILE = MissileSpec()


@dataclass
class Missile:
    id: int
    owner: int
    team: int
    target_id: int
    pos: np.ndarray
    dir: np.ndarray               # unit heading
    speed: float
    age: float = 0.0
    gun: int = 0                  # the turret a gunner fired it from (else 0)
    craft: str = "dart"           # the kind of ship it came from, which decides what it can do

    @property
    def velocity(self) -> np.ndarray:
        return self.dir * self.speed


def turn_toward(current: np.ndarray, desired: np.ndarray, max_angle: float) -> np.ndarray:
    """Rotate unit vector `current` toward unit vector `desired` by at most max_angle."""
    cos = float(np.clip(current @ desired, -1.0, 1.0))
    angle = float(np.arccos(cos))
    if angle <= max_angle or angle < 1e-9:
        return desired
    axis = desired - current * cos          # perpendicular component, toward desired
    n = float(np.linalg.norm(axis))
    if n < 1e-9:                            # exactly opposite: pick any perpendicular
        axis = np.cross(current, [0.0, 0.0, 1.0] if abs(current[2]) < 0.9 else [1.0, 0.0, 0.0])
        n = float(np.linalg.norm(axis))
    axis /= n
    out = current * np.cos(max_angle) + axis * np.sin(max_angle)
    return out / np.linalg.norm(out)
