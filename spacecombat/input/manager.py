"""Owns every input device and merges them into one ControlState.

Also turns joystick / gamepad input into menu navigation, so menus can be
driven without a keyboard.
"""
from __future__ import annotations

import pygame

from .controls import ControlState
from .joystick import JoystickDevice
from .keyboard import KeyboardInput
from .mouse import MouseInput

NAV_REPEAT_DELAY = 0.40
NAV_REPEAT_RATE = 0.12


class InputManager:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.keyboard = KeyboardInput(cfg["keyboard"], cfg["invert_pitch"])
        self.mouse = MouseInput(cfg["mouse"])
        self.devices: dict[int, JoystickDevice] = {}
        self._nav_prev: set[str] = set()
        self._nav_timer = 0.0

    def reconfigure(self, cfg: dict) -> None:
        """Call after settings change (e.g. from the Controls menu)."""
        self.cfg = cfg
        self.keyboard = KeyboardInput(cfg["keyboard"], cfg["invert_pitch"])
        self.mouse.configure(cfg["mouse"])
        for d in self.devices.values():
            d.lever_rest, d.lever_awake = None, False

    # ---- events ---------------------------------------------------------
    def handle_event(self, e) -> str | None:
        """Process hot-plug and mouse events. Returns a message worth showing, if any."""
        if e.type == pygame.JOYDEVICEADDED:
            try:
                dev = JoystickDevice.open(e.device_index)
            except Exception as err:        # a device we can't open must never stop the game
                return f"JOYSTICK ERROR: {err}"
            if dev.instance_id in self.devices:
                return None
            self.devices[dev.instance_id] = dev
            return f"{dev.kind.upper()} CONNECTED: {dev.name}"
        if e.type == pygame.JOYDEVICEREMOVED:
            dev = self.devices.pop(e.instance_id, None)
            if dev:
                dev.close()
                return f"{dev.kind.upper()} DISCONNECTED: {dev.name}"
            return None
        self.mouse.handle_event(e)
        return None

    # ---- flight ---------------------------------------------------------
    def read(self, dt: float) -> ControlState:
        states = [self.keyboard.read(), self.mouse.read(dt)]
        if self.cfg["joystick"]["enabled"]:
            for d in self.devices.values():
                states.append(d.read(self.cfg["joystick"], self.cfg["gamepad"]))
        return ControlState.merge(*states)

    # ---- menus ----------------------------------------------------------
    def nav_events(self, dt: float) -> list[str]:
        """Edge-triggered menu actions from joysticks, with auto-repeat for directions."""
        held: set[str] = set()
        for d in self.devices.values():
            held |= d.nav_held()
        new = held - self._nav_prev
        out = list(new)
        dirs = held & {"up", "down", "left", "right"}
        if new & dirs:
            self._nav_timer = NAV_REPEAT_DELAY
        elif dirs:
            self._nav_timer -= dt
            if self._nav_timer <= 0:
                self._nav_timer = NAV_REPEAT_RATE
                out.extend(dirs)
        self._nav_prev = held
        return out

    def device_names(self) -> list[str]:
        return [f"{d.kind}: {d.name}" for d in self.devices.values()]
