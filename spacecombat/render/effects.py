"""Visual effects driven by game events: explosion debris, blast rings, hit sparks.

Purely cosmetic and client-side, so on a LAN each machine makes its own
from the same events.
"""
from __future__ import annotations

import numpy as np

from ..sim.arena import Arena
from ..sim.events import Hit, Impact, Killed, MissileGone
from .models import CAPITAL, CRAFT_MODELS, DART, PALETTE
from .wire import WireRenderer

WHITE = (255, 255, 255)
CAPITAL_BLASTS = (-220.0, -110.0, 0.0, 110.0, 220.0)    # explosions along a capital ship's hull


def _rotate(v: np.ndarray, axis: np.ndarray, angle: np.ndarray) -> np.ndarray:
    """Rodrigues rotation of many vectors, each about its own unit axis."""
    c, s = np.cos(angle)[:, None], np.sin(angle)[:, None]
    dot = np.einsum("ij,ij->i", axis, v)[:, None]
    return v * c + np.cross(axis, v) * s + axis * dot * (1 - c)


class Particles:
    """Spinning, fading line segments (debris and sparks share this)."""

    def __init__(self):
        self.center = np.zeros((0, 3))
        self.half0 = np.zeros((0, 3))
        self.axis = np.zeros((0, 3))
        self.spin = np.zeros(0)
        self.vel = np.zeros((0, 3))
        self.age = np.zeros(0)
        self.life = np.zeros(0)
        self.colors: list[tuple] = []

    def add(self, center, half, vel, spin, axis, life, color) -> None:
        n = len(center)
        self.center = np.vstack((self.center, center))
        self.half0 = np.vstack((self.half0, half))
        self.vel = np.vstack((self.vel, vel))
        self.spin = np.append(self.spin, spin)
        self.axis = np.vstack((self.axis, axis))
        self.age = np.append(self.age, np.zeros(n))
        self.life = np.append(self.life, life)
        self.colors += [color] * n

    def update(self, dt: float, arena: Arena) -> None:
        if len(self.age) == 0:
            return
        self.center = arena.wrap(self.center + self.vel * dt)
        self.age += dt
        keep = self.age < self.life
        if not keep.all():
            self.center, self.half0, self.vel = self.center[keep], self.half0[keep], self.vel[keep]
            self.spin, self.axis, self.age, self.life = (self.spin[keep], self.axis[keep],
                                                         self.age[keep], self.life[keep])
            self.colors = [c for c, k in zip(self.colors, keep) if k]

    def draw(self, surf, wire: WireRenderer) -> None:
        if len(self.age) == 0:
            return
        halves = _rotate(self.half0, self.axis, self.spin * self.age)
        alpha = np.clip(1.0 - self.age / self.life, 0.0, 1.0)
        wire.draw_segments(surf, self.center, halves, self.colors, alpha)


def _unit_rows(rng, n):
    v = rng.normal(size=(n, 3))
    return v / np.linalg.norm(v, axis=1, keepdims=True)


