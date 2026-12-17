"""The wrap-around arena: a cube whose opposite faces are joined (a 3-torus).

Leaving through one face brings you back in through the opposite face, like the
screen wrap in classic 2D arcade games. Positions always live in [0, size)^3.

Every comparison between two positions MUST go through `delta`, which returns
the shortest offset between them across the wrap (the "minimum-image" rule).
"""
from __future__ import annotations

import numpy as np


class Arena:
    def __init__(self, size: float = 6000.0):
        self.size = float(size)
        self.half = self.size / 2.0

    def wrap(self, p: np.ndarray) -> np.ndarray:
        w = np.mod(p, self.size)
        # np.mod can return exactly `size` for tiny negative inputs; fold it to 0.
        return np.where(w >= self.size, 0.0, w)

    def crossings(self, p: np.ndarray) -> np.ndarray:
        """How many faces (per axis, signed) an unwrapped position has crossed."""
        return np.floor_divide(p, self.size).astype(int)

    def delta(self, a: np.ndarray, b: np.ndarray) -> np.ndarray:
        """Shortest vector from a to b across the wrap. Works on (3,) or (N,3)."""
        return np.mod(b - a + self.half, self.size) - self.half

    def distance(self, a: np.ndarray, b: np.ndarray) -> float | np.ndarray:
        return np.linalg.norm(self.delta(a, b), axis=-1)

    def random_point(self, rng: np.random.Generator) -> np.ndarray:
        return rng.uniform(0.0, self.size, size=3)
