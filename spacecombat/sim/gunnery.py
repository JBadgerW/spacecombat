"""Guns with a pilot in them: a carrier's turrets and the base's ground guns.

The pilot (a Ship with `gunner` set) isn't in the arena: the gun is. The pilot's
record holds the name, the score, the aim and the target, and copies the gun's
condition so that the HUD, sounds and network find it in the usual place. The
gun keeps its own damage, missiles and reload time, whoever is in it.

A manned gun has the range, damage and missiles it has on its own, but fires
faster (`fire_rate`). The aiming is the pilot's: it goes where they point it,
without the random scatter.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..input.controls import ControlState
from ..math3d import attitude, heading_climb, wrap_angle
from .events import LaserFired, MissileFired, Respawned
from .weapons import Missile

TOP = math.radians(85.0)                # the steepest it points
EYE = 6.0                               # the gunner looks out this far above the barrel


@dataclass(frozen=True)
class GunnerSpec:
    """How a gun swings and fires for the pilot in it (`gunner` in the tuning)."""
    traverse: float = 200.0             # degrees / second round, at full stick ...
    elevate: float = 130.0              # ... and up and down
    spin_up: float = 7.0                # how quickly it gets up to speed ...
    spin_down: float = 25.0             # ... and stops (1/s)
    fire_rate: float = 3.0              # times as fast as the gun fires on its own


@dataclass(frozen=True)
class GunStats:
    """What a gun can do with a pilot in it, whichever kind it is."""
    range: float
    cooldown: float
    damage: float
    bolt_speed: float
    rebuild: float
    dip: float                          # how far below level it points (radians)
    missiles: int = 0                   # a full load; the rest only matters if it has some
    missile_min: float = 0.0
    missile_range: float = 0.0
    lock_time: float = 1.0
    missile_cooldown: float = 0.0
    reload: float = 0.0


def stats(tuning, gun) -> GunStats:
    rate = tuning.gunner.fire_rate
    if gun.is_turret:
        c = tuning.capital
        return GunStats(c.turret_range, c.turret_cooldown / rate, c.turret_damage, c.turret_bolt_speed,
                        c.turret_rebuild, math.asin(0.15), c.turret_missiles, c.turret_missile_min,
                        c.turret_missile_range, c.turret_lock_time, c.turret_missile_cooldown, c.turret_reload)
    g = tuning.guns
    return GunStats(g.range, g.cooldown / rate, g.damage, g.bolt_speed, g.rebuild, math.asin(0.1))


def limits(tuning, gun) -> tuple[float, float]:
    """(lowest, highest) it points, in radians above the horizon."""
    dip = stats(tuning, gun).dip
    return (-dip, TOP) if gun.up_sign > 0 else (-TOP, dip)


def muzzle(world, gun) -> np.ndarray:
    if gun.is_turret:
        return gun.pos.copy()
    return gun.pos + np.array([0.0, world.tuning.guns.radius * 0.4 * gun.up_sign, 0.0])


def bolt_life(s: GunStats) -> float:
    return s.range / s.bolt_speed + 0.05


# ---- names ------------------------------------------------------------------
def battery(world, team: int) -> list:
    """A carrier's turrets, from the bow to the stern."""
    return sorted(world.turrets_of(team), key=lambda t: -float(t.mount[2]) if t.mount is not None else 0.0)


def station_name(world, gun) -> str:
    if not gun.is_turret:
        return gun.name
    guns = battery(world, gun.team)
    k = guns.index(gun)
    return f"{('FORE', 'MIDSHIPS', 'AFT')[k] if len(guns) == 3 else k + 1} TURRET"


def turret_number(world, gun) -> int:
    """1 for a carrier's turret nearest the bow, and so on; 0 for anything else."""
    return battery(world, gun.team).index(gun) + 1 if gun is not None and gun.is_turret else 0


# ---- who is in which gun ---------------------------------------------------
def free_guns(world, pilot) -> list:
    """The guns this pilot could take over now, best first: their own carrier's
    turrets, then the ground guns, the closest to where they are first."""
    def far(gun):
        return float(np.linalg.norm(world.arena.delta(pilot.pos, gun.pos)))
    own = [t for t in world.turrets_of(pilot.team)] if pilot.team else []
    return [g for group in (own, world.guns()) for g in sorted(group, key=far) if g.alive and not g.manned_by]


