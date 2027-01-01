"""Computer-controlled pilots.

Bots produce a ControlState exactly like a human's input devices, so they fly
by the same rules. Everything they measure goes through the arena's wrap-aware
delta, so they chase you across the faces of the cube just like a player would.

How a CombatBot flies:
  * Every `reaction` seconds it "looks" at the battle: picks a target (whoever
    is shooting at it, else the nearest enemy, with a preference for ones in
    front), notes where that target is and how it is moving, and picks a fresh
    aiming error. Between looks it extrapolates the target's last-seen motion.
    That delay is what makes easy bots sloppy and aces sharp.
  * Every tick it steers its nose toward the lead point (where its shots will
    meet the target): turning onto its bearing and climbing or diving to it.
  * It fires when the lead point is inside its firing cone and within range.
  * It breaks off to avoid ramming, and jinks when an enemy on its tail is
    actually hitting it.
  * If it gets stuck circling an enemy at close range, it "extends": runs
    straight out at full throttle, then turns back in for a fresh pass.
  * Missiles: it launches now and then while it holds a lock. When a missile
    is chasing it, it runs at full throttle and breaks hard once the missile
    is within its dodge distance (aces break early, which usually works).
  * Over everything else, it watches the terrain (terrain_safety): it won't
    dive lower than it can pull out of, it climbs over or turns away from
    a structure ahead, and it turns away from walls while there's still room. Ground guns are targets too, but it prefers pilots.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from dataclasses import replace

from ..input.controls import ControlState
from ..math3d import heading_climb, wrap_angle
from ..sim.aim import lead_point


HEAT_LIMIT = 0.85       # bots stop firing when their guns get this hot ...
HEAT_RESUME = 0.4       # ... until they've cooled to this


@dataclass(frozen=True)
class Difficulty:
    name: str
    reaction: float        # seconds between looks at the battle
    aim_error: float       # radians of random aiming error
    gain: float            # how hard it uses the stick (0..1)
    fire_cone: float       # radians: fires when this close to the lead point
    fire_range: float      # units
    evade: float           # chance per look of jinking when someone is on its tail
    burst: float           # seconds of trigger before a short pause (0 = no pauses)
    missile_rate: float    # launches per second (on average) while it has a lock
    dodge_dist: float      # breaks hard when an incoming missile is this close


DIFFICULTIES = {
    "easy": Difficulty("EASY", reaction=0.45, aim_error=0.10, gain=0.45, fire_cone=0.10,
                       fire_range=1000, evade=0.0, burst=0.5, missile_rate=0.15, dodge_dist=200),
    "normal": Difficulty("NORMAL", reaction=0.25, aim_error=0.06, gain=0.65, fire_cone=0.07,
                         fire_range=1300, evade=0.25, burst=0.8, missile_rate=0.35, dodge_dist=400),
    "ace": Difficulty("ACE", reaction=0.1, aim_error=0.035, gain=1.0, fire_cone=0.035,
                      fire_range=1700, evade=0.85, burst=0.0, missile_rate=1.0, dodge_dist=650),
}

CALLSIGNS = ["VIPER", "RAVEN", "NOVA", "KESTREL", "ZEPHYR", "COMET", "TALON", "ORBIT",
             "SABRE", "HALO", "EMBER", "GHOST", "COBRA", "FALCON", "JACKAL", "LYNX",
             "MANTIS", "ONYX", "QUASAR", "WRAITH"]

AVOID_TIME = 1.2          # look this many seconds ahead for collisions
AVOID_MISS = 75.0         # a predicted pass closer than this is a collision
TAIL_RANGE = 800.0        # an enemy this close behind, aiming at us, is a threat
TAIL_CONE = 0.25          # radians
STALEMATE_TIME = 4.0      # seconds of close turning fight before extending
EXTEND_TIME = 2.9         # seconds of running straight out before re-engaging
FLOOR = 55.0              # bots keep at least this much air under them (and over them, under a roof)
WALL_GAP = 60.0           # ... and this much between them and a wall
WALL_LAG = 0.3            # seconds of flying on that they allow for before a turn bites
HALF_CIRCLE = np.linspace(0.0, math.pi, 9)
LOOK_AHEAD = 1.1          # seconds: how far ahead they check for structures


def steer_toward(ship, direction: np.ndarray, gain: float) -> tuple[float, float, float]:
    """Stick commands (pitch, yaw, roll) that turn the ship's nose toward
    `direction`: left/right onto its bearing, and the climb angle to match."""
    heading, _ = heading_climb(ship.forward)
    want_heading, want_climb = heading_climb(direction / max(float(np.linalg.norm(direction)), 1e-9))
    err = wrap_angle(want_heading - heading)
    yaw = 2.5 * err - 0.3 * float(ship.ang_vel[1])        # damped, so it settles on the bearing
    spec = ship.spec
    pitch = want_climb / spec.max_climb if spec.max_climb else 0.0
    clamp = lambda v, g: max(-g, min(g, v))  # noqa: E731
    return clamp(pitch, max(gain, 0.6)), clamp(yaw, gain), 0.0


def _structure_ahead(world, ship, memo: dict | None):
    """(structure index, distance) of the first structure along the ship's
    path in the next LOOK_AHEAD seconds, or None. With a memo, it's only
    worked out every third tick (staggered between ships)."""
    if memo is not None and (world.tick + ship.id) % 3 and "ahead" in memo:
        return memo["ahead"]
    terrain = world.terrain
    out = None
    if len(terrain):
        reach = ship.speed * LOOK_AHEAD + 40.0
        hit, t, k = terrain.segment_hits(world.arena, ship.pos[None, :], (ship.forward * reach)[None, :],
                                         margin=30.0, ground=False)
        if hit[0]:
            out = int(k[0]), float(t[0]) * reach
    if memo is not None:
        memo["ahead"] = out
    return out


def _wall_turn(arena, ship) -> float:
    """Which way to turn (-1 left, 1 right) if the ship has to turn now to miss
    the walls, else 0. That's when flying on a moment longer would leave no
    half circle, either way, that stays clear of them."""
    if not arena.walls or not ship.spec.yaw_rate:
        return 0.0
    radius = ship.speed / ship.spec.yaw_rate
    lag = ship.speed * WALL_LAG
    reach = 2.0 * radius + lag + WALL_GAP
    if arena.wall_room(ship.pos) > reach:
        return 0.0
    ahead = ship.forward * np.array([1.0, 0.0, 1.0])
    ahead /= max(float(np.linalg.norm(ahead)), 1e-9)
    to_wall = np.where(ahead > 0, arena.size - ship.pos, ship.pos)
    if not any(abs(ahead[i]) > 0.02 and to_wall[i] < reach for i in (0, 2)):
        return 0.0                                     # heading away from them, or along them
    right = np.array([ahead[2], 0.0, -ahead[0]])
    start = ship.pos + ahead * lag
    best, best_room = 0.0, -np.inf
    for side in (-1.0, 1.0):
        arc = start + radius * (np.outer(np.sin(HALF_CIRCLE), ahead)
                                + side * np.outer(1.0 - np.cos(HALF_CIRCLE), right))
        clear = float(np.minimum(arc, arena.size - arc)[:, [0, 2]].min())
        clear += 10.0 * side * float(ship.ang_vel[1])    # prefer to go on turning the way it is
        if clear > best_room:
            best, best_room = side, clear
    return best if best_room < WALL_GAP else 0.0


def terrain_safety(world, ship, ctl: ControlState, memo: dict | None = None) -> ControlState:
    """Override the stick when the ground, a roof, a wall or a structure is coming up."""
    spec = ship.spec
    _, climb = heading_climb(ship.forward)
    alt = float(ship.pos[1])
    # Height lost while levelling out from a dive, if it starts now.
    sink = 0.0
    if climb < 0 and spec.pitch_rate:
        sink = ship.speed * (-climb) * (-climb / spec.pitch_rate) * 0.6 + ship.speed * -climb * 0.15
    lowest = (FLOOR - (alt - sink)) / 200.0          # -1 well clear .. 0 at the floor .. + below it
    pitch = max(ctl.pitch, max(-1.0, min(1.0, lowest * 2 if lowest > 0 else lowest)))
    arena = world.arena
    if arena.roof:                                   # the same, upside down
        rise = 0.0
        if climb > 0 and spec.pitch_rate:
            rise = ship.speed * climb * (climb / spec.pitch_rate) * 0.6 + ship.speed * climb * 0.15
        highest = (FLOOR - (arena.ceiling - alt - rise)) / 200.0
        pitch = min(pitch, -max(-1.0, min(1.0, highest * 2 if highest > 0 else highest)))
    yaw, throttle = ctl.yaw + ctl.roll, ctl.throttle

    terrain = world.terrain
    ahead = _structure_ahead(world, ship, memo)
    if ahead is not None:
        k, dist = ahead
        if not terrain.hangs(k) and terrain.top(k) + 45.0 < min(
                alt + dist * 0.45, arena.ceiling - (FLOOR if arena.roof else 20.0)):
            pitch = 1.0                                            # climb over it
        elif terrain.hangs(k) and terrain.bottom(k) - 45.0 > max(alt - dist * 0.45, FLOOR):
            pitch = -1.0                                           # dive under it
        else:                                                      # turn away from it
            rel = world.arena.delta(ship.pos, terrain.center[k])
            yaw = -1.0 if float(rel @ ship.R[0]) > 0 else 1.0
            pitch = min(pitch, 0.0) if terrain.hangs(k) else max(pitch, 0.0)
            throttle = -1.0
    yaw = _wall_turn(arena, ship) or yaw
    return replace(ctl, pitch=pitch, yaw=max(-1.0, min(1.0, yaw)), roll=0.0, throttle=throttle)


class CombatBot:
    def __init__(self, ship_id: int, rng: np.random.Generator, difficulty: str = "normal"):
        self.ship_id = ship_id
        self.rng = rng
        self.skill = DIFFICULTIES[difficulty]
        self.look_timer = float(rng.uniform(0, self.skill.reaction))
        self.target_id = 0
        self.seen_pos: np.ndarray | None = None     # target position at the last look
        self.seen_vel = np.zeros(3)
        self.seen_age = 0.0
        self.error = np.zeros(3)                    # aiming error (unit-ish offset)
        self.evading = 0.0
        self.jink = (0.0, 0.0, 0.0)
        self.trigger_time = 0.0
        self.pause = 0.0
        self.cooling = False        # holding fire so the guns don't overheat
        self.turning = 0.0          # seconds spent in a close turning fight
        self.extending = 0.0
        self.want_missile = False
        self.breaking = 0.0
        self.break_dir = 1.0
        # In Capital Ships matches, raiders go after the enemy capital ship;
        # the rest mostly fight fighters (and defend their own).
        self.raider = ship_id % 3 == 0
        self.goal_powerup = 0       # id of a power-up we're flying to (0 = none)
        self.memo: dict = {}        # terrain_safety's notes between ticks

    # ---- perception -------------------------------------------------------
    def _threat(self, world, ship):
        """An enemy close behind with its nose on us, if any."""
        for e in world.enemies_of(ship):
            if e.is_turret:
                continue                             # it always faces us, but it isn't on our tail
            rel = world.arena.delta(e.pos, ship.pos)
            d = float(np.linalg.norm(rel))
            if 1e-6 < d < TAIL_RANGE and float(rel @ e.forward) / d > math.cos(TAIL_CONE):
                return e
        return None

    def _choose_target(self, world, ship):
        enemies = world.enemies_of(ship)
        if not enemies:
            return None
        attacker = world.ships.get(ship.last_attacker)
        if attacker is not None and attacker.gunner:
            attacker = world.ships.get(attacker.post)
        if attacker in enemies and ship.since_hit < 2.5:
            if attacker.is_turret:                   # go for the ship, not its guns
                return world.capital_of(attacker.team)
            return attacker
        current = world.ships.get(self.target_id)

        rel = world.arena.delta(ship.pos, np.array([e.pos for e in enemies]))
        dist = np.linalg.norm(rel, axis=1)
        ahead = rel @ ship.forward / np.maximum(dist, 1e-6)
        hidden = ~world.lines_clear(ship.pos, rel) & (dist < 2000)

        def cost(k):
            e = enemies[k]
            c = dist[k] * (1.6 - 0.6 * ahead[k])     # prefer targets in front
            if e.is_capital:
                c *= 0.5 if self.raider else 3.0
            elif e.is_turret:
                c *= 0.75 if self.raider else 3.0    # now and then, on the way in
            elif e.is_gun:
                c *= 0.9 if self.raider else 1.8     # pilots first, mostly
            if hidden[k]:
                c *= 1.6                             # behind a structure
            return c * (0.7 if e is current else 1.0)  # and some loyalty
        return enemies[min(range(len(enemies)), key=cost)]

    def _look(self, world, ship):
        sk = self.skill
        target = self._choose_target(world, ship)
        self.target_id = target.id if target else 0
        if target:
            self.seen_pos = target.pos.copy()
            self.seen_vel = target.velocity.copy()
            self.seen_age = 0.0
            self.error = self.rng.normal(size=3) * sk.aim_error
        else:
            self.seen_pos = None
        self.goal_powerup = self._pick_powerup(world, ship, target)
        under_fire = ship.since_hit < 1.5
        if (target is not None and ship.lock_progress >= 1.0 and ship.missiles > 0
                and float(np.linalg.norm(world.arena.delta(ship.pos, target.pos))) > 350
                and self.rng.random() < sk.missile_rate * sk.reaction):
            self.want_missile = True
        if (self.evading <= 0 and under_fire and self._threat(world, ship) is not None
                and self.rng.random() < sk.evade):
            self.evading = float(self.rng.uniform(0.8, 1.8))
            self.jink = (float(self.rng.choice([-1, 1])), float(self.rng.uniform(-0.6, 0.6)),
                         float(self.rng.choice([-1, 1])))

    def _pick_powerup(self, world, ship, target) -> int:
        """A power-up worth a detour: one we need, or one close by when no fight is."""
        if not world.powerups:
            return 0
        fight = (float(np.linalg.norm(world.arena.delta(ship.pos, target.pos)))
                 if target is not None else 1e9)
        best, best_d = 0, 1e9
        for pu in world.powerups:
            d = float(np.linalg.norm(world.arena.delta(ship.pos, pu.pos)))
            need = ((pu.kind == "shield" and ship.shields < 0.5 * ship.spec.max_shields)
                    or (pu.kind == "missiles" and ship.missiles == 0))
            if (need and d < 1600) or (d < 900 and fight > 900):
                if d < best_d:
                    best, best_d = pu.id, d
        return best

    # ---- decision ---------------------------------------------------------
    def think(self, world, dt: float) -> ControlState:
        ship = world.ships.get(self.ship_id)
        if ship is None or not ship.alive:
            self.trigger_time = 0.0
            return ControlState()
        return terrain_safety(world, ship, self._decide(world, ship, dt), self.memo)

    def _decide(self, world, ship, dt: float) -> ControlState:
        sk = self.skill
        self.look_timer -= dt
        if self.look_timer <= 0:
            self.look_timer = sk.reaction
            self._look(world, ship)
        self.seen_age += dt
        arena = world.arena

        # Avoid ramming: predict the closest approach to every ship nearby (for
        # a capital ship, to the nearest part of its hull).
        others, positions = world.alive_positions()
        offsets = arena.delta(ship.pos, positions)
        near = np.einsum("ij,ij->i", offsets, offsets) < 1000.0 ** 2
        if arena.ports:
            near |= np.array([world.halfway(s) for s in others], bool)
        near = np.nonzero(near)[0]
        if len(near):                # a quick look at all of them picks out the ones worth a close one
            vrel = np.array([others[j].velocity for j in near]) - ship.velocity
            rel = offsets[near]
            t = -np.einsum("ij,ij->i", rel, vrel) / np.maximum(np.einsum("ij,ij->i", vrel, vrel), 1e-6)
            miss = np.linalg.norm(rel + vrel * t[:, None], axis=1)
            close = (t > -0.01) & (t < AVOID_TIME + 0.01) & (miss < AVOID_MISS + 0.01)
            near = [j for j, c in zip(near, close) if c or others[j].is_capital]
        for j in near:
            other = others[j]
            if other is ship:
                continue
            margin = AVOID_MISS
            if other.is_capital:
                centers, hull_r = world.hit_spheres(other, 0.0)
                d = np.linalg.norm(arena.delta(ship.pos, centers), axis=1)
                rel = arena.delta(ship.pos, centers[int(np.argmin(d))])
                margin = AVOID_MISS + hull_r
            else:
                rel = arena.delta(ship.pos, other.pos)
            vrel = other.velocity - ship.velocity
            vv = float(vrel @ vrel)
            t = -float(rel @ vrel) / vv if vv > 1e-6 else 0.0
            if 0.0 <= t <= AVOID_TIME:
                miss = rel + vrel * t
                if float(np.linalg.norm(miss)) < margin:
                    # Turn away from where the other ship will be.
                    away = -miss
                    away -= (away @ ship.forward) * ship.forward
                    n = float(np.linalg.norm(away))
                    away = away / n if n > 1e-3 else ship.R[1]
                    p, y, r = steer_toward(ship, ship.forward * 0.3 + away, 1.0)
                    return ControlState(pitch=p, yaw=y, roll=r, throttle=1.0,
                                        select_target=self.target_id)

        # Missile defence: run, then break hard when it gets close.
        running = False
        if ship.incoming:
            chasing = [m for m in world.missiles if m.target_id == ship.id]
            nearest = min(chasing, key=lambda m: float(np.linalg.norm(arena.delta(m.pos, ship.pos))),
                          default=None)
            if nearest is not None:
                rel = arena.delta(ship.pos, nearest.pos)
                if float(np.linalg.norm(rel)) < sk.dodge_dist and self.breaking <= 0:
                    self.breaking = 1.2
                    self.break_dir = 1.0 if float(rel @ ship.R[0]) >= 0 else -1.0   # turn into it
            running = True
        if self.breaking > 0:
            self.breaking -= dt
            return ControlState(yaw=self.break_dir, pitch=0.3, throttle=1.0, select_target=self.target_id)

        if self.evading > 0:
            self.evading -= dt
            jp, jy, jr = self.jink
            wobble = math.sin(world.time * 5.0 + self.ship_id)
            return ControlState(pitch=jp * (0.7 + 0.3 * wobble), yaw=jy, roll=jr * wobble,
                                throttle=1.0, select_target=self.target_id)

        if self.extending > 0:
            self.extending -= dt
            return ControlState(roll=0.0, throttle=1.0, select_target=self.target_id)

        if self.goal_powerup:
            pu = next((p for p in world.powerups if p.id == self.goal_powerup), None)
            if pu is None:
                self.goal_powerup = 0
            else:
                rel = arena.delta(ship.pos, pu.pos)
                p, y, r = steer_toward(ship, rel / max(float(np.linalg.norm(rel)), 1e-6), sk.gain)
                return ControlState(pitch=p, yaw=y, roll=r, throttle=1.0, select_target=self.target_id)

        if self.seen_pos is None:
            # Nobody to fight: cruise in a lazy curve.
            return ControlState(yaw=0.15, throttle=-0.2)

        # Where the target probably is now, and where to aim to hit it.
        guess = self.seen_pos + self.seen_vel * self.seen_age
        rel = arena.delta(ship.pos, arena.wrap(guess))
        dist = float(np.linalg.norm(rel))
        aim = lead_point(rel, self.seen_vel, world.tuning.laser.speed + ship.speed)
        aim_dir = aim / max(float(np.linalg.norm(aim)), 1e-6) + self.error
        aim_dir /= np.linalg.norm(aim_dir)
        pitch, yaw, roll = steer_toward(ship, aim_dir, sk.gain)

        # Throttle: slow down to turn tighter (turn rate is fixed, so a slower
        # ship flies a smaller circle); otherwise close in when far, match
        # speed when near, ease off when too close.
        target = world.ships.get(self.target_id)
        off_nose = math.acos(max(-1.0, min(1.0, float(aim_dir @ ship.forward))))
        if off_nose > 0.6 and dist < 550:
            self.turning += dt
            if self.turning > STALEMATE_TIME:
                self.turning = 0.0
                self.extending = EXTEND_TIME * float(self.rng.uniform(0.7, 1.3))
        else:
            self.turning = max(0.0, self.turning - dt)
        if off_nose > 0.6 and dist < 1400:
            throttle = -1.0
        elif dist > 1000:
            throttle = 1.0
        elif target is not None and dist > 300:
            throttle = 1.0 if ship.speed < target.speed + 40 else -1.0
        else:
            throttle = -1.0

        # Strafing runs on a capital ship, its turrets or a gun: pull out before getting too close.
        if target is not None and (target.is_capital or target.is_turret) and dist < 420:
            self.extending = EXTEND_TIME * float(self.rng.uniform(0.6, 1.0))
        elif target is not None and target.is_gun and dist < 260:
            self.extending = EXTEND_TIME * float(self.rng.uniform(0.5, 0.8))

        # Trigger discipline.
        # The cone widens by the target's apparent size: close targets are big.
        radius = 20.0
        if target is not None:
            radius = world.tuning.capital.length * 0.3 if target.is_capital else target.spec.radius
        fire = off_nose < sk.fire_cone + math.atan(radius / max(dist, 1.0)) and dist < sk.fire_range
        if fire and target is not None and not world.line_clear(ship.pos, target.pos):
            fire = False                             # a rock is in the way
        if sk.burst > 0:
            if self.pause > 0:
                self.pause -= dt
                fire = False
            elif fire:
                self.trigger_time += dt
                if self.trigger_time > sk.burst:
                    self.trigger_time = 0.0
                    self.pause = float(self.rng.uniform(0.3, 0.8))
        # Let hot guns cool before they lock up.
        self.cooling = ship.heat > (HEAT_RESUME if self.cooling else HEAT_LIMIT)
        fire = fire and not self.cooling
        if running:
            throttle = 1.0
        missile, self.want_missile = self.want_missile, False
        return ControlState(pitch=pitch, yaw=yaw, roll=roll, throttle=throttle, fire=fire,
                            missile=missile, select_target=self.target_id)


class WanderBot:
    """Harmless drone that drifts around (used for target practice)."""

    def __init__(self, ship_id: int, rng: np.random.Generator):
        self.ship_id = ship_id
        self.rng = rng
        self.state = ControlState()
        self.timer = 0.0
        self.memo: dict = {}

    def think(self, world, dt: float) -> ControlState:
        self.timer -= dt
        if self.timer <= 0.0:
            self.timer = float(self.rng.uniform(1.0, 3.5))
            p, y = self.rng.uniform(-0.6, 0.6, size=2)
            self.state = ControlState(pitch=p, yaw=y, throttle=float(self.rng.uniform(-0.3, 0.3)))
        ship = world.ships.get(self.ship_id)
        if ship is None or not ship.alive:
            return self.state
        return terrain_safety(world, ship, self.state, self.memo)
