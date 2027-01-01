"""The victory scene: a carrier's destruction replayed in slow motion.

While a Team Bases match is on, a Recorder keeps the last moments exactly as
this machine drew them. When a carrier's destruction ends the match, a Finale
backs up a little, replays the final shot from a camera outside the ship, and
stays on the explosion before the match-over menu opens.

Purely cosmetic: on a LAN every machine records and replays its own view, so
nothing extra crosses the network and everyone sees the scene.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from ..math3d import lerp_rotation, look_rotation
from ..sim.events import Hit, Killed
from .effects import CAPITAL_BLASTS, Effects
from .models import CAPITAL, CRAFT_MODELS, GUN, PALETTE, draw_gun, missile_model

KEEP = 1.5               # seconds of play kept by the recorder
LEAD = 0.8               # game seconds shown before the explosion ...
LEAD_RATE = 0.35         # ... at this fraction of normal speed
BLAST_RATE = (0.2, 0.55)     # speed right after the explosion, easing up to this ...
BLAST_TIME = 4.0         # ... over this many real seconds; then the menu opens
# The chain reaction: (real seconds after the final shot lands, explosions).
# The hull holds together until the last stage.
CHAIN = ((0.0, 1), (0.5, 1), (0.75, 3))
CHAIN_TIME = CHAIN[-1][0]
COAST = 1.2              # after the last recorded moment, ships drift to a stop (game seconds)
CAM_DIST, CAM_HEIGHT = 540.0, 170.0
ORBIT = 0.07             # radians / second the camera drifts round the wreck


@dataclass
class ShipShot:
    pos: np.ndarray
    R: np.ndarray
    speed: float
    kind: str
    team: int
    color: tuple
    flash: bool
    craft: str


@dataclass
class Frame:
    t: float
    ships: dict                  # id -> ShipShot (live ships only)
    bolt_pos: np.ndarray
    bolt_vel: np.ndarray
    bolt_life: np.ndarray
    bolt_owner: list
    missiles: dict               # id -> (pos, dir, speed, owner, craft)
    events: list = field(default_factory=list)


class Recorder:
    def __init__(self):
        self.frames: deque[Frame] = deque()
        self.t = 0.0

    def add(self, dt: float, world, poses: dict, back: float, events: list) -> None:
        """Note what is on screen now. Bolts and missiles are drawn `back`
        seconds behind their simulated positions (between ticks)."""
        self.t += dt
        arena, lz = world.arena, world.lasers
        ships = {s.id: ShipShot(*poses[s.id], s.speed, s.kind, s.team, PALETTE[s.color],
                                world.time - s.last_hit_time < 0.06, s.craft)
                 for s in world.ships.values() if s.alive and not s.gunner}
        missiles = {m.id: (arena.wrap(m.pos - m.velocity * back), m.dir, m.speed, m.owner, m.craft)
                    for m in world.missiles}
        self.frames.append(Frame(self.t, ships, arena.wrap(lz.pos - lz.vel * back) if len(lz) else lz.pos,
                                 lz.vel, lz.life, lz.owner.tolist(), missiles, list(events)))
        while self.t - self.frames[0].t > KEEP:
            self.frames.popleft()


def carrier_killed(events, world) -> Killed | None:
    """The event that destroyed a carrier, if there is one."""
    for e in events:
        if isinstance(e, Killed):
            ship = world.ships.get(e.victim_id)
            if ship is not None and ship.is_capital:
                return e
    return None


class Finale:
    def __init__(self, frames, killed: Killed, world):
        self.frames = list(frames)
        self.world = world
        self.arena = world.arena
        self.killed = killed
        self.end = self.frames[-1].t                 # the explosion
        self.t = max(self.frames[0].t, self.end - LEAD)
        self.next = next(i for i, f in enumerate(self.frames) if f.t >= self.t)   # next frame's events to play
        self.since_blast = 0.0                       # real seconds
        self.exploded = False                        # the final shot has landed
        self.stage = 0                               # how much of CHAIN has gone off
        self.effects = Effects(self.arena)
        self.trails: dict = {}
        self.wreck = np.asarray(killed.pos, float)
        self.up = -1.0 if killed.R[1][1] < 0 else 1.0          # hanging from a roof: look from below
        victim = world.ships[killed.victim_id]
        self.title = f"{victim.name} DESTROYED"
        killer = world.ships.get(killed.killer_id)
        self.credit = f"FINAL SHOT: {killer.name}" if killer is not None and killer.is_pilot else ""
        self.hit = next((e.pos for e in self.frames[-1].events
                         if isinstance(e, Hit) and e.target_id == killed.victim_id), self.wreck)
        # The chain starts where the shot landed and spreads from there.
        along = float(self.arena.delta(self.wreck, self.hit) @ killed.R[2])
        self.blasts = sorted(CAPITAL_BLASTS, key=lambda z: abs(z - along))
        self.blasts[0] = max(CAPITAL_BLASTS[0], min(CAPITAL_BLASTS[-1], along))
        self._place_camera()

    @property
    def done(self) -> bool:
        return self.since_blast >= CHAIN_TIME + BLAST_TIME

    @property
    def broken(self) -> bool:
        """The last of the chain has gone off: the carrier is in pieces."""
        return self.stage >= len(CHAIN)

    # ---- camera -----------------------------------------------------------
    def _shot_from(self) -> np.ndarray | None:
        """Level direction from the carrier to where the final shot came from."""
        before = next((f for f in self.frames if f.t >= self.end - 0.4), self.frames[0])
        source = None
        if self.killed.kind == "missile":
            mine = [m[0] for m in before.missiles.values() if m[3] == self.killed.killer_id]
            source = min(mine, key=lambda p: float(self.arena.distance(p, self.hit)), default=None)
        if source is None and self.killed.killer_id in before.ships:
            source = before.ships[self.killed.killer_id].pos
        if source is None:
            return None
        d = self.arena.delta(self.wreck, source) * np.array([1.0, 0.0, 1.0])
        n = float(np.linalg.norm(d))
        return d / n if n > 1.0 else None

    def _place_camera(self) -> None:
        """Off to one side, so the shot crosses the view; as broadside to the
        carrier as possible, and with nothing in the way."""
        beam = np.asarray(self.killed.R, float)[0]
        shot = self._shot_from()
        if shot is None:
            shot = np.asarray(self.killed.R, float)[2]
        base = math.atan2(shot[0], shot[2])

        def score(angle):
            d = np.array([math.sin(angle), 0.0, math.cos(angle)])
            clear = self.world.line_clear(self._camera_pos(angle), self.wreck + np.array([0.0, 60.0 * self.up, 0.0]))
            return abs(float(d @ beam)) + (2.0 if clear else 0.0)
        self.angle = max((base + s * math.radians(a) for a in (45, 60, 75, 90) for s in (1, -1)), key=score)
        # Look a little toward the shot at first, then settle on the wreck.
        self.lean = shot * 110.0

    def _camera_pos(self, angle: float) -> np.ndarray:
        off = np.array([math.sin(angle) * CAM_DIST, CAM_HEIGHT * self.up, math.cos(angle) * CAM_DIST])
        return self.arena.inside(self.arena.wrap(self.wreck + off), 20.0)

    def view(self) -> tuple[np.ndarray, np.ndarray]:
        pos = self._camera_pos(self.angle + ORBIT * self.since_blast)
        look = self.arena.delta(pos, self.wreck) + self.lean * math.exp(-1.2 * self.since_blast)
        return pos, look_rotation(look)

    # ---- time -------------------------------------------------------------
    def update(self, dt: float) -> list:
        """Advance by dt real seconds; returns the events replayed."""
        if self.exploded:
            self.since_blast += dt
            k = min(1.0, max(0.0, self.since_blast - CHAIN_TIME) / BLAST_TIME)
            step = dt * (BLAST_RATE[0] + (BLAST_RATE[1] - BLAST_RATE[0]) * k)
        else:
            step = dt * LEAD_RATE
        self.t += step
        self.effects.update(step)
        out = []
        while self.next < len(self.frames) and self.frames[self.next].t <= self.t:
            out += self.frames[self.next].events
            self.next += 1
        if self.next >= len(self.frames) and not self.exploded:
            self.exploded = True
        self.effects.handle([e for e in out if e is not self.killed], self.world.ships)
        if self.exploded:
            self._chain()
        return out

    def _chain(self) -> None:
        """Set off the explosions that are due."""
        color = PALETTE[self.world.ships[self.killed.victim_id].color]
        while not self.broken and self.since_blast >= CHAIN[self.stage][0]:
            first = sum(n for _, n in CHAIN[:self.stage])
            for z in self.blasts[first:first + CHAIN[self.stage][1]]:
                self.effects.hull_blast(self.wreck, self.killed.R, color, z)
            self.stage += 1
            if self.broken:
                self.effects.break_up(self.wreck, self.killed.R, color)
                self._blow_turrets()

    def _blow_turrets(self) -> None:
        """The carrier's surviving turrets go up with it."""
        cap = self.world.ships[self.killed.victim_id]
        for s in self.frames[-1].ships.values():
            if s.kind == "turret" and s.team == cap.team:
                self.effects.explode(s.pos, s.R, np.zeros(3), s.color, model=GUN)

    # ---- drawing ----------------------------------------------------------
    def draw(self, surf, wire, draw_bolts, draw_carriers) -> None:
        """Draw the ships, shots and explosions (the caller draws the base)."""
        arena = self.arena
        k = max(0, min(self.next, len(self.frames)) - 1)
        a = self.frames[k]
        b = self.frames[k + 1] if k + 1 < len(self.frames) else None
        ahead = max(0.0, self.t - a.t)
        alpha = min(1.0, ahead / max(b.t - a.t, 1e-6)) if b is not None else 0.0
        # Past the recording, everything coasts on and gently comes to rest.
        coast = COAST * (1.0 - math.exp(-ahead / COAST))
        lost = self.world.ships[self.killed.victim_id]

        carriers = []
        for sid, s in a.ships.items():
            if (self.exploded and sid == lost.id) or (self.broken and s.kind == "turret" and s.team == lost.team):
                continue
            pos, R = s.pos, s.R
            if s.kind != "gun":
                n = b.ships.get(sid) if b is not None else None
                if n is not None:
                    pos = arena.wrap(pos + arena.delta(pos, n.pos) * alpha)
                    if s.kind == "fighter":
                        R = lerp_rotation(R, n.R, alpha)
                elif s.kind == "fighter":            # (carriers are slow: they just stop)
                    pos = arena.wrap(pos + R[2] * s.speed * coast)
                    pos[1] = max(pos[1], 20.0)
                    if arena.roof:
                        pos[1] = min(pos[1], arena.ceiling - 20.0)
            color = (255, 255, 255) if s.flash and not self.exploded else s.color
            if s.kind in ("gun", "turret"):
                draw_gun(wire, surf, pos, R, color)
            elif s.kind == "capital":
                carriers.append((pos, R, color))
            else:
                wire.draw_model(surf, CRAFT_MODELS[s.craft], pos, R, color)

        if self.exploded and not self.broken:        # (dead, so not in the last frame)
            carriers.append((self.wreck, self.killed.R, PALETTE[lost.color]))
        draw_carriers(surf, carriers)

        live = a.bolt_life > ahead
        if live.any():
            draw_bolts(surf, arena.wrap(a.bolt_pos[live] + a.bolt_vel[live] * ahead), a.bolt_vel[live],
                       [o for o, ok in zip(a.bolt_owner, live) if ok])

        now = {}
        for mid, (pos, d, speed, owner, craft) in a.missiles.items():
            n = b.missiles.get(mid) if b is not None else None
            pos = arena.wrap(pos + (arena.delta(pos, n[0]) * alpha if n is not None else d * speed * coast))
            ship = self.world.ships.get(owner)
            wire.draw_model(surf, missile_model(craft), pos, look_rotation(d),
                            PALETTE[ship.color] if ship else (255, 255, 255))
            tail = arena.wrap(pos - d * 7)
            if mid in self.trails:
                self.effects.trail(tail, self.trails[mid])
            now[mid] = tail
        self.trails = now
        self.effects.draw(surf, wire)
