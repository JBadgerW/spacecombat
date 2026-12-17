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
    fire: bool = False
    missile: bool = False
    target_cycle: bool = False

    def clamped(self) -> "ControlState":
        return ControlState(_clamp(self.pitch), _clamp(self.yaw), _clamp(self.roll),
                            _clamp(self.throttle), self.fire, self.missile, self.target_cycle)

    @staticmethod
    def merge(*states: "ControlState") -> "ControlState":
        """Combine several devices: strongest axis wins, buttons are OR-ed."""
        out = ControlState()
        for s in states:
            for axis in ("pitch", "yaw", "roll", "throttle"):
                v = getattr(s, axis)
                if abs(v) > abs(getattr(out, axis)):
                    setattr(out, axis, v)
            out.fire |= s.fire
            out.missile |= s.missile
            out.target_cycle |= s.target_cycle
        return out.clamped()
