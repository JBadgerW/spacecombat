"""Mouse -> ControlState.

The mouse moves a "virtual stick": mouse motion pushes the stick, and the
stick slowly eases back to center (unless recenter is 0, in which case it
stays where you leave it, like a real stick without a spring). The HUD shows
where the virtual stick is. The wheel nudges the throttle.
"""
from __future__ import annotations

import math

import pygame

from .controls import ControlState

PIXELS_FOR_FULL_DEFLECTION = 250.0   # at sensitivity 1.0
WHEEL_PULSE = 0.12                   # seconds of full throttle rate per wheel notch


def apply_deadzone(v: float, dz: float) -> float:
    if abs(v) <= dz:
        return 0.0
    return math.copysign((abs(v) - dz) / (1.0 - dz), v)


class MouseInput:
    def __init__(self, cfg: dict):
        self.configure(cfg)
        self.stick_x = 0.0
        self.stick_y = 0.0       # +1 = mouse pushed forward (away from you)
        self.wheel_time = 0.0    # signed seconds of throttle pulse remaining
        self.active = False      # True while the pointer is captured for flying

    def configure(self, cfg: dict) -> None:
        self.cfg = cfg

    @property
    def enabled(self) -> bool:
        return bool(self.cfg["enabled"])

    def capture(self, on: bool) -> None:
        """Grab and hide the pointer while flying; release it for menus."""
        on = on and self.enabled
        self.active = on
        pygame.event.set_grab(on)
        pygame.mouse.set_visible(not on)
        pygame.mouse.get_rel()          # discard motion accumulated meanwhile
        if not on:
            self.center()

    def center(self) -> None:
        self.stick_x = self.stick_y = 0.0
        self.wheel_time = 0.0

    def handle_event(self, e) -> None:
        if not self.active:
            return
        if e.type == pygame.MOUSEWHEEL and self.cfg["wheel_throttle"]:
            self.wheel_time += WHEEL_PULSE * e.y

    def read(self, dt: float) -> ControlState:
        if not self.active:
            return ControlState()
        cfg = self.cfg
        dx, dy = pygame.mouse.get_rel()
        scale = cfg["sensitivity"] / PIXELS_FOR_FULL_DEFLECTION
        self.stick_x += dx * scale
        self.stick_y -= dy * scale
        if cfg["recenter"] > 0:
            k = math.exp(-cfg["recenter"] * dt)
            self.stick_x *= k
            self.stick_y *= k
        mag = math.hypot(self.stick_x, self.stick_y)
        if mag > 1.0:
            self.stick_x /= mag
            self.stick_y /= mag

        x = apply_deadzone(self.stick_x, cfg["deadzone"])
        y = apply_deadzone(self.stick_y, cfg["deadzone"])
        pitch = -y if cfg["invert_y"] else y

        throttle = 0.0
        if self.wheel_time:
            throttle = math.copysign(1.0, self.wheel_time)
            remaining = abs(self.wheel_time) - dt
            self.wheel_time = 0.0 if remaining <= 0 else math.copysign(remaining, self.wheel_time)

        b = pygame.mouse.get_pressed(5)
        pressed = lambda a: any(0 < n <= 5 and b[n - 1] for n in cfg["buttons"].get(a, ()))  # noqa: E731
        return ControlState(
            pitch=pitch,
            yaw=x if cfg["x_axis"] == "yaw" else 0.0,
            roll=x if cfg["x_axis"] == "roll" else 0.0,
            throttle=throttle,
            fire=pressed("fire"),
            missile=pressed("missile"),
            target_cycle=pressed("target_cycle"),
        )