def spare_gun(world, pilot):
    """With no gun free, the one that's rebuilt early for this pilot: the destroyed
    ground gun closest to their carrier (or to where they are, without one).
    None if every ground gun is standing, with someone in it."""
    carrier = world.capital_of(pilot.team) if pilot.team else None
    here = (carrier or pilot).pos
    return min((g for g in world.guns() if not g.alive),
               key=lambda g: float(np.linalg.norm(world.arena.delta(here, g.pos))), default=None)


def next_rebuild(world, pilot) -> float:
    """Seconds until a gun this pilot could use is rebuilt."""
    guns = world.guns() + (world.turrets_of(pilot.team) if pilot.team else [])
    return min((g.respawn_timer for g in guns if not g.alive), default=0.0)


def man(world, pilot, gun) -> None:
    """Put a pilot in a gun, which stays just as it is."""
    pilot.gunner, pilot.post, pilot.wanted_post = True, gun.id, 0
    gun.manned_by = pilot.id
    gun.target_id, gun.lock_progress = 0, 0.0
    gun.missile_cooldown = max(0.0, gun.missile_cooldown)
    gun.fire_cooldown = min(max(0.0, gun.fire_cooldown), stats(world.tuning, gun).cooldown)
    pilot.alive = True
    pilot.carrier = gun.carrier
    pilot.respawn_timer = pilot.invulnerable = pilot.rapid = 0.0
    pilot.throttle = 0.0
    pilot.ang_vel = np.zeros(3)
    pilot.lock_progress = 0.0
    pilot.cycled.clear()
    pilot.reset_heat()
    heading, climb = heading_climb(gun.R[2])
    pilot.R = attitude(heading, climb)
    sync(world, pilot)
    pilot.snap()


def vacate(world, gun) -> None:
    """The pilot is gone; the gun looks after itself again (if it's still there)."""
    pilot = world.ships.get(gun.manned_by)
    gun.manned_by = 0
    if pilot is not None:
        pilot.post = 0
        pilot.incoming = 0
        pilot.target_id, pilot.lock_progress = 0, 0.0


def sync(world, pilot) -> None:
    """Copy the gun's place and condition to its pilot's record."""
    gun = world.ships[pilot.post]
    pilot.pos, pilot.prev_pos = gun.pos.copy(), gun.prev_pos.copy()
    pilot.shields = gun.shields
    pilot.missiles, pilot.incoming = gun.missiles, gun.incoming
    pilot.since_hit, pilot.last_hit_time = gun.since_hit, gun.last_hit_time
    pilot.fire_cooldown, pilot.missile_cooldown = gun.fire_cooldown, gun.missile_cooldown
    pilot.reload_timer = gun.reload_timer


# ---- each tick --------------------------------------------------------------
def turn(pilot, gun, ctl: ControlState, dt: float, tuning) -> None:
    """Swing the gun with the stick. (LAN clients do this ahead of the host.)"""
    pilot.prev_R = pilot.R.copy()
    heading, climb = heading_climb(pilot.R[2])
    low, high = limits(tuning, gun)
    spec = tuning.gunner
    for axis, stick, top in ((1, ctl.yaw + ctl.roll, math.radians(spec.traverse)),
                             (0, ctl.pitch, math.radians(spec.elevate))):
        stick = max(-1.0, min(1.0, stick))
        want = stick * (0.45 + 0.55 * abs(stick)) * top          # finer near the centre
        now = float(pilot.ang_vel[axis])
        rate = spec.spin_up if abs(want) > abs(now) and want * now >= 0 else spec.spin_down
        pilot.ang_vel[axis] = now + (want - now) * min(1.0, rate * dt)
    aimed = climb + pilot.ang_vel[0] * dt
    climb = max(low, min(high, aimed))
    if climb != aimed:
        pilot.ang_vel[0] = 0.0                                    # against the stop
    heading = wrap_angle(heading + pilot.ang_vel[1] * dt)
    pilot.R = attitude(heading, climb)
    gun.R = attitude(heading, climb, 0.0 if gun.up_sign > 0 else np.pi)


