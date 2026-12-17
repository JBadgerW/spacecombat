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
    min_speed: float = 140.0       # units / second
    max_speed: float = 650.0
    pitch_rate: float = 1.7        # radians / second at full stick
    yaw_rate: float = 1.2
    roll_rate: float = 2.8
    turn_response: float = 7.0     # how quickly turn rate follows the stick (1/s)
    throttle_rate: float = 0.7     # throttle fraction per second at full input
    radius: float = 20.0           # collision radius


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

    def __post_init__(self):
        self.prev_pos = self.pos.copy()
        self.prev_R = self.R.copy()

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
