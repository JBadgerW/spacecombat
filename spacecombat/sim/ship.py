"""Ships and the arcade flight model.

Arcade flight, low over the enemy base: the ship always moves the way its nose
points, and it can't loop, roll or fly upside down.

  * Stick left/right turns. The ship banks into the turn by itself.
    (Yaw and roll inputs both turn, so any device's left/right works.)
  * Stick forward/back sets the climb angle, up to `max_climb` either way.
    Let go and the ship levels off.
  * Near the ceiling the steepest allowed climb shrinks to nothing (see
    Arena.band), so at the ceiling the ship always noses over into level flight.
  * Throttle sets the speed between a minimum cruise speed and a maximum.

Turn and climb rates ease toward what the stick asks for, so keyboard input
feels smooth instead of twitchy. The state is just pos, R, ang_vel and
throttle (heading and climb are read back out of R), so LAN prediction can
replay it exactly.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..input.controls import ControlState
from ..math3d import IDENTITY, attitude, heading_climb
from .view import View
from .arena import Arena


@dataclass
class ShipSpec:
    min_speed: float = 85.0        # units / second
    max_speed: float = 380.0
    yaw_rate: float = 1.2          # turn rate (radians / second) at full stick
    pitch_rate: float = 1.1        # fastest change of climb angle (radians / second)
    max_climb: float = 0.6         # steepest climb or dive (radians, ~34 deg)
    max_bank: float = 1.0          # bank angle (radians) in the tightest turn: just for looks
    turn_response: float = 7.0     # how quickly turn rate follows the stick (1/s)
    throttle_rate: float = 0.7     # throttle fraction per second at full input
    radius: float = 20.0           # body radius (ramming, missile fuse)
    hit_radius: float = 0.0        # laser bolts hit within this of its centre (0 = the laser's own)
    max_shields: float = 100.0
    max_hull: float = 50.0         # a player's: damage it takes once the shields are down (never recharges)
    bot_hull: float = 0.0          # the same for bots
    shield_regen: float = 6.0      # points / second ...
    regen_delay: float = 5.0       # ... once this long has passed without a hit


@dataclass
class Ship:
    id: int
    name: str
    team: int = 0                  # 0 = no team (free-for-all)
    color: int = 0                 # palette index, used by the renderer
    spec: ShipSpec = field(default_factory=ShipSpec)
    pos: np.ndarray = field(default_factory=lambda: np.zeros(3))
    R: np.ndarray = field(default_factory=lambda: IDENTITY.copy())
    throttle: float = 0.5
    ang_vel: np.ndarray = field(default_factory=lambda: np.zeros(3))  # pitch, yaw, roll rates
    sector: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=int))
    aim_assist: float = 0.0        # radians; the pilot's preference (bots use 0)
    kind: str = "fighter"          # "fighter", "capital" or "turret" (capital.py), or "gun" (terrain.py)

    # Fighters only: which ship it is (see hangar.py). A pilot who asks for another
    # gets it when they next respawn; world.fit() brings `spec` into line.
    craft: str = "dart"
    wanted_craft: str = "dart"

    # Turrets only: the capital ship it's mounted on, and where (ship-local)
    carrier: "Ship | None" = field(default=None, repr=False, compare=False)
    mount: np.ndarray | None = field(default=None, repr=False, compare=False)

    # Pilots who crew a gun instead of flying (see gunnery.py). The pilot keeps
    # this record, with its name and score, whichever gun they are in.
    gunner: bool = False
    post: int = 0                  # the gun they're in (0 = waiting for one)
    wanted_post: int = 0           # the gun they asked for (0 = any)
    manned_by: int = 0             # guns and turrets: the pilot in it (0 = it runs itself)

    # Combat state
    alive: bool = True
    shields: float = 100.0
    hull: float = 0.0              # see max_hull (a carrier's hull is its `shields`)
    since_hit: float = 99.0        # seconds since last damage
    invulnerable: float = 0.0      # seconds of spawn protection left
    respawn_timer: float = 0.0
    fire_cooldown: float = 0.0
    cannon: int = 0                # which muzzle fires next
    heat: float = 0.0              # gun heat, 0..1
    overheated: bool = False       # guns locked until they're completely cool
    overheats: int = 0             # times the guns have overheated this life
    target_id: int = 0             # 0 = no target
    cycle_held: bool = False       # for edge-detecting the next-target button
    cycled: set = field(default_factory=set)   # ids next-target has been through since the last shot
    view: View = View()            # what the pilot has on screen (for next-target)
    last_attacker: int = 0
    last_hit_time: float = -99.0
    kills: int = 0
    deaths: int = 0
    hull_damage: float = 0.0       # done to the enemy carrier
    # Missiles
    missiles: int = 0
    missile_cooldown: float = 0.0
    missile_held: bool = False     # for edge-detecting the missile button
    lock_progress: float = 0.0     # 0..1; 1 = locked on target_id
    reload_timer: float = 0.0      # turrets: seconds until a full load again (0 = not reloading)
    incoming: int = 0              # missiles currently homing on this ship
    rapid: float = 0.0             # seconds of rapid fire left (power-up)
    armed: bool = False            # starts every life with missiles and full-rate guns (bots)
    full_rate: bool = False        # guns fire at the full rate (False = slow, as players start)

    def __post_init__(self):
        self.shields = self.spec.max_shields
        self.hull = self.max_hull
        self.snap()

    def snap(self) -> None:
        """Make the previous pose equal the current one (no interpolation streak)."""
        self.prev_pos = self.pos.copy()
        self.prev_R = self.R.copy()

    @property
    def is_capital(self) -> bool:
        return self.kind == "capital"

    @property
    def is_pilot(self) -> bool:
        """A player or bot, whether flying or in a gun. These have the scores."""
        return self.kind == "fighter"

    @property
    def is_fighter(self) -> bool:
        """A pilot's ship that is flying (or will be, when it respawns)."""
        return self.kind == "fighter" and not self.gunner

    @property
    def max_hull(self) -> float:
        """The hull it starts each life with: only ships that are flown have one."""
        if not self.is_fighter:
            return 0.0
        return self.spec.bot_hull if self.armed else self.spec.max_hull

    @property
    def is_gun(self) -> bool:
        """A ground gun."""
        return self.kind == "gun"

    @property
    def is_turret(self) -> bool:
        """One of a capital ship's turrets."""
        return self.kind == "turret"

    @property
    def speed(self) -> float:
        s = self.spec
        return s.min_speed + self.throttle * (s.max_speed - s.min_speed)

    @property
    def up_sign(self) -> float:
        """-1 for a gun, turret or carrier hanging upside down from a roof, else 1."""
        return -1.0 if self.R[1, 1] < 0 else 1.0

    @property
    def forward(self) -> np.ndarray:
        return self.R[2]

    @property
    def velocity(self) -> np.ndarray:
        if self.carrier is not None:             # a turret goes where its carrier goes
            return self.carrier.velocity
        if self.gunner:
            return np.zeros(3)
        return self.R[2] * self.speed

    def reset_heat(self) -> None:
        self.heat, self.overheated, self.overheats = 0.0, False, 0

    def cool_time(self, laser) -> float:
        """Seconds the guns take to cool from full heat: longer after every overheat."""
        return laser.cool_time * laser.cool_growth ** max(0, self.overheats - 1)

    def update_heat(self, firing: bool, laser, dt: float) -> None:
        """Warm the guns while they fire and cool them otherwise. At full heat
        they lock, and stay locked until there's no heat left."""
        if firing and not self.overheated:
            self.heat += dt / max(laser.heat_time, 1e-6)
            if self.heat >= 1.0 - 1e-6:
                self.heat, self.overheated = 1.0, True
                self.overheats += 1
        else:
            self.heat -= dt / max(self.cool_time(laser), 1e-6)
            if self.heat <= 1e-6:
                self.heat, self.overheated = 0.0, False

    def step(self, ctl: ControlState, dt: float, arena: Arena) -> None:
        s = self.spec
        self.prev_pos = self.pos.copy()
        self.prev_R = self.R.copy()

        if ctl.throttle == 0.0 and ctl.throttle_set >= 0.0:
            # Follow an absolute throttle lever, at twice the normal rate.
            step = 2.0 * s.throttle_rate * dt
            self.throttle += float(np.clip(ctl.throttle_set - self.throttle, -step, step))
        else:
            self.throttle += ctl.throttle * s.throttle_rate * dt
        self.throttle = float(np.clip(self.throttle, 0.0, 1.0))

        heading, climb = heading_climb(self.R[2])
        k = min(1.0, s.turn_response * dt)

        # Turn: left/right on any axis.
        turn = max(-1.0, min(1.0, ctl.yaw + ctl.roll))
        self.ang_vel[1] += (turn * s.yaw_rate - self.ang_vel[1]) * k
        heading += self.ang_vel[1] * dt

        # Climb: the stick sets the climb angle; the ceiling caps it (unless it's solid).
        room = (arena.ceiling - self.pos[1]) / max(arena.band, 1e-6)
        limit = s.max_climb * (1.0 if arena.roof else max(0.0, min(1.0, room)))
        want = min(max(-1.0, min(1.0, ctl.pitch)) * s.max_climb, limit)
        rate = max(-s.pitch_rate, min(s.pitch_rate, (want - climb) * 4.0))
        self.ang_vel[0] += (rate - self.ang_vel[0]) * k
        climb = max(-s.max_climb, min(s.max_climb, climb + self.ang_vel[0] * dt))

        bank = self.ang_vel[1] / s.yaw_rate * s.max_bank if s.yaw_rate else 0.0
        self.ang_vel[2] = 0.0
        self.R = attitude(heading, climb, bank)

        new_pos = self.pos + self.R[2] * self.speed * dt
        new_pos[1] = min(new_pos[1], arena.ceiling)
        self.sector += arena.crossings(new_pos)
        self.pos = arena.inside(arena.wrap(new_pos))      # (out through a port, or stopped by the wall)
