"""Asteroids (a match option): a field of tumbling rocks.

They're indestructible cover. Lasers and missiles stop on them, they break
missile locks and turret aim, and bots can't see or shoot through them.
Flying into one bounces you off with some damage.

A rock's motion is a fixed function of time (straight drift plus a steady
tumble), so LAN clients get the field once, when the match starts, and work
out where every rock is themselves.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .arena import Arena


@dataclass(frozen=True)
class AsteroidSpec:
    count: int = 30
    min_radius: float = 40.0
    max_radius: float = 170.0
    max_drift: float = 18.0         # units / second
    max_spin: float = 0.4           # radians / second
    crash_damage: float = 35.0      # flying into one (then you bounce off)
    lane_clearance: float = 320.0   # kept this far (plus their radius) from capital-ship lanes


class AsteroidField:
    def __init__(self, p0, vel, radius, axis, spin, seed):
        self.p0 = np.asarray(p0, float).reshape(-1, 3)
        self.vel = np.asarray(vel, float).reshape(-1, 3)
        self.radius = np.asarray(radius, float).reshape(-1)
        self.axis = np.asarray(axis, float).reshape(-1, 3)
        self.spin = np.asarray(spin, float).reshape(-1)
        self.seed = np.asarray(seed, int).reshape(-1)

    def __len__(self) -> int:
        return len(self.radius)

    def positions(self, t: float, arena: Arena) -> np.ndarray:
        return arena.wrap(self.p0 + self.vel * t)

    def rotation(self, i: int, t: float) -> np.ndarray:
        """Orientation of rock i at time t (rows: right, up, forward)."""
        k = self.axis[i]
        a = self.spin[i] * t
        K = np.array([[0, -k[2], k[1]], [k[2], 0, -k[0]], [-k[1], k[0], 0]])
        return (np.eye(3) + np.sin(a) * K + (1 - np.cos(a)) * (K @ K)).T

    # ---- making one -------------------------------------------------------
    @staticmethod
    def generate(rng: np.random.Generator, arena: Arena, spec: AsteroidSpec,
                 lanes: list[tuple[float, float]] = ()) -> "AsteroidField":
        """Rocks that don't overlap each other. `lanes` are capital-ship lanes
        as (x, y) lines running along z: rocks stay clear of them and drift
        only along z, so they never cross one."""
        L = arena.size
        p0, radius = [], []
        for _ in range(spec.count):
            r = float(rng.uniform(0, 1) ** 2 * (spec.max_radius - spec.min_radius) + spec.min_radius)
            for _try in range(60):
                p = arena.random_point(rng)
                ok = all(float(arena.distance(p, q)) > r + rq + 120 for q, rq in zip(p0, radius))
                for (x, y) in lanes:
                    dx = (p[0] - x + L / 2) % L - L / 2
                    dy = (p[1] - y + L / 2) % L - L / 2
                    ok = ok and (dx * dx + dy * dy) ** 0.5 > spec.lane_clearance + r
                if ok:
                    break
            else:
                continue
            p0.append(p)
            radius.append(r)
        n = len(p0)
        vel = rng.normal(size=(n, 3))
        if lanes:
            vel[:, :2] = 0.0
        vel /= np.maximum(np.linalg.norm(vel, axis=1, keepdims=True), 1e-9)
        vel *= rng.uniform(0.2, 1.0, size=(n, 1)) * spec.max_drift
        axis = rng.normal(size=(n, 3))
        axis /= np.linalg.norm(axis, axis=1, keepdims=True)
        spin = rng.uniform(-1, 1, size=n) * spec.max_spin
        seed = rng.integers(0, 1 << 30, size=n)
        return AsteroidField(np.array(p0).reshape(-1, 3), vel, radius, axis, spin, seed)

    # ---- LAN ----------------------------------------------------------------
    def to_wire(self) -> list:
        return [[[round(float(x), 2) for x in self.p0[i]], [round(float(x), 3) for x in self.vel[i]],
                 round(float(self.radius[i]), 2), [round(float(x), 5) for x in self.axis[i]],
                 round(float(self.spin[i]), 5), int(self.seed[i])] for i in range(len(self))]

    @staticmethod
    def from_wire(w: list) -> "AsteroidField":
        if not w:
            return AsteroidField(np.zeros((0, 3)), np.zeros((0, 3)), [], np.zeros((0, 3)), [], [])
        cols = list(zip(*w))
        return AsteroidField(np.array(cols[0]), np.array(cols[1]), cols[2], np.array(cols[3]),
                             cols[4], cols[5])


def segments_vs_spheres(arena: Arena, starts: np.ndarray, moves: np.ndarray,
                        centers: np.ndarray, radii: np.ndarray, pad: float = 0.0):
    """Many segments against many spheres at once.

    Returns (hit (N,), t (N,), which (N,)): whether each segment touches any
    sphere, how far along the first contact is (0..1), and which sphere.
    """
    n = len(starts)
    if n == 0 or len(centers) == 0:
        return np.zeros(n, bool), np.ones(n), np.full(n, -1)
    rel = arena.delta(starts[:, None, :], centers[None, :, :])          # (N, M, 3)
    dd = np.maximum(np.einsum("ij,ij->i", moves, moves), 1e-12)[:, None]
    proj = np.einsum("nmk,nk->nm", rel, moves) / dd
    t_close = np.clip(proj, 0.0, 1.0)
    miss = rel - moves[:, None, :] * t_close[..., None]
    rr = (radii[None, :] + pad) ** 2
    touch = np.einsum("nmk,nmk->nm", miss, miss) <= rr
    # Entry point: solve |rel - move t| = r for the smaller root (or 0 if inside).
    c = np.einsum("nmk,nmk->nm", rel, rel) - rr
    disc = np.maximum(proj * proj - c / dd, 0.0)
    t_in = np.where(c <= 0, 0.0, np.clip(proj - np.sqrt(disc), 0.0, 1.0))
    t_in = np.where(touch, t_in, np.inf)
    which = np.argmin(t_in, axis=1)
    t = t_in[np.arange(n), which]
    hit = np.isfinite(t)
    return hit, np.where(hit, t, 1.0), np.where(hit, which, -1)
