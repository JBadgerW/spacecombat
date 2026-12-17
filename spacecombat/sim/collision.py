"""Collision tests. All positions go through the arena's wrap-aware delta."""
from __future__ import annotations

import numpy as np

from .arena import Arena


def segments_hit_sphere(arena: Arena, starts: np.ndarray, moves: np.ndarray,
                        center: np.ndarray, radius: float):
    """Swept test for many short segments (start, start + move) against one sphere.

    Returns (hit_mask, t) where t in [0, 1] is how far along each segment the
    closest approach happens. Because the segments are swept, a fast bolt can't
    skip through a ship between ticks.
    """
    rel = arena.delta(starts, center)                       # (N,3) start -> center
    dd = np.einsum("ij,ij->i", moves, moves)
    dd = np.where(dd > 1e-12, dd, 1e-12)
    t = np.clip(np.einsum("ij,ij->i", rel, moves) / dd, 0.0, 1.0)
    miss = rel - moves * t[:, None]
    hit = np.einsum("ij,ij->i", miss, miss) <= radius * radius
    return hit, t


def spheres_overlap(arena: Arena, a: np.ndarray, ra: float, b: np.ndarray, rb: float) -> bool:
    d = arena.delta(a, b)
    return float(d @ d) <= (ra + rb) ** 2
