"""Ships and the arcade flight model.

Arcade flight: the ship always moves the way its nose points. Throttle sets the
speed between a minimum cruise speed and a maximum. Turn rates are capped, and
the actual turn rate eases toward the commanded rate so keyboard input feels
smooth instead of twitchy.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from ..input.controls import ControlState
from ..math3d import IDENTITY, rotate_local
from .arena import Arena


@dataclass
class ShipSpec:
    min_speed: float = 85.0        # units / second
    max_speed: float = 380.0
    pitch_rate: float = 1.45       # radians / second at full stick
    yaw_rate: float = 1.0
    roll_rate: float = 2.4
    turn_response: float = 7.0     # how quickly turn rate follows the stick (1/s)
    throttle_rate: float = 0.7     # throttle fraction per second at full input
    radius: float = 20.0           # body radius (ramming, missile fuse)
    max_shields: float = 100.0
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
    kind: str = "fighter"          # "fighter" or "capital" (see capital.py)

    # Combat state
    alive: bool = True
    shields: float = 100.0
    since_hit: float = 99.0        # seconds since last damage
    invulnerable: float = 0.0      # seconds of spawn protection left
    respawn_timer: float = 0.0
    fire_cooldown: float = 0.0
    cannon: int = 0                # which muzzle fires next
    target_id: int = 0             # 0 = no target
    cycle_held: bool = False       # for edge-detecting the next-target button
    last_attacker: int = 0
    last_hit_time: float = -99.0
    kills: int = 0
    deaths: int = 0
    # Missiles
    missiles: int = 4
    missile_cooldown: float = 0.0
    missile_held: bool = False     # for edge-detecting the missile button
    lock_progress: float = 0.0     # 0..1; 1 = locked on target_id
    incoming: int = 0              # missiles currently homing on this ship
    turret_cd: list = field(default_factory=list)   # capital ships: per-turret cooldowns
    rapid: float = 0.0             # seconds of rapid fire left (power-up)

    def __post_init__(self):
        self.shields = self.spec.max_shields
        self.snap()

    def snap(self) -> None:
        """Make the previous pose equal the current one (no interpolation streak)."""
        self.prev_pos = self.pos.copy()
        self.prev_R = self.R.copy()

    @property
    def is_capital(self) -> bool:
        return self.kind == "capital"

    @property
    def speed(self) -> float:
        s = self.spec
        return s.min_speed + self.throttle * (s.max_speed - s.min_speed)

    @property
    def forward(self) -> np.ndarray:
        return self.R[2]

    @property
    def velocity(self) -> np.ndarray:
        return self.R[2] * self.speed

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

        target = np.array([ctl.pitch * s.pitch_rate, ctl.yaw * s.yaw_rate, ctl.roll * s.roll_rate])
        self.ang_vel += (target - self.ang_vel) * min(1.0, s.turn_response * dt)
        p, y, r = self.ang_vel * dt
        self.R = rotate_local(self.R, p, y, r)

        new_pos = self.pos + self.R[2] * self.speed * dt
        self.sector += arena.crossings(new_pos)
        self.pos = arena.wrap(new_pos)
