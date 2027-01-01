"""The arena: the surface of the enemy base, which wraps around at its edges.

The ground is the plane y = 0 and y is altitude. East-west (x) and
north-south (z) wrap like the screen in classic 2D arcade games: fly off one
edge and you come back in over the opposite one. Altitude does not wrap: the
ground is below you and a ceiling is above (see `ceiling` and `band`: in the
band just under the ceiling a ship can climb less and less steeply, and at
the ceiling it levels off). In an arena with a `roof` the ceiling is solid
instead: nothing slows your climb, and you crash into it like the ground.

An arena with `walls` is a box with solid sides at 0 and `size`, and doesn't
wrap, except through its `ports`: openings in the north and south walls, in
pairs. Going out through one brings you in through the one opposite. There,
`wrap` moves a point only if it's in line with a port, and `delta` takes the
short way only if that straight line passes through one (so a distance is also
what you'd see: round the edge of a port is a long way).

Horizontal positions live in [0, size). Every comparison between two
positions MUST go through `delta`, which returns the shortest offset between
them across the wrap (the "minimum-image" rule).
"""
from __future__ import annotations

from typing import NamedTuple

import numpy as np

WRAP = np.array([True, False, True])      # which axes wrap: x and z, not altitude
WALL_MARGIN = 150.0                       # nothing is put down at random closer to a wall than this


class Port(NamedTuple):
    """A pair of openings, in the walls at z = 0 and z = size."""
    x: float              # the middle ...
    half: float           # ... and half the width
    low: float            # -inf if it goes down to the floor
    high: float           # inf if it goes up to the roof
    team: int = 0         # whose carrier it's for


