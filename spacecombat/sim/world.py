"""The game world: every entity in the arena, advanced in fixed time steps.

Pure Python + NumPy (no pygame), so the same World can run in a window, on a
LAN host, or headless inside tests.
"""
from __future__ import annotations

import math

import numpy as np

from ..input.controls import ControlState
from ..math3d import random_rotation
from .arena import Arena
from .collision import spheres_overlap
from .rules import MatchRules, check_end
from .events import Hit, Killed, LaserFired, Respawned
from .ship import Ship
from .weapons import LASER, LaserBank

TICK_RATE = 60
DT = 1.0 / TICK_RATE

RESPAWN_TIME = 3.0
SPAWN_PROTECTION = 2.0
RAM_DAMAGE = 45.0
RAM_COOLDOWN = 1.0
SPAWN_CANDIDATES = 24


class World:
    def __init__(self, arena: Arena | None = None, seed: int | None = None,
                 view_range_fraction: float = 0.45, rules: MatchRules | None = None):
        self.arena = arena or Arena()
        self.rules = rules or MatchRules(score_limit=0)
        self.over = None                 # MatchOver once the match has ended
        self.rng = np.random.default_rng(seed)
        self.view_range = self.arena.size * view_range_fraction
        self.ships: dict[int, Ship] = {}
        self.lasers = LaserBank()
        self.time = 0.0
        self.tick = 0
        self._next_id = 1
        self._ram_cooldowns: dict[tuple[int, int], float] = {}

    # ---- ships ----------------------------------------------------------
    def add_ship(self, name: str, team: int = 0, color: int = 0,
                 pos: np.ndarray | None = None, R: np.ndarray | None = None) -> Ship:
        ship = Ship(
            id=self._next_id, name=name, team=team, color=color,
            pos=self.spawn_point() if pos is None else np.asarray(pos, float),
            R=random_rotation(self.rng) if R is None else np.asarray(R, float),
        )
        self._next_id += 1
        self.ships[ship.id] = ship
        return ship

    def is_enemy(self, a: Ship, b: Ship) -> bool:
        return a.id != b.id and (a.team == 0 or a.team != b.team)

    def enemies_of(self, ship: Ship) -> list[Ship]:
        return [s for s in self.ships.values() if s.alive and self.is_enemy(ship, s)]

    def spawn_point(self, for_ship: Ship | None = None) -> np.ndarray:
        """A random point, chosen to be as far as possible from enemies."""
        others = [s.pos for s in self.ships.values()
                  if s.alive and (for_ship is None or self.is_enemy(for_ship, s))]
        best, best_d = self.arena.random_point(self.rng), -1.0
        if not others:
            return best
        others = np.array(others)
        for _ in range(SPAWN_CANDIDATES):
            p = self.arena.random_point(self.rng)
            d = float(self.arena.distance(p, others).min())
            if d > best_d:
                best, best_d = p, d
        return best

    # ---- targeting ------------------------------------------------------
    def _angle_to(self, ship: Ship, other: Ship) -> float:
        d = self.arena.delta(ship.pos, other.pos)
        n = float(np.linalg.norm(d))
        return math.acos(max(-1.0, min(1.0, float(d @ ship.forward) / n))) if n > 1e-9 else 0.0

    def _target_candidates(self, ship: Ship) -> list[Ship]:
        """Enemies in view, closest to the crosshair first (or all, nearest first)."""
        enemies = self.enemies_of(ship)
        near = [e for e in enemies if self.arena.distance(ship.pos, e.pos) <= self.view_range]
        if near:
            return sorted(near, key=lambda e: self._angle_to(ship, e))
        return sorted(enemies, key=lambda e: float(self.arena.distance(ship.pos, e.pos)))

    def _update_target(self, ship: Ship, ctl: ControlState) -> None:
        pressed = ctl.target_cycle and not ship.cycle_held
        ship.cycle_held = ctl.target_cycle
        if ctl.select_target:
            chosen = self.ships.get(ctl.select_target)
            if chosen is not None and chosen.alive and self.is_enemy(ship, chosen):
                ship.target_id = chosen.id
                return
        cur = self.ships.get(ship.target_id)
        valid = cur is not None and cur.alive and self.is_enemy(ship, cur)
        if pressed or not valid:
            cands = self._target_candidates(ship)
            if not cands:
                ship.target_id = 0
            elif pressed and valid and cur in cands:
                ship.target_id = cands[(cands.index(cur) + 1) % len(cands)].id
            else:
                ship.target_id = cands[0].id

    # ---- damage ---------------------------------------------------------
    def damage(self, ship: Ship, amount: float, attacker_id: int, pos, kind: str, events: list) -> None:
        if not ship.alive or ship.invulnerable > 0:
            return
        ship.shields -= amount
        ship.since_hit = 0.0
        ship.last_hit_time = self.time
        if attacker_id:
            ship.last_attacker = attacker_id
        events.append(Hit(ship.id, attacker_id, amount, np.array(pos, float), kind))
        if ship.shields <= 0:
            self._kill(ship, attacker_id, kind, events)

    def _kill(self, ship: Ship, killer_id: int, kind: str, events: list) -> None:
        ship.alive = False
        ship.shields = 0.0
        ship.respawn_timer = RESPAWN_TIME
        ship.deaths += 1
        killer = self.ships.get(killer_id)
        if killer is not None and killer is not ship:
            killer.kills += 1
        events.append(Killed(ship.id, killer_id, ship.pos.copy(), ship.R.copy(), ship.velocity, kind))
        ship.snap()

    def respawn(self, ship: Ship, events: list) -> None:
        ship.pos = self.spawn_point(ship)
        ship.R = random_rotation(self.rng)
        ship.alive = True
        ship.shields = ship.spec.max_shields
        ship.invulnerable = SPAWN_PROTECTION
        ship.since_hit = 99.0
        ship.throttle = 0.5
        ship.ang_vel[:] = 0.0
        ship.fire_cooldown = 0.0
        ship.target_id = 0
        ship.snap()
        events.append(Respawned(ship.id))

    # ---- the tick -------------------------------------------------------
    def _fire(self, ship: Ship, events: list) -> None:
        muzzle = np.array(LASER.muzzles[ship.cannon])
        ship.cannon = (ship.cannon + 1) % len(LASER.muzzles)
        pos = self.arena.wrap(ship.pos + muzzle @ ship.R)
        vel = ship.forward * (LASER.speed + ship.speed)
        self.lasers.add(pos, vel, ship.id, ship.team)
        ship.fire_cooldown = LASER.cooldown
        events.append(LaserFired(ship.id, pos))

    def step(self, inputs: dict[int, ControlState], dt: float = DT) -> list:
        """Advance one tick and return the events that happened.

        Once the match is over the world stands still.
        """
        events: list = []
        if self.over:
            return events
        idle = ControlState()
        ships = list(self.ships.values())

        for ship in ships:
            if not ship.alive:
                ship.snap()
                ship.respawn_timer -= dt
                if ship.respawn_timer <= 0:
                    self.respawn(ship, events)
                continue
            ctl = inputs.get(ship.id, idle)
            self._update_target(ship, ctl)
            ship.step(ctl, dt, self.arena)

            ship.fire_cooldown = max(0.0, ship.fire_cooldown - dt)
            ship.invulnerable = max(0.0, ship.invulnerable - dt)
            ship.since_hit += dt
            if ship.since_hit >= ship.spec.regen_delay:
                ship.shields = min(ship.spec.max_shields, ship.shields + ship.spec.shield_regen * dt)
            if ctl.fire and ship.fire_cooldown <= 0:
                self._fire(ship, events)

        for owner, target, pos in self.lasers.step(dt, self.arena, ships):
            self.damage(target, LASER.damage, owner, pos, "laser", events)

        self._ram_checks(ships, dt, events)

        self.time += dt
        self.tick += 1
        over = check_end(self)
        if over:
            self.over = over
            events.append(over)
        return events

    def _ram_checks(self, ships: list[Ship], dt: float, events: list) -> None:
        for key in list(self._ram_cooldowns):
            self._ram_cooldowns[key] -= dt
            if self._ram_cooldowns[key] <= 0:
                del self._ram_cooldowns[key]
        alive = [s for s in ships if s.alive]
        for i, a in enumerate(alive):
            for b in alive[i + 1:]:
                key = (a.id, b.id)
                if key in self._ram_cooldowns:
                    continue
                if spheres_overlap(self.arena, a.pos, a.spec.radius, b.pos, b.spec.radius):
                    self._ram_cooldowns[key] = RAM_COOLDOWN
                    mid = self.arena.wrap(a.pos + self.arena.delta(a.pos, b.pos) / 2)
                    self.damage(a, RAM_DAMAGE, b.id, mid, "ram", events)
                    self.damage(b, RAM_DAMAGE, a.id, mid, "ram", events)
