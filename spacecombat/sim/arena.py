"""The arena: the surface of the enemy base, which wraps around at its edges.

The ground is the plane y = 0 and y is altitude. East-west (x) and
north-south (z) wrap like the screen in classic 2D arcade games: fly off one
edge and you come back in over the opposite one. Altitude does not wrap: the
ground is below you and a ceiling is above (see `ceiling` and `band`: in the
band just under the ceiling a ship can climb less and less steeply, and at
the ceiling it levels off). In an arena with a `roof` the ceiling is solid
instead: nothing slows your climb, and you crash into it like the ground.

Horizontal positions always live in [0, size). Every comparison between two
positions MUST go through `delta`, which returns the shortest offset between
them across the wrap (the "minimum-image" rule).
"""
from __future__ import annotations

import numpy as np

WRAP = np.array([True, False, True])      # which axes wrap: x and z, not altitude


class Arena:
    def __init__(self, size: float = 4000.0, ceiling: float = 650.0, band: float = 220.0,
                 roof: bool = False):
        self.size = float(size)
        self.half = self.size / 2.0
        self.ceiling = float(ceiling)
        self.band = float(band)
        self.roof = bool(roof)

    # (wrap and delta run thousands of times a tick, mostly on single points:
    # those get a path that avoids whole-array operations.)
    def wrap(self, p: np.ndarray) -> np.ndarray:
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
        return (np.floor_divide(p, self.size) * WRAP).astype(int)

    def delta(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """Shortest vector from a to b across the wrap. Works on any broadcastable (...,3)."""
        d = b - a
        if d.shape == (3,) and d.dtype == float:
            size, half = self.size, self.half
            d[0] = (d[0] + half) % size - half
            d[2] = (d[2] + half) % size - half
            return d
        return np.where(WRAP, np.mod(d + self.half, self.size) - self.half, d)

    def distance(self, a: np.ndarray, b: np.ndarray) -> float | np.ndarray:
        return np.linalg.norm(self.delta(a, b), axis=-1)

    def random_point(self, rng: np.random.Generator, low: float | None = None,
                     high: float | None = None) -> np.ndarray:
        """A random point over the base, at an altitude between low and high
        (by default, the middle of the flying height)."""
        lo = 0.3 * self.ceiling if low is None else low
        hi = 0.65 * self.ceiling if high is None else high
        x, z = rng.uniform(0.0, self.size, size=2)
        return np.array([x, rng.uniform(lo, hi), z])