def lock_state(world, pilot, gun) -> str:
    """Why the target can't be locked: "" if it can."""
    s = stats(world.tuning, gun)
    if not s.missiles:
        return "NO MISSILES"
    if gun.missiles <= 0:
        return "EMPTY"
    target = world.ships.get(pilot.target_id)
    if target is None or not target.alive:
        return "NO TARGET"
    if not target.is_fighter:
        return "PILOTS ONLY"
    rel = world.arena.delta(gun.pos, target.pos)
    dist = float(np.linalg.norm(rel))
    if dist > s.missile_range:
        return "TOO FAR"
    if dist < s.missile_min:
        return "TOO CLOSE"
    if target.invulnerable > 0:
        return "SHIELDED"
    if gun.missile_cooldown > 0:
        return "LOADING"
    m = world.tuning.missile
    cone = m.keep_cone if pilot.lock_progress >= 1.0 else m.lock_cone
    if math.acos(max(-1.0, min(1.0, float(rel @ pilot.forward) / max(dist, 1e-6)))) > cone:
        return "OFF AXIS"
    if not world.line_clear(gun.pos, target.pos):
        return "MASKED"
    return ""


def step(world, pilot, ctl: ControlState, dt: float, events: list) -> None:
    """One tick of a pilot who mans a gun, or is waiting for one."""
    if not pilot.alive:
        pilot.snap()
        pilot.respawn_timer = max(0.0, pilot.respawn_timer - dt)
        if pilot.respawn_timer <= 0:
            free = free_guns(world, pilot)
            spare = None if free else spare_gun(world, pilot)
            if spare is not None:
                world.respawn(spare, events)
                spare.respawn_timer = 0.0
                free = [spare]
            if free:
                man(world, pilot, next((g for g in free if g.id == pilot.wanted_post), free[0]))
                events.append(Respawned(pilot.id))
        return
    gun = world.ships[pilot.post]
    s = stats(world.tuning, gun)
    sync(world, pilot)
    before = pilot.target_id
    world._update_target(pilot, ctl)
    turn(pilot, gun, ctl, dt, world.tuning)

    gun.since_hit += dt
    gun.fire_cooldown = max(0.0, gun.fire_cooldown - dt)
    gun.missile_cooldown = max(0.0, gun.missile_cooldown - dt)
    if gun.reload_timer > 0:
        gun.reload_timer = max(0.0, gun.reload_timer - dt)
        if gun.reload_timer <= 0:
            gun.missiles = s.missiles

    if pilot.target_id != before or lock_state(world, pilot, gun):
        pilot.lock_progress = 0.0
    else:
        pilot.lock_progress = min(1.0, pilot.lock_progress + dt / max(s.lock_time, dt))
    launch = ctl.missile and not pilot.missile_held
    pilot.missile_held = ctl.missile
    if launch and pilot.lock_progress >= 1.0:
        _launch(world, pilot, gun, s, events)
    if ctl.fire and gun.fire_cooldown <= 0:
        pos = muzzle(world, gun)
        vel = world._assisted_aim(pilot, pos, s.bolt_speed, s.range) * s.bolt_speed
        world.lasers.add(pos, vel, pilot.id, pilot.team, bolt_life(s), gun.id)
        gun.fire_cooldown = s.cooldown
        pilot.cycled.clear()
        events.append(LaserFired(pilot.id, pos, vel))
    sync(world, pilot)


def _launch(world, pilot, gun, s: GunStats, events: list) -> None:
    target = world.ships[pilot.target_id]
    if target.incoming:                              # one at a time per target
        return
    rel = world.arena.delta(gun.pos, target.pos)
    world.missiles.append(Missile(world._next_missile, pilot.id, pilot.team, target.id, gun.pos.copy(),
                                  rel / float(np.linalg.norm(rel)), world.tuning.missile.launch_boost,
                                  gun=gun.id))
    world._next_missile += 1
    target.incoming += 1
    gun.missiles -= 1
    gun.missile_cooldown = s.missile_cooldown
    if gun.reload_timer <= 0:
        gun.reload_timer = s.reload
    pilot.lock_progress = 0.0
    pilot.cycled.clear()
    events.append(MissileFired(pilot.id, target.id, gun.pos.copy()))
