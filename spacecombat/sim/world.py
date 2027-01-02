"""The game world: every entity in the arena, advanced in fixed time steps.

Pure Python + NumPy (no pygame), so the same World can run in a window, on a
LAN host, or headless inside tests.
"""
from __future__ import annotations

import math

import numpy as np

from ..input.controls import ControlState
from ..math3d import attitude, heading_climb
from .aim import lead_point
from .arena import WALL_MARGIN, Arena
from .capital import hull_centers, lane_x, port
from .collision import segments_hit_sphere, spheres_overlap
from .rules import TEAM_COLORS, TEAM_NAMES, MatchRules, check_end, fighters
from . import gunnery
from .hangar import DART, Kit, known
from .events import (Hit, Impact, Killed, LaserFired, MissileFired, MissileGone, PowerupTaken,
                     Respawned)
from .powerups import KINDS, Powerup
from .ship import Ship
from .terrain import GUN_COLOR, GUN_TEAM, Terrain, in_lane
from .tuning import AIM_ASSIST_AT_FULL_SPEED, Tuning
from .view import NEAR, pilot_camera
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
        self.arena = arena or self.tuning.make_arena()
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
        self._alive_cache: tuple = (-1, [], np.zeros((0, 3)))
        self.powerups: list[Powerup] = []
        self.terrain = Terrain()                     # flat and empty until setup_base()
        self._powerup_due: list[float] = []          # times at which taken ones reappear
        self._next_powerup = 1
        self._station_changes: list[tuple] = []      # (pilot id, gunner, gun id, craft) for the next tick

    # ---- ships ----------------------------------------------------------
    def add_ship(self, name: str, team: int = 0, color: int = 0,
                 pos: np.ndarray | None = None, R: np.ndarray | None = None,
                 ship_id: int | None = None, kind: str = "fighter", armed: bool = False,
                 craft: str = DART) -> Ship:
        if ship_id is None:
            ship_id = self._next_id
        self._next_id = max(self._next_id, ship_id) + 1
        spec = (self.tuning.capital.ship_spec() if kind == "capital" else
                self.tuning.capital.turret_ship_spec() if kind == "turret" else
                self.tuning.guns.ship_spec() if kind == "gun" else self.tuning.kit(craft).ship)
        ship = Ship(id=ship_id, name=name, team=team, color=color, spec=spec, kind=kind, armed=armed,
                    craft=known(craft), wanted_craft=known(craft))
        if ship.is_turret:
            ship.carrier = self.capital_of(team)     # (LAN clients add ships this way too)
        if kind == "capital" and self.arena.walls:   # (on LAN clients too)
            self.arena.ports = [p for p in self.arena.ports if p.team != team]
            self.arena.ports.append(port(team, self.tuning.capital, self.arena, self._hangs(team)))
        self._starting_loadout(ship)
        spawn_pos, spawn_R = self._spawn_pose(ship)
        ship.pos = spawn_pos if pos is None else np.asarray(pos, float)
        ship.R = spawn_R if R is None else np.asarray(R, float)
        ship.snap()
        self.ships[ship.id] = ship
        return ship

    def kit(self, ship: Ship) -> Kit:
        """The numbers a fighter flies and shoots by."""
        return self.tuning.kit(ship.craft)

    def fit(self, ship: Ship) -> None:
        """Bring a fighter's spec into line with its craft."""
        if ship.is_pilot:
            ship.spec = self.kit(ship).ship

    def _starting_loadout(self, ship: Ship) -> None:
        """What a ship starts each life with: players have no missiles (unless
        their craft always does) and slow guns."""
        kit = self.kit(ship)
        ship.missiles = (self.tuning.capital.turret_missiles if ship.is_turret else
                         kit.missile.carried if ship.armed or (kit.loaded and ship.is_pilot) else 0)
        ship.full_rate = ship.armed
        ship.rapid = 0.0

    def _hangs(self, team: int) -> bool:
        return team == 2 and self.arena.roof and self.tuning.capital.blue_hangs

    def add_capital(self, team: int) -> Ship:
        """A team's capital ship and its turrets. Red's and Blue's start half an
        arena apart, side on to each other and facing opposite ways (and Blue's
        may hang from the roof, upside down)."""
        L = self.arena.size
        x, hangs = lane_x(team, self.arena), self._hangs(team)
        R = attitude(0.0 if team == 1 else np.pi, 0.0, np.pi if hangs else 0.0)
        y = self.tuning.capital.hull_radius
        cap = self.add_ship(f"{TEAM_NAMES[team]} CARRIER", team=team, color=TEAM_COLORS[team],
                            pos=np.array([x, self.arena.ceiling - y if hangs else y, 0.5 * L]), R=R,
                            kind="capital")
        for i, mount in enumerate(self.tuning.capital.turrets):
            tur = self.add_ship(f"{TEAM_NAMES[team]} TURRET {i + 1}", team=team, color=TEAM_COLORS[team],
                                pos=self.arena.wrap(cap.pos + np.asarray(mount, float) @ cap.R), R=R,
                                kind="turret")
            tur.mount = np.asarray(mount, float)
        return cap

    def _move_capital(self, cap: Ship, dt: float) -> None:
        """Cruise straight ahead, taking the turrets along (destroyed ones too)."""
        cap.snap()
        cap.pos = self.arena.wrap(cap.pos + cap.velocity * dt)
        for t in self.ships.values():
            if t.carrier is cap and t.mount is not None:
                t.snap()
                t.pos = self.arena.wrap(cap.pos + t.mount @ cap.R)

    def _lanes(self) -> list[tuple[float, float]]:
        """The capital ships' paths, as (x, half width): they run north-south."""
        spec = self.tuning.capital
        return [(float(s.pos[0]), spec.lane_half) for s in self.ships.values()
                if s.is_capital and spec.speed > 0]

    def capital_of(self, team: int) -> Ship | None:
        for s in self.ships.values():
            if s.is_capital and s.team == team:
                return s
        return None

    def turrets_of(self, team: int) -> list[Ship]:
        return [s for s in self.ships.values() if s.is_turret and s.team == team]

    def _turret_in_path(self, ship: Ship, pos: np.ndarray, vel: np.ndarray) -> tuple[Ship, np.ndarray]:
        """What a shot that reached `ship`'s hit volume at `pos` really hits.

        A capital ship's hull spheres are fatter than its wireframe and swallow
        the lower half of its turrets, so a shot aimed at a turret reaches the
        hull first. If its path leads on to a live turret, that's what it hits.
        """
        if not ship.is_capital:
            return ship, pos
        d = vel / max(float(np.linalg.norm(vel)), 1e-9)
        best, best_along = None, np.inf
        for t in self.turrets_of(ship.team):
            if not t.alive:
                continue
            rel = self.arena.delta(pos, t.pos)
            along = max(0.0, float(rel @ d))
            if along < best_along and float(np.linalg.norm(rel - d * along)) <= t.spec.radius:
                best, best_along = t, along
        if best is None:
            return ship, pos
        return best, self.arena.wrap(pos + d * best_along)

    def alive_positions(self) -> tuple[list[Ship], np.ndarray]:
        """Every live ship and their positions as one (n,3) array, as they
        stand at the start of this tick (the bots look at this while thinking)."""
        if self._alive_cache[0] != self.tick:
            alive = [s for s in self.ships.values() if s.alive and not s.gunner]
            pos = np.array([s.pos for s in alive]) if alive else np.zeros((0, 3))
            self._alive_cache = (self.tick, alive, pos)
        return self._alive_cache[1], self._alive_cache[2]

    def _capital_reach(self, ships: list[Ship]) -> np.ndarray:
        """How far each ship's hit volume reaches beyond its centre (beyond a
        fighter's own small radius, which callers allow for)."""
        cap = self.tuning.capital
        return np.array([cap.length / 2 + cap.hull_radius if s.is_capital else 0.0 for s in ships])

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
        return ship.pos[None, :], ship.spec.radius if ship.is_turret else fighter_radius

    def remove_ship(self, ship_id: int) -> None:
        """Take a ship out of the match (a player left, or a bot made room)."""
        gone = self.ships.pop(ship_id, None)
        if gone is not None and gone.post in self.ships:
            gunnery.vacate(self, self.ships[gone.post])
        for s in self.ships.values():
            if s.target_id == ship_id:
                s.target_id = 0
                s.lock_progress = 0.0
            if s.last_attacker == ship_id:
                s.last_attacker = 0
        self._ram_cooldowns = {k: v for k, v in self._ram_cooldowns.items() if ship_id not in k}

    def is_enemy(self, a: Ship, b: Ship) -> bool:
        """A gun with a pilot in it takes that pilot's side. A gunner is never
        anyone's enemy: the gun they're in is."""
        if a.id == b.id or b.gunner or b.id == a.post:
            return False
        a_team, b_team = self.side_of(a), self.side_of(b)
        return a_team == 0 or a_team != b_team

    def side_of(self, ship: Ship) -> int:
        pilot = self.ships.get(ship.manned_by) if ship.manned_by else None
        return ship.team if pilot is None else pilot.team

    def enemies_of(self, ship: Ship) -> list[Ship]:
        return [s for s in self.ships.values() if s.alive and self.is_enemy(ship, s)]

    def _spawn_pose(self, ship: Ship) -> tuple[np.ndarray, np.ndarray]:
        """Where a ship (re)appears: a gun or turret where it stands; a fighter beside
        its team's capital ship if it has one (flying the same way), otherwise
        far from enemies, flying level."""
        if ship.is_gun or ship.is_turret:
            return ship.pos.copy(), ship.R.copy()
        base = self.capital_of(ship.team) if ship.team and ship.is_fighter else None
        if base is not None and base.alive:
            spec = self.tuning.capital
            lo, hi = spec.spawn_side
            for _ in range(12):
                side = float(self.rng.choice([-1.0, 1.0]))
                off = base.R[0] * side * self.rng.uniform(lo, hi) + base.R[2] * self.rng.uniform(-200, 200)
                pos = self.arena.wrap(base.pos + off)
                pos[1] = self.rng.uniform(*spec.spawn_height)
                if base.up_sign < 0:
                    pos[1] = self.arena.ceiling - pos[1]
                pos = self.arena.inside(pos, WALL_MARGIN)
                if self.terrain.clear(self.arena, pos, ship.spec.radius + 60):
                    break
            heading = heading_climb(base.forward)[0]
            if self.arena.wall_room(pos + base.forward * 700.0) < 0:       # the carrier's near its port:
                heading += np.pi                                           # don't launch into the wall
            return pos, attitude(heading, 0.0)       # (always the right way up)
        pos, heading = self.spawn_point(ship), float(self.rng.uniform(-np.pi, np.pi))
        if self.arena.walls:                           # not facing a wall: roughly toward the middle
            half = self.arena.half
            heading = float(np.arctan2(half - pos[0], half - pos[2])) + heading / 3
        return pos, attitude(heading, 0.0)

    def spawn_point(self, for_ship: Ship | None = None) -> np.ndarray:
        """A random point, chosen to be as far as possible from enemies."""
        others = [s.pos for s in self.ships.values()
                  if s.alive and not s.gunner and (for_ship is None or self.is_enemy(for_ship, s))]
        best, best_d = self.arena.random_point(self.rng), -1.0
        for _ in range(20):
            if self.terrain.clear(self.arena, best, 120):
                break
            best = self.arena.random_point(self.rng)
        if not others:
            return best
        others = np.array(others)
        for _ in range(SPAWN_CANDIDATES):
            p = self.arena.random_point(self.rng)
            if not self.terrain.clear(self.arena, p, 120):
                continue
            d = float(self.arena.distance(p, others).min())
            if d > best_d:
                best, best_d = p, d
        return best

    # ---- the base: structures and guns -----------------------------------
    def setup_base(self) -> None:
        """Lay out the match's structures and ground guns (call after any
        capital ships exist, so they're left room)."""
        clear = self.tuning.terrain.keep_clear
        keep_out = [(float(s.pos[0]), float(s.pos[2]), clear) for s in self.ships.values() if s.is_capital]
        self.terrain = Terrain.generate(self.rng, self.arena, self.tuning.terrain, keep_out,
                                        self._lanes())
        sites = self.terrain.gun_sites(self.rng, self.arena, self.tuning.guns, keep_out,
                                       self._lanes(), self.tuning.terrain.hanging)
        for i, (site, hangs) in enumerate(sites):
            heading = float(self.rng.uniform(-np.pi, np.pi))
            self.add_ship(f"GUN {i + 1}", team=GUN_TEAM, color=GUN_COLOR, pos=site,
                          R=attitude(heading, 0.0, np.pi if hangs else 0.0), kind="gun")
        for s in self.ships.values():                  # nobody starts inside a structure
            if s.is_fighter and not self.terrain.clear(self.arena, s.pos, s.spec.radius + 60):
                s.pos, s.R = self._spawn_pose(s)
                s.snap()

    def guns(self) -> list[Ship]:
        return [s for s in self.ships.values() if s.is_gun]

    def line_clear(self, a: np.ndarray, b: np.ndarray) -> bool:
        """True if no structure (and not the ground) blocks the straight line from a to b."""
        return self.terrain.line_clear(self.arena, a, b)

    def lines_clear(self, a: np.ndarray, offsets: np.ndarray) -> np.ndarray:
        """line_clear from a to each of a + offsets (k,3), all at once."""
        hit, _, _ = self.terrain.segment_hits(self.arena, np.broadcast_to(a, offsets.shape), offsets)
        return ~hit

    def _crashes(self, ships: list, events: list) -> None:
        """Fighters that hit the ground, a roof, a wall or a structure bounce off it and take
        damage: a glancing scrape a little, a head-on hit a lot."""
        spec = self.tuning.terrain
        for ship in ships:
            if not ship.alive or not ship.is_fighter:
                continue
            if ship.pos[1] < spec.clearance:
                k, n, depth = -1, np.array([0.0, 1.0, 0.0]), spec.clearance - float(ship.pos[1])
            elif self.arena.roof and ship.pos[1] > self.arena.ceiling - spec.clearance:
                k, n = -2, np.array([0.0, -1.0, 0.0])
                depth = float(ship.pos[1]) - (self.arena.ceiling - spec.clearance)
            elif (wall := self.arena.wall_push(ship.pos, ship.spec.radius * 0.8)) is not None:
                k = -2                                 # (a corner with the roof is one crash, not two)
                n, depth = wall
            else:
                hit = self.terrain.push_out(self.arena, ship.pos, ship.spec.radius * 0.8)
                if hit is None:
                    continue
                k, n, depth = hit
            ship.pos = self.arena.wrap(ship.pos + n * (depth + 0.5))
            f = ship.forward
            head_on = max(0.0, -float(f @ n))
            if f @ n < 0:                              # heading in: bounce off
                out = f - 2 * (f @ n) * n
                heading, climb = heading_climb(out / max(float(np.linalg.norm(out)), 1e-9))
                if n[1] > 0.5:
                    climb = max(climb, 0.25)           # off the ground (or a structure's top): climbing away
                elif n[1] < -0.5:
                    climb = min(climb, -0.25)          # off a roof or the underside of something: diving away
                ship.R = attitude(heading, max(-ship.spec.max_climb, min(climb, ship.spec.max_climb)))
                ship.ang_vel[:] = 0.0
            key = (ship.id, -2 - k)
            if key not in self._ram_cooldowns:
                self._ram_cooldowns[key] = 0.5
                where = self.arena.wrap(ship.pos - n * ship.spec.radius * 0.8)
                self.damage(ship, spec.crash_damage + spec.crash_severe * head_on, 0, where, "crash", events)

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
        lanes = self._lanes()
        low, high = 70.0, self.arena.ceiling - 70.0 if self.arena.roof else 0.6 * self.arena.ceiling
        pos = self.arena.random_point(self.rng, low, high)
        for _ in range(30):
            near_cap = caps and float(self.arena.distance(pos, np.array(caps)).min()) <= spec.clearance
            if not near_cap and not in_lane(self.arena, pos, lanes) and self.terrain.clear(self.arena, pos, spec.radius + 30):
                break
            pos = self.arena.random_point(self.rng, low, high)
        kind = KINDS[int(self.rng.integers(len(KINDS)))]
        self.powerups.append(Powerup(self._next_powerup, kind, pos))
        self._next_powerup += 1

    def _step_powerups(self, dt: float, events: list) -> None:
        self.powerups = [p for p in self.powerups if p.expires is None or p.expires > self.time]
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
            if not ship.alive or not ship.is_fighter:
                continue
            d = np.linalg.norm(self.arena.delta(ship.pos, pts), axis=1)
            for k in np.nonzero(d <= spec.radius + ship.spec.radius)[0]:
                pu = self.powerups[k]
                if pu.id in taken or (pu.kind == "missiles" and not self.kit(ship).missile.carried):
                    continue
                taken.add(pu.id)
                self._apply_powerup(ship, pu)
                events.append(PowerupTaken(ship.id, pu.kind, pu.pos.copy()))
                if pu.expires is None:               # drops don't come back
                    self._powerup_due.append(self.time + spec.respawn)
        if taken:
            self.powerups = [p for p in self.powerups if p.id not in taken]

    def _drop_assets(self, ship: Ship) -> None:
        """Leave a destroyed fighter's missiles and full-rate guns behind as pickups."""
        drops = []
        if ship.missiles > 0:
            drops.append(("missiles", ship.missiles, -1.0))
        if ship.full_rate:
            drops.append(("rapid", 0, 1.0))
        spec = self.tuning.powerup
        for kind, amount, side in drops:
            base = ship.pos.copy()
            base[1] = max(base[1], spec.radius)      # clear of the ground
            if self.arena.roof:
                base[1] = min(base[1], self.arena.ceiling - spec.radius)
            pos = self.arena.wrap(base + ship.R[0] * np.array([1.0, 0.0, 1.0]) * side * 25.0)
            pos = self.arena.inside(pos, spec.radius)
            if not self.terrain.clear(self.arena, pos, spec.radius / 2):
                pos = base                           # side by side, unless a structure is in the way
            self.powerups.append(Powerup(self._next_powerup, kind, pos, amount,
                                         self.time + spec.drop_life))
            self._next_powerup += 1

    def _apply_powerup(self, ship: Ship, pu: Powerup) -> None:
        if pu.kind == "shield":
            ship.shields = ship.spec.max_shields
        elif pu.kind == "rapid":
            ship.full_rate = True
            ship.rapid = self.tuning.powerup.rapid_time
        elif pu.kind == "missiles":
            full = self.kit(ship).missile.carried
            ship.missiles = min(full, ship.missiles + (pu.amount or full))

    # ---- targeting ------------------------------------------------------
    def _target_candidates(self, ship: Ship) -> list[Ship]:
        """Enemies on the pilot's screen, closest to its centre first. If there are
        none, those in visual range in the same order; failing that, all, nearest first."""
        enemies = self.enemies_of(ship)
        near = [e for e in enemies if self.arena.distance(ship.pos, e.pos) <= self.view_range]
        if not near:
            return sorted(enemies, key=lambda e: float(self.arena.distance(ship.pos, e.pos)))
        view = ship.view
        cam_pos, cam_R = pilot_camera(self.arena, ship.pos, ship.R, view.back, view.up)
        cam_off = self.arena.delta(cam_pos, ship.pos)
        ranked, on_screen = [], set()
        for e in near:
            x, y, z = cam_R @ (self.arena.delta(ship.pos, e.pos) + cam_off)
            ranked.append((math.atan2(math.hypot(x, y), z), e.id))
            if z > NEAR and abs(x) <= view.half_w * z and abs(y) <= view.half_h * z:
                on_screen.add(e.id)
        ranked.sort()
        return [self.ships[i] for _, i in ranked if not on_screen or i in on_screen]

    def _update_target(self, ship: Ship, ctl: ControlState) -> None:
        """A target is kept until it's destroyed; then the enemy nearest the centre
        of the screen replaces it. The next-target button picks that enemy too, and
        pressed again works outwards from there, until the pilot fires (_fire and
        _launch_missile clear `cycled`)."""
        pressed = ctl.target_cycle and not ship.cycle_held
        ship.cycle_held = ctl.target_cycle
        if ctl.select_target:
            chosen = self.ships.get(ctl.select_target)
            if chosen is not None and chosen.alive and self.is_enemy(ship, chosen):
                ship.target_id = chosen.id
                return
        cur = self.ships.get(ship.target_id)
        valid = cur is not None and cur.alive and self.is_enemy(ship, cur)
        if valid and not pressed:
            return
        cands = self._target_candidates(ship)
        if not valid:
            ship.cycled.clear()
        if not cands:
            ship.target_id = 0
            return
        # Remember who has had a turn: the order changes as everyone moves, so
        # "the one after the current target" could skip some and repeat others.
        fresh = [e for e in cands if e.id not in ship.cycled]
        if not fresh:                                # been through them all: start again
            ship.cycled.clear()
            fresh = [e for e in cands if e.id != ship.target_id] or cands
        ship.target_id = fresh[0].id
        if pressed:
            ship.cycled.add(ship.target_id)

    # ---- damage ---------------------------------------------------------
    def damage(self, ship: Ship, amount: float, attacker_id: int, pos, kind: str, events: list) -> None:
        if not ship.alive or ship.invulnerable > 0:
            return
        attacker = self.ships.get(attacker_id)
        if ship.is_capital and attacker is not None and attacker.is_pilot:
            attacker.hull_damage += min(amount, ship.shields)
        # Shields first; what gets through comes off the hull, which never recharges.
        through = max(0.0, amount - ship.shields)
        ship.shields = max(0.0, ship.shields - amount)
        ship.hull = max(0.0, ship.hull - through)
        ship.since_hit = 0.0
        ship.last_hit_time = self.time
        if attacker_id:
            ship.last_attacker = attacker_id
        events.append(Hit(ship.manned_by or ship.id, attacker_id, amount, np.array(pos, float), kind))
        if ship.shields <= 0 and ship.hull <= 0:
            self._kill(ship, attacker_id, kind, events)

    def _kill(self, ship: Ship, killer_id: int, kind: str, events: list) -> None:
        """Destroy a ship. A gun takes the pilot in it along (and the event names
        the pilot). Kind "station" is a pilot blowing up what they're leaving."""
        ship.alive = False
        ship.shields = ship.hull = 0.0
        ship.respawn_timer = (self.tuning.guns.rebuild if ship.is_gun else
                              self.tuning.capital.turret_rebuild if ship.is_turret else RESPAWN_TIME)
        ship.deaths += kind != "station"
        for s in self.ships.values():                # even for pilots waiting to respawn
            if s.target_id == ship.id:
                s.target_id, s.lock_progress = 0, 0.0
        killer = self.ships.get(killer_id)
        # Kills count for pilots only (not guns or turrets), for destroying a
        # pilot, a ground gun or a turret; not a capital ship (destroying that wins the
        # match instead).
        pilot = self.ships.get(ship.manned_by)
        own_side = pilot is not None and killer is not None and killer.team and killer.team == pilot.team
        if (killer is not None and killer is not ship and killer.is_pilot and not ship.is_capital
                and not own_side):
            killer.kills += 1
        events.append(Killed(ship.manned_by or ship.id, killer_id, ship.pos.copy(), ship.R.copy(), ship.velocity, kind))
        if ship.is_fighter:
            self._drop_assets(ship)
        if pilot is not None:
            gunnery.vacate(self, ship)
            pilot.alive = False
            pilot.shields = 0.0
            pilot.deaths += kind != "station"
            pilot.respawn_timer = RESPAWN_TIME
        ship.snap()

    # ---- changing between a ship and a gun --------------------------------
    def request_station(self, pilot_id: int, gunner: bool, gun_id: int = 0, craft: str = DART) -> None:
        """At the next tick this pilot leaves their ship or gun, for a gun
        (`gun_id`, or any if that's 0 or taken) or a ship (`craft`)."""
        self._station_changes.append((pilot_id, gunner, gun_id, known(craft)))

    def _change_stations(self, events: list) -> None:
        """What a pilot leaves is destroyed on the spot: a ship drops what it
        had, and a gun stays out of action until it's rebuilt."""
        changes, self._station_changes = self._station_changes, []
        for pilot_id, gunner, gun_id, craft in changes:
            pilot = self.ships.get(pilot_id)
            if pilot is None or not pilot.is_pilot:
                continue
            if pilot.alive and pilot.gunner == gunner and (
                    gun_id in (0, pilot.post) if gunner else craft == pilot.craft):
                continue                             # that's where they are already
            if pilot.alive:
                self._kill(self.ships[pilot.post] if pilot.gunner else pilot, 0, "station", events)
            pilot.gunner, pilot.wanted_post = gunner, gun_id if gunner else 0
            if not gunner:
                pilot.wanted_craft = craft
            pilot.carrier = None
            pilot.target_id, pilot.lock_progress = 0, 0.0

    def respawn(self, ship: Ship, events: list) -> None:
        ship.craft = ship.wanted_craft
        self.fit(ship)
        ship.pos, ship.R = self._spawn_pose(ship)
        ship.alive = True
        ship.shields = ship.spec.max_shields
        ship.hull = ship.max_hull
        ship.invulnerable = SPAWN_PROTECTION if ship.is_fighter else 0.0
        ship.since_hit = 99.0
        ship.throttle = 0.5
        ship.ang_vel[:] = 0.0
        ship.fire_cooldown = 0.0
        ship.reset_heat()
        ship.cycled.clear()                          # (but the target is kept)
        self._starting_loadout(ship)
        ship.missile_cooldown = 0.0
        ship.reload_timer = 0.0
        ship.lock_progress = 0.0
        ship.snap()
        events.append(Respawned(ship.id))

    # ---- the tick -------------------------------------------------------
    def _assisted_aim(self, ship: Ship, muzzle_pos: np.ndarray, shot_speed: float,
                       reach: float = 0.0) -> np.ndarray:
        """Bolt direction: straight ahead, or onto an enemy's lead point if it is
        within the pilot's aim-assist cone (the closest such enemy wins). The
        faster the ship is going, the narrower the cone."""
        cone = ship.aim_assist * (1.0 - (1.0 - AIM_ASSIST_AT_FULL_SPEED) * ship.throttle)
        best, best_angle = ship.forward, cone
        if ship.aim_assist <= 0:
            return best
        reach = reach or shot_speed * self.kit(ship).laser.life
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

    def shot_cooldown(self, ship: Ship) -> float:
        """Seconds between a fighter's shots, with its guns as they are now."""
        spec = self.tuning.powerup
        return self.kit(ship).laser.cooldown * (spec.rapid_factor if ship.rapid > 0 else
                                                1.0 if ship.full_rate else spec.basic_factor)

    def _fire(self, ship: Ship, events: list) -> None:
        laser = self.kit(ship).laser
        muzzle = np.array(laser.muzzles[ship.cannon % len(laser.muzzles)])
        ship.cannon = (ship.cannon + 1) % len(laser.muzzles)
        pos = self.arena.wrap(ship.pos + muzzle @ ship.R)
        speed = laser.speed + ship.speed
        vel = self._assisted_aim(ship, pos, speed) * speed
        self.lasers.add(pos, vel, ship.id, ship.team, laser.life)
        ship.fire_cooldown = self.shot_cooldown(ship)
        ship.cycled.clear()
        events.append(LaserFired(ship.id, pos, vel))

    # ---- missiles ----------------------------------------------------------
    def _update_lock(self, ship: Ship, dt: float, prev_target: int) -> None:
        """Build a lock while the target stays in the cone; lose it if it leaves."""
        spec = self.kit(ship).missile
        target = self.ships.get(ship.target_id)
        if not spec.carried or target is None or not target.alive or ship.target_id != prev_target:
            ship.lock_progress = 0.0
            return
        rel = self.arena.delta(ship.pos, target.pos)
        dist = float(np.linalg.norm(rel))
        if dist < 1e-6 or dist > spec.lock_range:
            ship.lock_progress = 0.0
            return
        angle = math.acos(max(-1.0, min(1.0, float(rel @ ship.forward) / dist)))
        cone = spec.keep_cone if ship.lock_progress >= 1.0 else spec.lock_cone
        if angle <= cone and self.line_clear(ship.pos, target.pos):
            ship.lock_progress = min(1.0, ship.lock_progress + dt / spec.lock_time)
        else:
            ship.lock_progress = 0.0

    def _launch_missile(self, ship: Ship, events: list) -> None:
        spec = self.kit(ship).missile
        rail = np.array(spec.rails[ship.missiles % len(spec.rails)])
        pos = self.arena.wrap(ship.pos + rail @ ship.R)
        self.missiles.append(Missile(self._next_missile, ship.id, ship.team, ship.target_id, pos,
                                     ship.forward.copy(), ship.speed + spec.launch_boost,
                                     craft=ship.craft))
        self._next_missile += 1
        ship.missiles -= 1
        ship.missile_cooldown = spec.cooldown
        ship.cycled.clear()
        events.append(MissileFired(ship.id, ship.target_id, pos))

    def _step_missiles(self, dt: float, events: list) -> None:
        survivors = []
        for m in self.missiles:
            m.age += dt
            spec = self.tuning.kit(m.craft).missile
            if m.age >= spec.life:
                events.append(MissileGone(m.pos.copy()))
                continue
            m.speed = min(spec.max_speed, m.speed + spec.accel * dt)
            target = self.ships.get(m.target_id)
            if target is not None and target.alive:
                rel = self.arena.delta(m.pos, target.pos)
                aim = lead_point(rel, target.velocity, m.speed)
                n = float(np.linalg.norm(aim))
                if n > 1e-6:
                    m.dir = turn_toward(m.dir, aim / n, spec.turn_rate * dt)
            move = m.dir * m.speed * dt
            rh, rt, _ = self.terrain.segment_hits(self.arena, m.pos[None, :], move[None, :])
            if rh[0]:
                events.append(MissileGone(self.arena.wrap(m.pos + move * rt[0])))
                continue
            hit_ship, hit_t = None, 2.0
            at_hull = target is not None and target.is_capital
            if m.age >= spec.arm_time:
                others, where = self.alive_positions()
                gap = np.linalg.norm(self.arena.delta(m.pos, where), axis=1)
                for j, s in enumerate(others):
                    if self.halfway(s):
                        gap[j] = self._hull_gap(m.pos, s)
                reach = float(np.linalg.norm(move)) + spec.fuse + 60.0
                for j in np.nonzero(gap < reach + self._capital_reach(others))[0]:
                    s = others[j]
                    if not s.alive or s.id in (m.owner, m.gun):
                        continue
                    if m.team and s.team == m.team and not self._friendly_fire(m, s):
                        continue
                    if s.is_turret and at_hull:
                        continue                     # locked on the hull: turrets don't soak it up
                    centers, radius = self.hit_spheres(s, s.spec.radius)
                    for c in centers:
                        hit, t = segments_hit_sphere(self.arena, m.pos[None, :], move[None, :], c,
                                                     radius + spec.fuse)
                        if hit[0] and t[0] < hit_t:
                            hit_ship, hit_t = s, float(t[0])
            if hit_ship is not None:
                hp = self.arena.wrap(m.pos + move * hit_t)
                if not at_hull:
                    hit_ship, hp = self._turret_in_path(hit_ship, hp, move)
                self.damage(hit_ship, spec.damage, m.owner, hp, "missile", events)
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

    def _friendly_fire(self, m: Missile, ship: Ship) -> bool:
        """Can a missile hit this ship of its own side? Only a turret with a
        pilot in it, and not if it came from the same carrier."""
        source = self.ships.get(m.gun or m.owner)
        return bool(ship.manned_by) and ship.is_turret and (source is None or source.carrier is not ship.carrier)

    def step(self, inputs: dict[int, ControlState], dt: float = DT) -> list:
        """Advance one tick and return the events that happened.

        Once the match is over the world stands still.
        """
        events: list = []
        if self.over:
            return events
        idle = ControlState()
        self._change_stations(events)
        ships = list(self.ships.values())

        for ship in ships:
            if ship.is_capital:
                self._move_capital(ship, dt)
                continue
            if ship.is_gun or ship.is_turret:
                if ship.is_gun:                          # (_move_capital moves the turrets)
                    ship.snap()
                if ship.manned_by:
                    pass                                 # (gunnery.step, when the pilot's turn comes)
                elif ship.alive:
                    (self._gun if ship.is_gun else self._turret)(ship, dt, events)
                else:
                    ship.respawn_timer -= dt
                    if ship.respawn_timer <= 0:
                        self.respawn(ship, events)
                continue
            if ship.gunner:
                gunnery.step(self, ship, inputs.get(ship.id, idle), dt, events)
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
            # Guns between shots count as firing, so tapping the trigger is no cooler than holding it.
            ship.update_heat(ctl.fire or ship.fire_cooldown > 0, self.kit(ship).laser, dt)
            if ctl.fire and ship.fire_cooldown <= 0 and not ship.overheated:
                self._fire(ship, events)

        laser = self.tuning.laser
        blocked: list = []
        terrain, arena = self.terrain, self.arena
        solid = [s for s in ships if not s.gunner]
        for owner, target, pos, gun in self.lasers.step(dt, self.arena, solid, laser.hit_radius,
                                                   lambda s: self.hit_spheres(s, s.spec.hit_radius or laser.hit_radius),
                                                   blocker=lambda a, m: terrain.segment_hits(arena, a, m)[:2],
                                                   blocked=blocked, redirect=self._turret_in_path):
            shooter = self.ships.get(gun or owner)
            amount = laser.damage
            if shooter is not None and shooter.is_turret:
                amount = self.tuning.capital.turret_damage
            elif shooter is not None and shooter.is_gun:
                amount = self.tuning.guns.damage
            elif shooter is not None:
                amount = self.kit(shooter).laser.damage
            if target.is_capital:
                amount *= self.tuning.capital.laser_armor
            self.damage(target, amount, owner, pos, "laser", events)
        for p in blocked:
            events.append(Impact(p))
        self._step_missiles(dt, events)
        self._step_powerups(dt, events)

        self._ram_checks(solid, dt, events)
        self._crashes(ships, events)
        for ship in ships:
            if ship.gunner and ship.alive:
                gunnery.sync(self, ship)

        self.time += dt
        self.tick += 1
        over = check_end(self)
        if over:
            self.over = over
            events.append(over)
        return events

    def _turret_sees(self, tur: Ship, reach: float, least: float = 0.0) -> tuple | None:
        """(ship, offset) of the nearest enemy fighter a turret can see, `least` to `reach` away."""
        best, best_d = None, reach
        for e in self.enemies_of(tur):
            if not e.is_fighter:
                continue
            rel = self.arena.delta(tur.pos, e.pos)
            d = float(np.linalg.norm(rel))
            if least <= d < best_d and rel[1] * tur.up_sign > -0.15 * d and self.line_clear(tur.pos, e.pos):
                best, best_d = (e, rel), d           # (the hull blocks shots at anything behind it)
        return best

    def _turret_missile(self, tur: Ship, dt: float, events: list) -> None:
        """A turret locks on to a pilot it keeps in sight, then launches a missile."""
        spec = self.tuning.capital
        if tur.reload_timer > 0:
            tur.reload_timer -= dt
            if tur.reload_timer <= 0:
                tur.reload_timer = 0.0
                tur.missiles = spec.turret_missiles
        tur.missile_cooldown -= dt
        if tur.missile_cooldown > 0 or tur.missiles <= 0:
            return
        look = 0.25                                  # seconds between looks
        tur.missile_cooldown = look
        seen = self._turret_sees(tur, spec.turret_missile_range, spec.turret_missile_min)
        if seen is None or seen[0].invulnerable > 0:
            tur.target_id, tur.lock_progress = 0, 0.0
            return
        e, rel = seen
        if e.id != tur.target_id:
            tur.target_id, tur.lock_progress = e.id, 0.0
        tur.lock_progress = min(1.0, tur.lock_progress + look / max(spec.turret_lock_time, look))
        if tur.lock_progress < 1.0 or e.incoming:    # one missile at a time per pilot
            return
        self.missiles.append(Missile(self._next_missile, tur.id, tur.team, e.id, tur.pos.copy(),
                                     rel / float(np.linalg.norm(rel)), self.tuning.missile.launch_boost))
        self._next_missile += 1
        e.incoming += 1
        tur.missiles -= 1
        tur.lock_progress = 0.0
        tur.missile_cooldown = spec.turret_missile_cooldown
        if tur.reload_timer <= 0:
            tur.reload_timer = spec.turret_reload
        events.append(MissileFired(tur.id, e.id, tur.pos.copy()))

    def _turret(self, tur: Ship, dt: float, events: list) -> None:
        """A capital ship's turret turns to the nearest enemy fighter it can see and fires."""
        spec = self.tuning.capital
        self._turret_missile(tur, dt, events)
        tur.fire_cooldown -= dt
        if tur.fire_cooldown > 0:
            return
        best = self._turret_sees(tur, spec.turret_range)
        if best is None:
            tur.fire_cooldown = 0.2
            return
        e, rel = best
        aim = lead_point(rel, e.velocity, spec.turret_bolt_speed)
        aim = aim / max(float(np.linalg.norm(aim)), 1e-9) + self.rng.normal(size=3) * spec.turret_error
        aim /= float(np.linalg.norm(aim))
        tur.R = attitude(heading_climb(aim)[0], 0.0, 0.0 if tur.up_sign > 0 else np.pi)           # swing round to face it
        vel = aim * spec.turret_bolt_speed
        self.lasers.add(tur.pos, vel, tur.id, tur.team, spec.turret_range / spec.turret_bolt_speed + 0.05)
        events.append(LaserFired(tur.id, tur.pos.copy(), vel))
        tur.fire_cooldown = spec.turret_cooldown * float(self.rng.uniform(0.8, 1.2))

    def _gun(self, gun: Ship, dt: float, events: list) -> None:
        """A ground gun turns to the nearest pilot it can see in range and fires."""
        spec = self.tuning.guns
        gun.fire_cooldown -= dt
        if gun.fire_cooldown > 0:
            return
        muzzle = gun.pos + np.array([0.0, spec.radius * 0.4 * gun.up_sign, 0.0])
        best, best_d = None, spec.range
        for e in self.enemies_of(gun):
            if not e.is_fighter or e.invulnerable > 0:
                continue
            rel = self.arena.delta(muzzle, e.pos)
            d = float(np.linalg.norm(rel))
            if d < best_d and rel[1] * gun.up_sign > -0.1 * d and self.line_clear(muzzle, e.pos):
                best, best_d = (e, rel), d
        if best is None:
            gun.fire_cooldown = 0.25
            return
        e, rel = best
        aim = lead_point(rel, e.velocity, spec.bolt_speed)
        aim = aim / max(float(np.linalg.norm(aim)), 1e-9) + self.rng.normal(size=3) * spec.error
        aim /= float(np.linalg.norm(aim))
        gun.R = attitude(heading_climb(aim)[0], 0.0, 0.0 if gun.up_sign > 0 else np.pi)           # swing round to face it
        self.lasers.add(muzzle, aim * spec.bolt_speed, gun.id, gun.team, spec.range / spec.bolt_speed + 0.05)
        events.append(LaserFired(gun.id, muzzle.copy(), aim * spec.bolt_speed))
        gun.fire_cooldown = spec.cooldown * float(self.rng.uniform(0.8, 1.25))

    def halfway(self, ship: Ship) -> bool:
        """Is it a carrier partway through a port? Then its two ends are in different
        places, and how far it is to its centre says nothing about its hull."""
        spec = self.tuning.capital
        return (ship.is_capital and bool(self.arena.ports)
                and not spec.length / 2 + 100.0 < ship.pos[2] < self.arena.size - spec.length / 2 - 100.0)

    def _hull_gap(self, pos: np.ndarray, cap: Ship) -> float:
        """From a point to the nearest of the hull's spheres' centres."""
        return float(self.arena.distance(pos, self.hit_spheres(cap, 0.0)[0]).min())

    def _ram_capital(self, ship: Ship, cap: Ship, events: list) -> None:
        """A fighter flying into a capital ship's hull."""
        spec = self.tuning.capital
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
        self.damage(ship, max(spec.ram_damage, ship.spec.max_shields + ship.max_hull), cap.id, hp, "ram", events)
        if self.is_enemy(ship, cap):
            self.damage(cap, RAM_DAMAGE, ship.id, hp, "ram", events)

    def _ram_checks(self, ships: list[Ship], dt: float, events: list) -> None:
        for key in list(self._ram_cooldowns):
            self._ram_cooldowns[key] -= dt
            if self._ram_cooldowns[key] <= 0:
                del self._ram_cooldowns[key]
        alive = [s for s in ships if s.alive]
        if len(alive) < 2:
            return
        # Only pairs whose bounding spheres touch are looked at closely.
        spec = self.tuning.capital
        reach = np.array([spec.length / 2 + spec.hull_radius if s.is_capital else s.spec.radius
                          for s in alive])
        pos = np.array([s.pos for s in alive])
        gap = np.linalg.norm(self.arena.delta(pos[:, None, :], pos[None, :, :]), axis=2)
        close = gap <= reach[:, None] + reach[None, :]
        big = np.array([self.halfway(s) for s in alive])
        if big.any():
            close |= big[:, None] | big[None, :]
        close = np.triu(close, 1)
        for i, j in zip(*np.nonzero(close)):
            a, b = alive[i], alive[j]
            if a.is_turret or b.is_turret:
                continue                             # part of the hull, for ramming
            if not (a.is_fighter or b.is_fighter):
                continue                             # guns and carriers never meet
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