class Effects:
    def __init__(self, arena: Arena, seed: int = 3):
        self.arena = arena
        self.rng = np.random.default_rng(seed)
        self.debris = Particles()
        self.rings: list[list] = []     # [center, age, life, color]

    def handle(self, events, ships: dict) -> None:
        for e in events:
            if isinstance(e, Killed):
                ship = ships.get(e.victim_id)
                color = PALETTE[ship.color] if ship else WHITE
                if ship is not None and ship.is_capital:
                    self.explode_capital(e.pos, e.R, color)
                else:
                    self.explode(e.pos, e.R, e.vel, color,
                                 model=CRAFT_MODELS[ship.craft] if ship is not None else DART)
            elif isinstance(e, Hit):
                self.sparks(e.pos, {"laser": 6, "ram": 14, "missile": 30}.get(e.kind, 8))
            elif isinstance(e, (MissileGone, Impact)):
                self.sparks(e.pos, 10 if isinstance(e, MissileGone) else 5)

    def explode_capital(self, pos, R, color) -> None:
        """A capital ship going up all at once (the finale stages it instead)."""
        self.break_up(pos, R, color)
        for z in CAPITAL_BLASTS:
            self.hull_blast(pos, R, color, z)

    def break_up(self, pos, R, color) -> None:
        """A capital ship's hull flies apart."""
        self.explode(np.asarray(pos, float), R, np.zeros(3), color, model=CAPITAL,
                     spread=(20, 90), life=(4.0, 7.0))

    def hull_blast(self, pos, R, color, z: float) -> None:
        """One explosion on a capital ship's hull, z along its length."""
        p = self.arena.wrap(np.asarray(pos, float) + R[2] * z + self.rng.normal(size=3) * 25)
        self.explode(p, R, np.zeros(3), color)
        self.rings.append([p, 0.0, 1.6, color])

    def explode(self, pos, R, vel, color, model=DART, spread=(40, 160), life=(1.8, 3.2)) -> None:
        """Break the ship's wireframe into tumbling segments plus a white burst."""
        rng = self.rng
        a = model.verts[model.edges[:, 0]] @ R
        b = model.verts[model.edges[:, 1]] @ R
        mid = (a + b) / 2
        n = len(mid)
        out = mid / np.maximum(np.linalg.norm(mid, axis=1, keepdims=True), 1e-6)
        speed = rng.uniform(*spread, size=(n, 1))
        self.debris.add(self.arena.wrap(pos + mid), (b - a) / 2, vel * 0.35 + out * speed,
                        rng.uniform(-6, 6, size=n) * (40 / spread[0]) ** 0.5, _unit_rows(rng, n),
                        rng.uniform(*life, size=n), color)
        m = 40
        dirs = _unit_rows(rng, m)
        self.debris.add(np.repeat(pos[None, :], m, axis=0), dirs * rng.uniform(2, 8, (m, 1)),
                        vel * 0.2 + dirs * rng.uniform(150, 450, (m, 1)),
                        np.zeros(m), dirs, rng.uniform(0.5, 1.2, size=m), WHITE)
        self.rings.append([np.array(pos, float), 0.0, 0.7, color])

    def sparks(self, pos, count: int) -> None:
        rng = self.rng
        dirs = _unit_rows(rng, count)
        self.debris.add(np.repeat(np.asarray(pos, float)[None, :], count, axis=0), dirs * 4,
                        dirs * rng.uniform(80, 260, (count, 1)), np.zeros(count), dirs,
                        rng.uniform(0.15, 0.4, size=count), (255, 240, 180))

    def trail(self, pos, prev_pos) -> None:
        """One exhaust-trail segment from prev_pos to pos (call every frame)."""
        half = self.arena.delta(prev_pos, pos) / 2
        self.debris.add(self.arena.wrap(prev_pos + half)[None, :], half[None, :], np.zeros((1, 3)),
                        np.zeros(1), np.array([[0.0, 0.0, 1.0]]), np.array([0.7]), (255, 170, 70))

    def update(self, dt: float) -> None:
        self.debris.update(dt, self.arena)
        for r in self.rings:
            r[1] += dt
        self.rings = [r for r in self.rings if r[1] < r[2]]

    def draw(self, surf, wire: WireRenderer) -> None:
        self.debris.draw(surf, wire)
        # Blast rings: three expanding great circles.
        for center, age, life, color in self.rings:
            t = age / life
            radius = 15 + 140 * t
            k = 24
            ang = np.linspace(0, 2 * np.pi, k + 1)
            circle = np.column_stack((np.cos(ang), np.sin(ang), np.zeros(k + 1))) * radius
            for perm in ((0, 1, 2), (0, 2, 1), (2, 0, 1)):
                pts = circle[:, perm]
                mids = center + (pts[:-1] + pts[1:]) / 2
                halves = (pts[1:] - pts[:-1]) / 2
                wire.draw_segments(surf, self.arena.wrap(mids), halves, color,
                                   np.full(k, 1.0 - t))
