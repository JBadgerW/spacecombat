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
    meet the target), banking so the target is "above" it and pulling, like a
    fighter pilot, because pitch is faster than yaw.
  * It fires when the lead point is inside its firing cone and within range.
  * It breaks off to avoid ramming, and jinks when an enemy on its tail is
    actually hitting it.
  * If it gets stuck circling an enemy at close range, it "extends": runs
    straight out at full throttle, then turns back in for a fresh pass.
  * Missiles: it launches now and then while it holds a lock. When a missile
    is chasing it, it runs at full throttle and breaks hard once the missile
    is within its dodge distance (aces break early, which usually works).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..input.controls import ControlState
from ..sim.aim import lead_point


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
    "ace": Difficulty("ACE", reaction=0.06, aim_error=0.012, gain=1.0, fire_cone=0.035,
                      fire_range=1700, evade=0.85, burst=0.0, missile_rate=1.0, dodge_dist=650),
}

CALLSIGNS = ["VIPER", "RAVEN", "NOVA", "KESTREL", "ZEPHYR", "COMET", "TALON", "ORBIT",
             "SABRE", "HALO", "EMBER", "GHOST"]

AVOID_TIME = 1.0          # look this many seconds ahead for collisions
AVOID_MISS = 75.0         # a predicted pass closer than this is a collision
TAIL_RANGE = 800.0        # an enemy this close behind, aiming at us, is a threat
TAIL_CONE = 0.25          # radians
STALEMATE_TIME = 4.0      # seconds of close turning fight before extending
EXTEND_TIME = 2.5         # seconds of running straight out before re-engaging


def steer_toward(ship, direction: np.ndarray, gain: float) -> tuple[float, float, float]:
    """Stick commands (pitch, yaw, roll) that turn the ship's nose toward `direction`."""
    x, y, z = ship.R @ direction            # target direction in the ship's own frame
    off = math.atan2(math.hypot(x, y), z)   # angle off the nose, 0..pi
    pitch_err = math.atan2(y, max(z, 0.0) + 1e-6) if z > 0 else (math.pi / 2 if y >= 0 else -math.pi / 2)
    yaw_err = math.atan2(x, max(z, 0.0) + 1e-6) if z > 0 else (math.pi / 2 if x >= 0 else -math.pi / 2)
    # Damp with current turn rates so the nose settles instead of wobbling.
    av = ship.ang_vel
    pitch = 6.0 * pitch_err - 0.45 * av[0]
    yaw = 6.0 * yaw_err - 0.45 * av[1]
    # Bank to put the target overhead when it's well off the nose.
    roll = 0.0
    if off > 0.25 and math.hypot(x, y) > 1e-6:
        bank = math.atan2(x, y)             # 0 when the target is straight "up"
        roll = 2.0 * bank * min(1.0, (off - 0.25) * 3)
    roll -= 0.25 * av[2]
    clamp = lambda v: max(-gain, min(gain, v))  # noqa: E731
    return clamp(pitch), clamp(yaw), clamp(roll)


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
        self.turning = 0.0          # seconds spent in a close turning fight
        self.extending = 0.0
        self.want_missile = False
        self.breaking = 0.0
        # In Capital Ships matches, raiders go after the enemy capital ship;
        # the rest mostly fight fighters (and defend their own).
        self.raider = ship_id % 3 == 0
        self.goal_powerup = 0       # id of a power-up we're flying to (0 = none)

    # ---- perception -------------------------------------------------------
    def _threat(self, world, ship):
        """An enemy close behind with its nose on us, if any."""
        for e in world.enemies_of(ship):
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
        if attacker in enemies and ship.since_hit < 2.5:
            return attacker
        current = world.ships.get(self.target_id)

        def cost(e):
            rel = world.arena.delta(ship.pos, e.pos)
            d = float(np.linalg.norm(rel))
            ahead = float(rel @ ship.forward) / max(d, 1e-6)
            c = d * (1.6 - 0.6 * ahead)              # prefer targets in front
            if e.is_capital:
                c *= 0.5 if self.raider else 3.0
            if d < 2000 and not world.line_clear(ship.pos, e.pos):
                c *= 1.6                             # hidden behind a rock
            return c * (0.7 if e is current else 1.0)  # and some loyalty
        return min(enemies, key=cost)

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
        sk = self.skill
        self.look_timer -= dt
        if self.look_timer <= 0:
            self.look_timer = sk.reaction
            self._look(world, ship)
        self.seen_age += dt
        arena = world.arena

        # Avoid ramming: predict the closest approach to every ship (for a
        # capital ship, to the nearest part of its hull).
        for other in world.ships.values():
            if other is ship or not other.alive:
                continue
            margin = AVOID_MISS
            if other.is_capital:
                centers, hull_r = world.hit_spheres(other, 0.0)
                d = np.linalg.norm(arena.delta(ship.pos, centers), axis=1)
                rel = arena.delta(ship.pos, centers[int(np.argmin(d))])
                margin = AVOID_MISS + hull_r
            else:
                rel = arena.delta(ship.pos, other.pos)
            if float(rel @ rel) > 1000.0 ** 2:
                continue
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

        # Avoid rocks the same way: where will we pass closest to each one?
        centers, radii = world.rocks()
        if len(radii):
            rel = arena.delta(ship.pos, centers)
            v = ship.velocity
            vv = max(float(v @ v), 1e-6)
            t = np.clip(rel @ v / vv, 0.0, AVOID_TIME)
            miss = rel - t[:, None] * v[None, :]
            gap = np.linalg.norm(miss, axis=1) - radii
            k = int(np.argmin(gap))
            if gap[k] < AVOID_MISS * 0.8 and float(rel[k] @ v) > 0:
                away = -miss[k]
                away -= (away @ ship.forward) * ship.forward
                n = float(np.linalg.norm(away))
                away = away / n if n > 1e-3 else ship.R[1]
                p, y, r = steer_toward(ship, ship.forward * 0.3 + away, 1.0)
                return ControlState(pitch=p, yaw=y, roll=r, throttle=0.0,
                                    select_target=self.target_id)

        # Missile defence: run, then break hard when it gets close.
        running = False
        if ship.incoming:
            near = min((float(np.linalg.norm(arena.delta(m.pos, ship.pos)))
                        for m in world.missiles if m.target_id == ship.id), default=1e9)
            if near < sk.dodge_dist:
                self.breaking = 1.2
            running = True
        if self.breaking > 0:
            self.breaking -= dt
            return ControlState(pitch=1.0, throttle=1.0, select_target=self.target_id)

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
            return ControlState(pitch=0.15, roll=0.1, throttle=-0.2)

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

        # Strafing runs on a capital ship: pull out before getting too close.
        if target is not None and target.is_capital and dist < 420:
            self.extending = EXTEND_TIME * float(self.rng.uniform(0.6, 1.0))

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

    def think(self, world, dt: float) -> ControlState:
        self.timer -= dt
        if self.timer <= 0.0:
            self.timer = float(self.rng.uniform(1.0, 3.5))
            p, y, r = self.rng.uniform(-0.6, 0.6, size=3)
            self.state = ControlState(pitch=p, yaw=y, roll=r * 0.5,
                                      throttle=float(self.rng.uniform(-0.3, 0.3)))
        return self.state
