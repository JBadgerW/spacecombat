"""Device-independent control state.

Keyboard, mouse, joystick, bots and network players all produce a ControlState,
so the simulation never needs to know where its input came from.
This module must not import pygame (the simulation imports it).
"""
from __future__ import annotations

from dataclasses import dataclass


def _clamp(x: float) -> float:
    return -1.0 if x < -1.0 else 1.0 if x > 1.0 else x


@dataclass
class ControlState:
    pitch: float = 0.0      # -1..1, +1 = nose up
    yaw: float = 0.0        # -1..1, +1 = nose right
    roll: float = 0.0       # -1..1, +1 = roll right (right wing down)
    throttle: float = 0.0   # -1..1, rate of throttle change (+ = speed up)
    throttle_set: float = -1.0  # 0..1 absolute lever position; < 0 means "no lever"
    fire: bool = False
    missile: bool = False
    target_cycle: bool = False
    select_target: int = 0      # ask for this ship id as target (bots; 0 = none)

    def clamped(self) -> "ControlState":
        return ControlState(_clamp(self.pitch), _clamp(self.yaw), _clamp(self.roll),
                            _clamp(self.throttle), min(self.throttle_set, 1.0),
                            self.fire, self.missile, self.target_cycle, self.select_target)

    @staticmethod
    def merge(*states: "ControlState") -> "ControlState":
        """Combine several devices: strongest axis wins, buttons are OR-ed.

        An absolute throttle lever (throttle_set) is kept, but the ship only
        follows it while no device is pushing the throttle rate.
        """
        out = ControlState()
        for s in states:
            for axis in ("pitch", "yaw", "roll", "throttle"):
                v = getattr(s, axis)
                if abs(v) > abs(getattr(out, axis)):
                    setattr(out, axis, v)
            if s.throttle_set >= 0.0 and out.throttle_set < 0.0:
                out.throttle_set = s.throttle_set
            out.fire |= s.fire
            out.missile |= s.missile
            out.target_cycle |= s.target_cycle
            out.select_target = out.select_target or s.select_target
        return out.clamped()
