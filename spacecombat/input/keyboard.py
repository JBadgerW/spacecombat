"""Keyboard -> ControlState, using the bindings from settings."""
from __future__ import annotations

import pygame

from .controls import ControlState


class KeyboardInput:
    def __init__(self, bindings: dict[str, list[str]], invert_pitch: bool = False):
        self.invert_pitch = invert_pitch
        self.codes: dict[str, list[int]] = {}
        for action, names in bindings.items():
            codes = []
            for n in names:
                try:
                    codes.append(pygame.key.key_code(n))
                except ValueError:
                    print(f"warning: unknown key name {n!r} for {action}")
            self.codes[action] = codes

    def _down(self, keys, action: str) -> bool:
        return any(keys[c] for c in self.codes.get(action, ()))

    def read(self) -> ControlState:
        k = pygame.key.get_pressed()
        d = lambda a: self._down(k, a)  # noqa: E731
        pitch = float(d("pitch_up")) - float(d("pitch_down"))
        if self.invert_pitch:
            pitch = -pitch
        return ControlState(
            pitch=pitch,
            yaw=float(d("yaw_right")) - float(d("yaw_left")),
            roll=float(d("roll_right")) - float(d("roll_left")),
            throttle=float(d("throttle_up")) - float(d("throttle_down")),
            fire=d("fire"),
            missile=d("missile"),
            target_cycle=d("target_cycle"),
        )
