"""The game world: every entity in the arena, advanced in fixed time steps.

Pure Python + NumPy (no pygame), so the same World can run in a window, on a
LAN host, or headless inside tests.
"""
from __future__ import annotations

import math

import numpy as np

from ..input.controls import ControlState
from ..math3d import look_rotation, random_rotation
from .aim import lead_point
from .arena import Arena
from .asteroids import AsteroidField, segments_vs_spheres
from .capital import hull_centers
from .collision import segments_hit_sphere, spheres_overlap
from .rules import TEAM_COLORS, TEAM_NAMES, MatchRules, check_end, fighters
from .events import (Hit, Impact, Killed, LaserFired, MissileFired, MissileGone, PowerupTaken,
                     Respawned)
from .powerups import KINDS, Powerup
from .ship import Ship
from .tuning import Tuning
from .weapons import LaserBank, Missile, turn_toward

TICK_RATE = 60
DT = 1.0 / TICK_RATE

RESPAWN_TIME = 3.0
SPAWN_PROTECTION = 2.0
RAM_DAMAGE = 45.0
RAM_COOLDOWN = 1.0
SPAWN_CANDIDATES = 24


class World:
    def __init__(self, arena: Arena | None = None, seed: int | None = None,
                 view_range_fraction: float | None = None, rules: MatchRules | None = None,
                 tuning: Tuning | None = None):
        self.tuning = tuning or Tuning()
        self.arena = arena or Arena(self.tuning.arena_size)
        if view_range_fraction is None:
            view_range_fraction = self.tuning.view_range_fraction
        self.rules = rules or MatchRules(score_limit=0)
        self.over = None                 # MatchOver once the match has ended
        self.rng = np.random.default_rng(seed)
        self.view_range = self.arena.size * view_range_fraction
        self.ships: dict[int, Ship] = {}
        self.lasers = LaserBank()
        self.missiles: list[Missile] = []
        self._next_missile = 1
        self.time = 0.0
        self.tick = 0
        self._next_id = 1
        self._ram_cooldowns: dict[tuple[int, int], float] = {}
        self._hull_cache: dict[int, tuple] = {}      # capital id -> (tick, pos, centres)
        self.powerups: list[Powerup] = []
        self.asteroids: AsteroidField | None = None
        self._rock_cache = (-1.0, np.zeros((0, 3)))
        self._powerup_due: list[float] = []          # times at which taken ones reappear
        self._next_powerup = 1

    # ---- ships ----------------------------------------------------------
    def add_ship(self, name: str, team: int = 0, color: int = 0,
                 pos: np.ndarray | None = None, R: np.ndarray | None = None,
                 ship_id: int | None = None, kind: str = "fighter") -> Ship:
        if ship_id is None:
            ship_id = self._next_id
        self._next_id = max(self._next_id, ship_id) + 1
        spec = self.tuning.capital.ship_spec() if kind == "capital" else self.tuning.ship
        ship = Ship(id=ship_id, name=name, team=team, color=color, spec=spec, kind=kind)
        if kind == "capital":
            ship.turret_cd = [0.0] * len(self.tuning.capital.turrets)
        spawn_pos, spawn_R = self._spawn_pose(ship)
        ship.pos = spawn_pos if pos is None else np.asarray(pos, float)
        ship.R = spawn_R if R is None else np.asarray(R, float)
        ship.snap()
        self.ships[ship.id] = ship
        return ship

    def add_capital(self, team: int) -> Ship:
        """A team's capital ship. Red's and Blue's sit half an arena apart and
        cruise in opposite directions, so they never meet."""
        L = self.arena.size
        x = 0.25 * L if team == 1 else 0.75 * L
        heading = 1.0 if team == 1 else -1.0
        fwd = np.array([0.0, 0.0, heading])
        R = np.array([np.cross(np.array([0.0, 1.0, 0.0]), fwd), [0.0, 1.0, 0.0], fwd])
        return self.add_ship(f"{TEAM_NAMES[team]} CARRIER", team=team, color=TEAM_COLORS[team],
                             pos=np.array([x, 0.5 * L, 0.5 * L]), R=R, kind="capital")

    def capital_of(self, team: int) -> Ship | None:
        for s in self.ships.values():
            if s.is_capital and s.team == team:
                return s
        return None

    def fighters(self) -> list[Ship]:
        return fighters(self)

    def hit_spheres(self, ship: Ship, fighter_radius: float):
        """A ship's hit volume: (centres (k,3), radius)."""
        if ship.is_capital:
            cached = self._hull_cache.get(ship.id)
            if cached is None or cached[0] != self.tick or not np.array_equal(cached[1], ship.pos):
                cached = (self.tick, ship.pos.copy(), hull_centers(ship, self.tuning.capital, self.arena))
                self._hull_cache[ship.id] = cached
            return cached[2], self.tuning.capital.hull_radius
        return ship.pos[None, :], fighter_radius

    def remove_ship(self, ship_id: int) -> None:
        """Take a ship out of the match (a player left, or a bot made room)."""
        self.ships.pop(ship_id, None)
        for s in self.ships.values():
            if s.target_id == ship_id:
                s.target_id = 0
                s.lock_progress = 0.0
            if s.last_attacker == ship_id:
                s.last_attacker = 0
        self._ram_cooldowns = {k: v for k, v in self._ram_cooldowns.items() if ship_id not in k}

    def is_enemy(self, a: Ship, b: Ship) -> bool:
        return a.id != b.id and (a.team == 0 or a.team != b.team)

    def enemies_of(self, ship: Ship) -> list[Ship]:
        return [s for s in self.ships.values() if s.alive and self.is_enemy(ship, s)]

    def _spawn_pose(self, ship: Ship) -> tuple[np.ndarray, np.ndarray]:
        """Where a ship (re)appears: beside its team's capital ship if it has
        one (flying the same way), otherwise far from enemies."""
        base = self.capital_of(ship.team) if ship.team and not ship.is_capital else None
        if base is not None and base.alive:
            lo, hi = self.tuning.capital.spawn_side
            for _ in range(12):
                side = float(self.rng.choice([-1.0, 1.0]))
                off = (base.R[0] * side * self.rng.uniform(lo, hi) + base.R[1] * self.rng.uniform(-150, 150)
                       + base.R[2] * self.rng.uniform(-200, 200))
                pos = self.arena.wrap(base.pos + off)
                if self.clear_of_rocks(pos, ship.spec.radius + 60):
                    break
            return pos, base.R.copy()
        return self.spawn_point(ship), random_rotation(self.rng)

    def spawn_point(self, for_ship: Ship | None = None) -> np.ndarray:
        """A random point, chosen to be as far as possible from enemies."""
        others = [s.pos for s in self.ships.values()
                  if s.alive and (for_ship is None or self.is_enemy(for_ship, s))]
        best, best_d = self.arena.random_point(self.rng), -1.0
        for _ in range(20):
            if self.clear_of_rocks(best, 80):
                break
            best = self.arena.random_point(self.rng)
        if not others:
            return best
        others = np.array(others)
        for _ in range(SPAWN_CANDIDATES):
            p = self.arena.random_point(self.rng)
            if not self.clear_of_rocks(p, 80):
                continue
            d = float(self.arena.distance(p, others).min())
            if d > best_d:
                best, best_d = p, d
        return best

    # ---- asteroids ------------------------------------------------------
    def setup_asteroids(self) -> None:
        """Make the match's asteroid field (call after any capital ships exist)."""
        lanes = [(float(s.pos[0]), float(s.pos[1])) for s in self.ships.values() if s.is_capital]
        self.asteroids = AsteroidField.generate(self.rng, self.arena, self.tuning.asteroid, lanes)
        self._rock_cache = (-1.0, np.zeros((0, 3)))
        for s in self.ships.values():                  # nobody starts inside a rock
            if not s.is_capital and not self.clear_of_rocks(s.pos, s.spec.radius + 60):
                s.pos, s.R = self._spawn_pose(s)
                s.snap()

    def rocks(self) -> tuple[np.ndarray, np.ndarray]:
        """Asteroid centres and radii right now ((0,3) and (0,) if none)."""
        if self.asteroids is None or not len(self.asteroids):
            return np.zeros((0, 3)), np.zeros(0)
        if self._rock_cache[0] != self.time:
            self._rock_cache = (self.time, self.asteroids.positions(self.time, self.arena))
        return self._rock_cache[1], self.asteroids.radius

    def clear_of_rocks(self, pos: np.ndarray, margin: float) -> bool:
        centers, radii = self.rocks()
        if not len(radii):
            return True
        return bool((self.arena.distance(pos, centers) > radii + margin).all())

    def line_clear(self, a: np.ndarray, b: np.ndarray) -> bool:
        """True if no asteroid blocks the straight line from a to b."""
        centers, radii = self.rocks()
        if not len(radii):
            return True
        hit, _, _ = segments_vs_spheres(self.arena, a[None, :], self.arena.delta(a, b)[None, :],
                                        centers, radii)
        return not bool(hit[0])

    def _rock_crashes(self, ships: list, events: list) -> None:
        """Ships that fly into a rock bounce off it and take damage."""
        centers, radii = self.rocks()
        if not len(radii):
            return
        dmg = self.tuning.asteroid.crash_damage
        for ship in ships:
            if not ship.alive or ship.is_capital:
                continue
            rel = self.arena.delta(centers, ship.pos)                 # rock -> ship
            d = np.linalg.norm(rel, axis=1)
            k = int(np.argmin(d - radii))
            reach = radii[k] + ship.spec.radius
            if d[k] >= reach:
                continue
            n = rel[k] / max(d[k], 1e-6)
            ship.pos = self.arena.wrap(centers[k] + n * (reach + 1.0))
            f = ship.forward
            if f @ n < 0:                                              # heading in: bounce
                ship.R = look_rotation(f - 2 * (f @ n) * n, ship.R[1])
                ship.ang_vel *= 0.3
            key = (ship.id, -1 - k)
            if key not in self._ram_cooldowns:
                self._ram_cooldowns[key] = 0.5
                self.damage(ship, dmg, 0, self.arena.wrap(centers[k] + n * radii[k]), "asteroid", events)

    # ---- power-ups ------------------------------------------------------
    def setup_powerups(self) -> None:
        """Scatter the match's power-ups (call after any capital ships exist)."""
        self.powerups = []
        self._powerup_due = []
        for _ in range(self.tuning.powerup.count):
            self._place_powerup()

    def _place_powerup(self) -> None:
        spec = self.tuning.powerup
        caps = [s.pos for s in self.ships.values() if s.is_capital]
        pos = self.arena.random_point(self.rng)
        for _ in range(30):
            near_cap = caps and float(self.arena.distance(pos, np.array(caps)).min()) <= spec.clearance
            if not near_cap and self.clear_of_rocks(pos, spec.radius + 30):
                break
            pos = self.arena.random_point(self.rng)
        kind = KINDS[int(self.rng.integers(len(KINDS)))]
        self.powerups.append(Powerup(self._next_powerup, kind, pos))
        self._next_powerup += 1

    def _step_powerups(self, dt: float, events: list) -> None:
        if not self.rules.powerups:
            return
        due = [t for t in self._powerup_due if t > self.time]
        for _ in range(len(self._powerup_due) - len(due)):
            self._place_powerup()
        self._powerup_due = due
        if not self.powerups:
            return
        spec = self.tuning.powerup
        pts = np.array([p.pos for p in self.powerups])
        taken = set()
        for ship in self.ships.values():
            if not ship.alive or ship.is_capital:
                continue
            d = np.linalg.norm(self.arena.delta(ship.pos, pts), axis=1)
            for k in np.nonzero(d <= spec.radius + ship.spec.radius)[0]:
                pu = self.powerups[k]
                if pu.id in taken:
                    continue
                taken.add(pu.id)
                self._apply_powerup(ship, pu.kind)
                events.append(PowerupTaken(ship.id, pu.kind, pu.pos.copy()))
                self._powerup_due.append(self.time + spec.respawn)
        if taken:
            self.powerups = [p for p in self.powerups if p.id not in taken]

    def _apply_powerup(self, ship: Ship, kind: str) -> None:
        if kind == "shield":
            ship.shields = ship.spec.max_shields
        elif kind == "rapid":
            ship.rapid = self.tuning.powerup.rapid_time
        elif kind == "missiles":
            ship.missiles = self.tuning.missile.carried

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
        # Kills count for pilots only: not turret kills, and not the capital ship itself
        # (destroying that wins the match instead).
        if killer is not None and killer is not ship and not killer.is_capital and not ship.is_capital:
            killer.kills += 1
        events.append(Killed(ship.id, killer_id, ship.pos.copy(), ship.R.copy(), ship.velocity, kind))
        ship.snap()

    def respawn(self, ship: Ship, events: list) -> None:
        ship.pos, ship.R = self._spawn_pose(ship)
        ship.alive = True
        ship.shields = ship.spec.max_shields
        ship.invulnerable = SPAWN_PROTECTION
        ship.since_hit = 99.0
        ship.throttle = 0.5
        ship.ang_vel[:] = 0.0
        ship.fire_cooldown = 0.0
        ship.target_id = 0
        ship.missiles = self.tuning.missile.carried
        ship.missile_cooldown = 0.0
        ship.lock_progress = 0.0
        ship.rapid = 0.0
        ship.snap()
        events.append(Respawned(ship.id))

    # ---- the tick -------------------------------------------------------
    def _assisted_aim(self, ship: Ship, muzzle_pos: np.ndarray, shot_speed: float) -> np.ndarray:
        """Bolt direction: straight ahead, or onto an enemy's lead point if it is
        within the pilot's aim-assist cone (the closest such enemy wins)."""
        best, best_angle = ship.forward, ship.aim_assist
        if ship.aim_assist <= 0:
            return best
        reach = shot_speed * self.tuning.laser.life
        for e in self.enemies_of(ship):
            rel = self.arena.delta(muzzle_pos, e.pos)
            if float(rel @ rel) > reach * reach:
                continue
            aim = lead_point(rel, e.velocity, shot_speed)
            n = float(np.linalg.norm(aim))
            if n < 1e-6:
                continue
            d = aim / n
            angle = math.acos(max(-1.0, min(1.0, float(d @ ship.forward))))
            if angle < best_angle:
                best, best_angle = d, angle
        return best

    def _fire(self, ship: Ship, events: list) -> None:
        laser = self.tuning.laser
        muzzle = np.array(laser.muzzles[ship.cannon])
        ship.cannon = (ship.cannon + 1) % len(laser.muzzles)
        pos = self.arena.wrap(ship.pos + muzzle @ ship.R)
        speed = laser.speed + ship.speed
        vel = self._assisted_aim(ship, pos, speed) * speed
        self.lasers.add(pos, vel, ship.id, ship.team, laser.life)
        ship.fire_cooldown = laser.cooldown * (self.tuning.powerup.rapid_factor if ship.rapid > 0 else 1.0)
        events.append(LaserFired(ship.id, pos, vel))

    # ---- missiles ----------------------------------------------------------
    def _update_lock(self, ship: Ship, dt: float, prev_target: int) -> None:
        """Build a lock while the target stays in the cone; lose it if it leaves."""
        target = self.ships.get(ship.target_id)
        if target is None or not target.alive or ship.target_id != prev_target:
            ship.lock_progress = 0.0
            return
        rel = self.arena.delta(ship.pos, target.pos)
        dist = float(np.linalg.norm(rel))
        if dist < 1e-6 or dist > self.tuning.missile.lock_range:
            ship.lock_progress = 0.0
            return
        angle = math.acos(max(-1.0, min(1.0, float(rel @ ship.forward) / dist)))
        cone = self.tuning.missile.keep_cone if ship.lock_progress >= 1.0 else self.tuning.missile.lock_cone
        if angle <= cone and self.line_clear(ship.pos, target.pos):
            ship.lock_progress = min(1.0, ship.lock_progress + dt / self.tuning.missile.lock_time)
        else:
            ship.lock_progress = 0.0

    def _launch_missile(self, ship: Ship, events: list) -> None:
        pos = self.arena.wrap(ship.pos + ship.R[1] * -4.0 + ship.forward * 8.0)
        self.missiles.append(Missile(self._next_missile, ship.id, ship.team, ship.target_id, pos,
                                     ship.forward.copy(), ship.speed + self.tuning.missile.launch_boost))
        self._next_missile += 1
        ship.missiles -= 1
        ship.missile_cooldown = self.tuning.missile.cooldown
        events.append(MissileFired(ship.id, ship.target_id, pos))

    def _step_missiles(self, dt: float, events: list) -> None:
        survivors = []
        for m in self.missiles:
            m.age += dt
            if m.age >= self.tuning.missile.life:
                events.append(MissileGone(m.pos.copy()))
                continue
            m.speed = min(self.tuning.missile.max_speed, m.speed + self.tuning.missile.accel * dt)
            target = self.ships.get(m.target_id)
            if target is not None and target.alive:
                rel = self.arena.delta(m.pos, target.pos)
                aim = lead_point(rel, target.velocity, m.speed)
                n = float(np.linalg.norm(aim))
                if n > 1e-6:
                    m.dir = turn_toward(m.dir, aim / n, self.tuning.missile.turn_rate * dt)
            move = m.dir * m.speed * dt
            centers, radii = self.rocks()
            if len(radii):
                rh, rt, _ = segments_vs_spheres(self.arena, m.pos[None, :], move[None, :], centers, radii)
                if rh[0]:
                    events.append(MissileGone(self.arena.wrap(m.pos + move * rt[0])))
                    continue
            hit_ship, hit_t = None, 2.0
            if m.age >= self.tuning.missile.arm_time:
                for s in self.ships.values():
                    if not s.alive or s.id == m.owner or (m.team and s.team == m.team):
                        continue
                    centers, radius = self.hit_spheres(s, s.spec.radius)
                    for c in centers:
                        hit, t = segments_hit_sphere(self.arena, m.pos[None, :], move[None, :], c,
                                                     radius + self.tuning.missile.fuse)
                        if hit[0] and t[0] < hit_t:
                            hit_ship, hit_t = s, float(t[0])
            if hit_ship is not None:
                hp = self.arena.wrap(m.pos + move * hit_t)
                self.damage(hit_ship, self.tuning.missile.damage, m.owner, hp, "missile", events)
                continue
            m.pos = self.arena.wrap(m.pos + move)
            survivors.append(m)
        self.missiles = survivors
        for s in self.ships.values():
            s.incoming = 0
        for m in self.missiles:
            t = self.ships.get(m.target_id)
            if t is not None:
                t.incoming += 1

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
            if ship.is_capital:
                if ship.alive:
                    ship.step(idle, dt, self.arena)
                    self._turrets(ship, dt, events)
                else:
                    ship.snap()
                continue
            if not ship.alive:
                ship.snap()
                ship.respawn_timer -= dt
                if ship.respawn_timer <= 0:
                    self.respawn(ship, events)
                continue
            ctl = inputs.get(ship.id, idle)
            prev_target = ship.target_id
            self._update_target(ship, ctl)
            ship.step(ctl, dt, self.arena)
            self._update_lock(ship, dt, prev_target)
            ship.missile_cooldown = max(0.0, ship.missile_cooldown - dt)
            launch = ctl.missile and not ship.missile_held
            ship.missile_held = ctl.missile
            if (launch and ship.lock_progress >= 1.0 and ship.missiles > 0
                    and ship.missile_cooldown <= 0):
                self._launch_missile(ship, events)

            ship.fire_cooldown = max(0.0, ship.fire_cooldown - dt)
            ship.rapid = max(0.0, ship.rapid - dt)
            ship.invulnerable = max(0.0, ship.invulnerable - dt)
            ship.since_hit += dt
            if ship.since_hit >= ship.spec.regen_delay:
                ship.shields = min(ship.spec.max_shields, ship.shields + ship.spec.shield_regen * dt)
            if ctl.fire and ship.fire_cooldown <= 0:
                self._fire(ship, events)

        laser = self.tuning.laser
        turret_damage = self.tuning.capital.turret_damage
        blocked: list = []
        rocks = self.rocks() if self.asteroids is not None else None
        for owner, target, pos in self.lasers.step(dt, self.arena, ships, laser.hit_radius,
                                                   lambda s: self.hit_spheres(s, laser.hit_radius),
                                                   blockers=rocks, blocked=blocked):
            shooter = self.ships.get(owner)
            amount = turret_damage if shooter is not None and shooter.is_capital else laser.damage
            if target.is_capital:
                amount *= self.tuning.capital.laser_armor
            self.damage(target, amount, owner, pos, "laser", events)
        for p in blocked:
            events.append(Impact(p))
        self._step_missiles(dt, events)
        self._step_powerups(dt, events)

        self._ram_checks(ships, dt, events)
        self._rock_crashes(ships, events)

        self.time += dt
        self.tick += 1
        over = check_end(self)
        if over:
            self.over = over
            events.append(over)
        return events

    def _turrets(self, cap: Ship, dt: float, events: list) -> None:
        """Each turret shoots at the nearest enemy fighter it can see."""
        spec = self.tuning.capital
        for i, mount in enumerate(spec.turrets):
            cap.turret_cd[i] -= dt
            if cap.turret_cd[i] > 0:
                continue
            mount = np.asarray(mount, float)
            tpos = self.arena.wrap(cap.pos + mount @ cap.R)
            up = cap.R[1] * (1.0 if mount[1] >= 0 else -1.0)
            best, best_d = None, spec.turret_range
            for e in self.enemies_of(cap):
                if e.is_capital:
                    continue
                rel = self.arena.delta(tpos, e.pos)
                d = float(np.linalg.norm(rel))
                if (d < best_d and float(rel @ up) > -0.15 * d     # the hull blocks the rest
                        and self.line_clear(tpos, e.pos)):
                    best, best_d = (e, rel), d
            if best is None:
                cap.turret_cd[i] = 0.2
                continue
            e, rel = best
            aim = lead_point(rel, e.velocity, spec.turret_bolt_speed)
            aim = aim / max(float(np.linalg.norm(aim)), 1e-9) + self.rng.normal(size=3) * spec.turret_error
            vel = aim / float(np.linalg.norm(aim)) * spec.turret_bolt_speed
            self.lasers.add(tpos, vel, cap.id, cap.team, spec.turret_range / spec.turret_bolt_speed + 0.05)
            events.append(LaserFired(cap.id, tpos, vel))
            cap.turret_cd[i] = spec.turret_cooldown * float(self.rng.uniform(0.8, 1.2))

    def _ram_capital(self, ship: Ship, cap: Ship, events: list) -> None:
        """A fighter flying into a capital ship's hull."""
        spec = self.tuning.capital
        reach = spec.length / 2 + spec.hull_radius + ship.spec.radius
        if not spheres_overlap(self.arena, ship.pos, ship.spec.radius, cap.pos, reach - ship.spec.radius):
            return
        centers, radius = self.hit_spheres(cap, 0.0)
        d = np.linalg.norm(self.arena.delta(ship.pos, centers), axis=1)
        k = int(np.argmin(d))
        if d[k] > radius + ship.spec.radius:
            return
        key = (min(ship.id, cap.id), max(ship.id, cap.id))
        if key in self._ram_cooldowns:
            return
        self._ram_cooldowns[key] = RAM_COOLDOWN
        hp = self.arena.wrap(centers[k] + self.arena.delta(centers[k], ship.pos) * (radius / max(d[k], 1e-6)))
        self.damage(ship, spec.ram_damage, cap.id, hp, "ram", events)
        if self.is_enemy(ship, cap):
            self.damage(cap, RAM_DAMAGE, ship.id, hp, "ram", events)

    def _ram_checks(self, ships: list[Ship], dt: float, events: list) -> None:
        for key in list(self._ram_cooldowns):
            self._ram_cooldowns[key] -= dt
            if self._ram_cooldowns[key] <= 0:
                del self._ram_cooldowns[key]
        alive = [s for s in ships if s.alive]
        for i, a in enumerate(alive):
            for b in alive[i + 1:]:
                if a.is_capital or b.is_capital:
                    if not (a.is_capital and b.is_capital):
                        fighter, cap = (b, a) if a.is_capital else (a, b)
                        self._ram_capital(fighter, cap, events)
                    continue
                key = (a.id, b.id)
                if key in self._ram_cooldowns:
                    continue
                if spheres_overlap(self.arena, a.pos, a.spec.radius, b.pos, b.spec.radius):
                    self._ram_cooldowns[key] = RAM_COOLDOWN
                    mid = self.arena.wrap(a.pos + self.arena.delta(a.pos, b.pos) / 2)
                    self.damage(a, RAM_DAMAGE, b.id, mid, "ram", events)
                    self.damage(b, RAM_DAMAGE, a.id, mid, "ram", events)
