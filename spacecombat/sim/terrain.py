"""The enemy base: the ground, the structures standing on it, and its guns.

Structures are boxes standing on the ground: tall thin towers and low wide
bunkers. They're indestructible. Lasers and missiles stop on them (and on the
ground), they block missile locks and line of sight, and flying into one, or
into the ground, bounces you off and costs shields: a scrape a little, a
head-on hit a lot.

In an arena with a roof some structures, and some guns, hang from it instead.

Ground guns are Ships of kind "gun" (so targeting, radar, hits, missiles and
scoring all treat them like any other enemy): they don't move, they shoot at
any pilot in range they can see, and they're rebuilt a while after being
destroyed. They belong to the base (GUN_TEAM), which is every pilot's enemy.

The layout comes from the match's random seed on the host and is sent to LAN
clients whole (to_wire / from_wire), like everything else they draw.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

GUN_TEAM = -1          # the base's own "team": hostile to every pilot, never to itself
GUN_COLOR = 6          # palette index (orange)


@dataclass(frozen=True)
class TerrainSpec:
    towers: int = 30                     # tall, thin structures ...
    tower_half: tuple = (20.0, 38.0)     # ... this wide (half width) ...
    tower_height: tuple = (120.0, 330.0)  # ... and this tall
    bunkers: int = 22                    # low, wide structures
    bunker_half: tuple = (55.0, 120.0)
    bunker_height: tuple = (30.0, 85.0)
    hanging: float = 0.0                 # under a roof: this fraction of structures and guns hangs from it
    gap: float = 150.0                   # at least this much open ground between structures
    keep_clear: float = 480.0            # no structures this close to a team base
    crash_damage: float = 15.0           # hitting the ground or a structure: a scrape ...
    crash_severe: float = 45.0           # ... plus up to this much more, head on
    clearance: float = 10.0              # a ship's belly is this far below its centre


@dataclass(frozen=True)
class GunSpec:
    count: int = 10                      # ground guns on the base
    on_bunkers: float = 0.6              # fraction that sit on bunker roofs (others on the ground)
    radius: float = 22.0                 # body (ramming, missile fuse)
    hp: float = 48.0                     # four laser hits, or a missile
    range: float = 1100.0
    cooldown: float = 1.7                # seconds between shots
    damage: float = 6.0
    error: float = 0.07                  # radians of aiming scatter
    bolt_speed: float = 1700.0
    rebuild: float = 120.0               # seconds after being destroyed

    def ship_spec(self):
        from .ship import ShipSpec
        return ShipSpec(min_speed=0.0, max_speed=0.0, yaw_rate=0.0, pitch_rate=0.0, max_climb=0.0,
                        radius=self.radius, max_shields=self.hp, shield_regen=0.0, regen_delay=1e9)


class Terrain:
    """Every structure, as axis-aligned boxes: centres (N,3) and half sizes (N,3).
    A box stands on the ground, so its centre's height is its half height,
    or hangs from the roof."""

    def __init__(self, center: np.ndarray | None = None, half: np.ndarray | None = None,
                 kind: np.ndarray | None = None):
        self.center = np.zeros((0, 3)) if center is None else np.asarray(center, float).reshape(-1, 3)
        self.half = np.zeros((0, 3)) if half is None else np.asarray(half, float).reshape(-1, 3)
        self.kind = (np.zeros(len(self.center), int) if kind is None
                     else np.asarray(kind, int).reshape(-1))     # 0 tower, 1 bunker

    def __len__(self) -> int:
        return len(self.center)

    def top(self, k: int) -> float:
        return float(self.center[k, 1] + self.half[k, 1])

    def bottom(self, k: int) -> float:
        return float(self.center[k, 1] - self.half[k, 1])

    def hangs(self, k: int) -> bool:
        return self.bottom(k) > 1.0

    # ---- building -----------------------------------------------------------
    @staticmethod
    def generate(rng: np.random.Generator, arena, spec: TerrainSpec,
                 keep_out: list[tuple[float, float, float]] = (),
                 lanes: list[tuple[float, float]] = ()) -> "Terrain":
        """A random layout. keep_out: (x, z, radius) circles left open (team bases);
        lanes: (x, half width) strips left open from north to south (moving carriers)."""
        centers, halves, kinds = [], [], []
        L = arena.size
        plan = [(0, spec.towers, spec.tower_half, spec.tower_height),
                (1, spec.bunkers, spec.bunker_half, spec.bunker_height)]
        for kind, count, half_range, height_range in plan:
            for _ in range(count):
                for _attempt in range(40):
                    hx = float(rng.uniform(*half_range))
                    hz = hx * float(rng.uniform(0.85, 1.15) if kind == 0 else rng.uniform(0.5, 1.4))
                    h = float(rng.uniform(*height_range))
                    x, z = rng.uniform(0.0, L, size=2)
                    # (No random number is drawn without a roof: old seeds keep their layouts.)
                    up = arena.roof and spec.hanging > 0 and rng.random() < spec.hanging
                    c = np.array([x, arena.ceiling - h / 2 if up else h / 2, z])
                    hv = np.array([hx, h / 2, hz])
                    if _fits(arena, c, hv, centers, halves, spec.gap, keep_out, lanes):
                        centers.append(c)
                        halves.append(hv)
                        kinds.append(kind)
                        break
        return Terrain(np.array(centers) if centers else None, np.array(halves) if halves else None,
                       np.array(kinds, int) if kinds else None)

    def gun_sites(self, rng: np.random.Generator, arena, spec: GunSpec,
                  keep_out: list[tuple[float, float, float]] = (),
                  lanes: list[tuple[float, float]] = (), hanging: float = 0.0) -> list[tuple]:
        """Where the guns go: on bunkers, and out on the open ground (or roof).
        Returns (position, whether it hangs upside down)."""
        sites = []
        bunkers = [k for k in range(len(self)) if self.kind[k] == 1]
        rng.shuffle(bunkers)
        on_roofs = min(len(bunkers), int(round(spec.count * spec.on_bunkers)))
        for k in bunkers[:on_roofs]:
            c = self.center[k]
            up = self.hangs(k)
            y = self.bottom(k) - spec.radius * 0.6 if up else self.top(k) + spec.radius * 0.6
            sites.append((np.array([c[0], y, c[2]]), up))
        while len(sites) < spec.count:
            up = arena.roof and hanging > 0 and bool(rng.random() < hanging)
            y = arena.ceiling - spec.radius * 0.6 if up else spec.radius * 0.6
            for _attempt in range(40):
                p = arena.random_point(rng, y, y)
                if (self.clear(arena, p, spec.radius + 60)
                        and all(float(np.linalg.norm(arena.delta(p, q))) > 300 for q, _ in sites)
                        and all(np.hypot(*arena.delta(p, np.array([x, p[1], z]))[[0, 2]]) > r
                                for x, z, r in keep_out)
                        and not in_lane(arena, p, lanes, spec.radius)):
                    break
            sites.append((p, up))
        return sites

    def to_wire(self) -> list:
        return [[round(float(v), 1) for v in (*c, *h)] + [int(k)]
                for c, h, k in zip(self.center, self.half, self.kind)]

    @staticmethod
    def from_wire(w: list) -> "Terrain":
        if not w:
            return Terrain()
        a = np.array(w, float)
        return Terrain(a[:, 0:3], a[:, 3:6], a[:, 6].astype(int))

    # ---- queries ----------------------------------------------------------------
    def clear(self, arena, pos: np.ndarray, margin: float) -> bool:
        """True if pos is at least `margin` from every structure."""
        if not len(self):
            return True
        rel = arena.delta(self.center, pos)
        gap = np.linalg.norm(rel - np.clip(rel, -self.half, self.half), axis=1)
        return bool((gap > margin).all())

    def push_out(self, arena, pos: np.ndarray, radius: float):
        """If a sphere at pos overlaps a structure: (index, outward normal, depth).
        Otherwise None."""
        if not len(self):
            return None
        # Box centre -> point. (Nothing stands near a port, so walls need no delta.)
        rel = pos - self.center if arena.walls else arena.delta(self.center, pos)
        d = rel - np.clip(rel, -self.half, self.half)              # nearest box point -> point
        dist = np.linalg.norm(d, axis=1)
        k = int(np.argmin(dist))
        if dist[k] >= radius:
            return None
        if dist[k] > 1e-6:
            return k, d[k] / dist[k], radius - float(dist[k])
        # The centre is inside the box: out through the nearest face.
        room = self.half[k] - np.abs(rel[k])
        axis = int(np.argmin(room))
        n = np.zeros(3)
        n[axis] = 1.0 if rel[k, axis] >= 0 else -1.0
        return k, n, float(room[axis]) + radius

    def segment_hits(self, arena, starts: np.ndarray, moves: np.ndarray, margin: float = 0.0,
                     ground: bool = True):
        """Swept test of many segments (start, start + move) against every
        structure (grown by `margin`) and, if `ground`, the ground plane and
        any roof and walls.

        Returns (hit (M,), t (M,), index (M,)): t in [0, 1] is how far along
        each segment it first touches something; index is the structure it
        touches, or -1 for the ground, roof or a wall (or no hit).
        """
        m = len(starts)
        t = np.full(m, np.inf)
        idx = np.full(m, -1)
        if ground:
            y0, dy = starts[:, 1] - margin, moves[:, 1]
            below = y0 + dy < 0
            tg = np.where(y0 <= 0, 0.0, y0 / np.where(np.abs(dy) > 1e-12, -dy, 1e-12))
            t = np.where(below, np.clip(tg, 0.0, 1.0), t)
            if arena.roof:
                left = arena.ceiling - margin - starts[:, 1]
                tr = np.where(left <= 0, 0.0, left / np.where(np.abs(dy) > 1e-12, dy, 1e-12))
                t = np.where(dy > left, np.minimum(t, np.clip(tr, 0.0, 1.0)), t)
            if arena.walls:
                t = np.minimum(t, arena.wall_times(starts, moves, margin)[0])
        if len(self) and m:
            if arena.walls:                                                   # (M,N,3) centre -> start
                rel = starts[:, None, :] - self.center[None, :, :]
            else:
                rel = arena.delta(self.center[None, :, :], starts[:, None, :])
            tk, k = self._box_hits(rel, moves, margin)
            closer = tk < t
            t, idx = np.where(closer, tk, t), np.where(closer, k, idx)
            end = starts[:, 2] + moves[:, 2]
            if arena.ports and ((end < 0.0) | (end > arena.size)).any():     # what's beyond a port?
                through = arena.wall_times(starts, moves, 0.0)[1]
                on = np.nonzero(through)[0]
                if len(on):
                    rel = rel[on]
                    rel[:, :, 2] -= through[on, None] * arena.size
                    tk, k = self._box_hits(rel, moves[on], margin)
                    closer = tk < t[on]
                    t[on[closer]], idx[on[closer]] = tk[closer], k[closer]
        hit = np.isfinite(t)
        return hit, np.where(hit, t, 1.0), idx

    def _box_hits(self, rel: np.ndarray, moves: np.ndarray, margin: float):
        """(t, index) of the first structure each segment meets (t infinite if none).
        rel (M,N,3): from each structure's centre to each segment's start."""
        half = self.half[None, :, :] + margin
        mv = moves[:, None, :]
        mv = np.where(np.abs(mv) > 1e-12, mv, 1e-12)
        t1 = (-half - rel) / mv
        t2 = (half - rel) / mv
        tmin = np.minimum(t1, t2).max(axis=2)
        tmax = np.maximum(t1, t2).min(axis=2)
        hit = (tmax >= np.maximum(tmin, 0.0)) & (tmin <= 1.0)
        tb = np.where(hit, np.maximum(tmin, 0.0), np.inf)
        k = np.argmin(tb, axis=1)
        return tb[np.arange(len(moves)), k], k

    def line_clear(self, arena, a: np.ndarray, b: np.ndarray) -> bool:
        """True if nothing (no structure, not the ground) blocks the line a -> b."""
        hit, _, _ = self.segment_hits(arena, a[None, :], arena.delta(a, b)[None, :])
        return not bool(hit[0])


def in_lane(arena, pos: np.ndarray, lanes, margin: float = 0.0) -> bool:
    """True if pos is in (or within `margin` of) a carrier's lane: (x, half width)."""
    return any(abs(arena.delta(np.array([x, 0.0, 0.0]), pos)[0]) < half + margin for x, half in lanes)


def _fits(arena, c, hv, centers, halves, gap, keep_out, lanes=()) -> bool:
    if arena.walls and arena.wall_room(c) - max(hv[0], hv[2]) < gap:
        return False                                 # leave room to fly between it and the wall
    if in_lane(arena, c, lanes, hv[0]):
        return False
    for x, z, r in keep_out:
        d = arena.delta(c, np.array([x, c[1], z]))
        if np.hypot(max(0.0, abs(d[0]) - hv[0]), max(0.0, abs(d[2]) - hv[2])) < r:
            return False
    if not centers:
        return True
    d = np.abs(arena.delta(np.array(centers), c))
    room = d - np.array(halves) - hv
    # Two boxes are too close unless they're `gap` apart along x or z.
    return bool(((room[:, 0] > gap) | (room[:, 2] > gap)).all())