class Arena:
    def __init__(self, size: float = 4000.0, ceiling: float = 650.0, band: float = 220.0,
                 roof: bool = False, walls: bool = False):
        self.size = float(size)
        self.half = self.size / 2.0
        self.ceiling = float(ceiling)
        self.band = float(band)
        self.roof = bool(roof)
        self.walls = bool(walls)
        self.ports: list[Port] = []

    def _point_in_port(self, x: float, y: float) -> bool:
        return any(abs(x - p.x) <= p.half and p.low <= y <= p.high for p in self.ports)

    def in_port(self, x, y, margin: float = 0.0):
        """Whether a point (or each of many) in the plane of the walls is in an
        opening, at least `margin` from its edges."""
        out = np.zeros(np.broadcast(x, y).shape, bool)
        for p in self.ports:
            out |= ((np.abs(x - p.x) <= p.half - margin) & (y >= p.low + margin) & (y <= p.high - margin))
        return out

    # (wrap and delta run thousands of times a tick, mostly on single points:
    # those get a path that avoids whole-array operations.)
    def wrap(self, p: np.ndarray) -> np.ndarray:
        if self.walls:
            if p.shape == (3,):
                out, z = p.copy(), float(p[2])
                if not 0.0 <= z < self.size and self._point_in_port(float(p[0]), float(p[1])):
                    z %= self.size
                    out[2] = 0.0 if z >= self.size else z
                return out
            out, z = p.copy(), p[..., 2]
            if self.ports:
                beyond = (z < 0.0) | (z >= self.size)
                if beyond.any():
                    w = np.mod(z, self.size)
                    w = np.where(w >= self.size, 0.0, w)
                    out[..., 2] = np.where(beyond & self.in_port(p[..., 0], p[..., 1]), w, z)
            return out
        if p.shape == (3,) and p.dtype == float:
            size, out = self.size, p.copy()
            for i in (0, 2):
                v = p[i] % size
                out[i] = 0.0 if v >= size else v
            return out
        w = np.mod(p, self.size)
        # np.mod can return exactly `size` for tiny negative inputs; fold it to 0.
        w = np.where(w >= self.size, 0.0, w)
        return np.where(WRAP, w, p)

    def crossings(self, p: np.ndarray) -> np.ndarray:
        """How many edges (per axis, signed) an unwrapped position has crossed."""
        if self.walls:
            out = np.zeros(np.shape(p), int)
            if not self.ports or (out.shape == (3,) and 0.0 <= p[2] < self.size):
                return out
            out[..., 2] = np.where(self.in_port(p[..., 0], p[..., 1]), np.floor_divide(p[..., 2], self.size), 0)
            return out
        return (np.floor_divide(p, self.size) * WRAP).astype(int)

    def delta(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """Shortest vector from a to b across the wrap. Works on any broadcastable (...,3)."""
        d = b - a
        if self.walls:
            if not self.ports:
                return d
            if d.shape == (3,):
                dx, dy, dz = d.tolist()
                if abs(dz) > self.half and a.shape == (3,):
                    back = dz - self.size if dz > 0 else dz + self.size      # (explained below)
                    t = (float(a[2]) if dz > 0 else self.size - float(a[2])) / (abs(back) or 1e-9)
                    t = min(max(t, 0.0), 1.0)
                    if self._point_in_port(float(a[0]) + dx * t, float(a[1]) + dy * t):
                        d[2] = back
                    return d
                if abs(dz) <= self.half:
                    return d
            far = np.abs(d[..., 2]) > self.half
            if far.any():
                dz = d[..., 2]
                back = dz - np.sign(dz) * self.size              # the other way, through the walls ...
                az = a[..., 2]
                t = np.where(dz > 0, az, self.size - az) / np.maximum(np.abs(back), 1e-9)
                t = np.clip(t, 0.0, 1.0)                         # ... which it meets this far along
                ok = far & self.in_port(a[..., 0] + d[..., 0] * t, a[..., 1] + d[..., 1] * t)
                d[..., 2] = np.where(ok, back, dz)
            return d
        if d.shape == (3,) and d.dtype == float:
            size, half = self.size, self.half
            d[0] = (d[0] + half) % size - half
            d[2] = (d[2] + half) % size - half
            return d
        return np.where(WRAP, np.mod(d + self.half, self.size) - self.half, d)

    def inside(self, p: np.ndarray, margin: float = 0.0) -> np.ndarray:
        """A single point, moved to at least `margin` in from any walls."""
        if self.walls:
            p = p.copy()
            for i in (0, 2):
                p[i] = min(max(p[i], margin), self.size - margin)
        return p

    def wall_room(self, p: np.ndarray) -> float:
        """How far a point is from the nearest wall (infinite if there are none)."""
        if not self.walls:
            return np.inf
        return float(min(p[0], p[2], self.size - p[0], self.size - p[2]))

    def wall_times(self, starts: np.ndarray, moves: np.ndarray, margin: float = 0.0):
        """Where segments (M,3) meet the walls. Returns (t, through): how far along
        each does (0..1, infinite if it doesn't), and which way each goes out
        through a port (-1 past z = 0, 1 past z = size, else 0)."""
        t, through = np.full(len(starts), np.inf), np.zeros(len(starts), int)
        if not self.walls:
            return t, through
        for axis in (0, 2):
            p, d = starts[:, axis], moves[:, axis]
            left = np.where(d > 0, self.size - p, p) - margin            # to the wall ahead
            hit = np.abs(d) > left
            tw = np.clip(left / np.maximum(np.abs(d), 1e-12), 0.0, 1.0)
            if axis == 2 and self.ports and hit.any():
                at = starts + moves * tw[:, None]
                out = hit & self.in_port(at[:, 0], at[:, 1], margin)
                through = np.where(out, np.where(d > 0, 1, -1), 0)
                hit &= ~out
            t = np.where(hit, np.minimum(t, tw), t)
        return t, through

    def wall_push(self, p: np.ndarray, radius: float):
        """If a sphere at p overlaps a wall: (inward normal, depth). Otherwise None."""
        if self.wall_room(p) >= radius:
            return None
        for axis in (0, 2):
            if axis == 2 and self.in_port(p[0], p[1], radius):
                continue
            for room, side in ((p[axis], 1.0), (self.size - p[axis], -1.0)):
                if room < radius:
                    n = np.zeros(3)
                    n[axis] = side
                    return n, radius - float(room)
        return None

    def distance(self, a: np.ndarray, b: np.ndarray) -> float | np.ndarray:
        return np.linalg.norm(self.delta(a, b), axis=-1)

    def random_point(self, rng: np.random.Generator, low: float | None = None,
                     high: float | None = None) -> np.ndarray:
        """A random point over the base, at an altitude between low and high
        (by default, the middle of the flying height)."""
        lo = 0.3 * self.ceiling if low is None else low
        hi = 0.65 * self.ceiling if high is None else high
        edge = WALL_MARGIN if self.walls else 0.0
        x, z = rng.uniform(edge, self.size - edge, size=2)
        return np.array([x, rng.uniform(lo, hi), z])
