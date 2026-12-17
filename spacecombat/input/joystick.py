"""Joysticks and gamepads -> ControlState.

Two kinds of device:
  * "gamepad": anything SDL recognises as a standard controller (Xbox,
    PlayStation, Switch Pro, most USB pads). Mapped by name: "leftx", "a", ...
  * "joystick": everything else, e.g. flight sticks with a twist axis and a
    throttle lever. Mapped by axis and button number.

Both are wrapped by JoystickDevice so the rest of the game treats them alike.
"""
from __future__ import annotations

import pygame

from .controls import ControlState
from .mouse import apply_deadzone

try:
    from pygame._sdl2 import controller as sdl_controller
except ImportError:  # very old pygame / pygame builds without SDL2 controller support
    sdl_controller = None

GAMEPAD_AXES = {
    "leftx": "CONTROLLER_AXIS_LEFTX", "lefty": "CONTROLLER_AXIS_LEFTY",
    "rightx": "CONTROLLER_AXIS_RIGHTX", "righty": "CONTROLLER_AXIS_RIGHTY",
    "triggerleft": "CONTROLLER_AXIS_TRIGGERLEFT", "triggerright": "CONTROLLER_AXIS_TRIGGERRIGHT",
}
GAMEPAD_BUTTONS = {
    "a": "CONTROLLER_BUTTON_A", "b": "CONTROLLER_BUTTON_B",
    "x": "CONTROLLER_BUTTON_X", "y": "CONTROLLER_BUTTON_Y",
    "back": "CONTROLLER_BUTTON_BACK", "start": "CONTROLLER_BUTTON_START",
    "leftstick": "CONTROLLER_BUTTON_LEFTSTICK", "rightstick": "CONTROLLER_BUTTON_RIGHTSTICK",
    "leftshoulder": "CONTROLLER_BUTTON_LEFTSHOULDER", "rightshoulder": "CONTROLLER_BUTTON_RIGHTSHOULDER",
    "dpad_up": "CONTROLLER_BUTTON_DPAD_UP", "dpad_down": "CONTROLLER_BUTTON_DPAD_DOWN",
    "dpad_left": "CONTROLLER_BUTTON_DPAD_LEFT", "dpad_right": "CONTROLLER_BUTTON_DPAD_RIGHT",
}
TRIGGER_PRESSED = 0.5
LEVER_WAKE = 0.05      # a throttle lever is ignored until it moves this much
AXIS_WAKE = 0.05       # every axis reads as centred until it first moves this much


def _const(name: str) -> int:
    return getattr(pygame, name)


def _controller_ready() -> bool:
    """Start SDL's game-controller system if needed (pygame.init() doesn't).
    False if this pygame can't do gamepads, so devices open as plain joysticks."""
    if sdl_controller is None:
        return False
    try:
        if not sdl_controller.get_init():
            sdl_controller.init()
        return bool(sdl_controller.get_init())
    except Exception:
        return False


class JoystickDevice:
    """One connected joystick or gamepad."""

    def __init__(self, raw, kind: str, name: str, instance_id: int):
        self.raw = raw              # pygame Joystick or sdl2 Controller
        self.kind = kind            # "gamepad" or "joystick"
        self.name = name
        self.instance_id = instance_id
        self.lever_rest: float | None = None
        self.lever_awake = False
        # Some sticks send nothing until they're touched, and until then SDL
        # reports every axis at one end (-1.0): full deflection. So an axis
        # counts only once it has moved from its first reading.
        self._axis_first: dict = {}
        self._axis_awake: set = set()

    # ---- construction -------------------------------------------------
    @staticmethod
    def open(device_index: int) -> "JoystickDevice":
        """Open as a gamepad if SDL knows the device as one, else as a joystick."""
        if _controller_ready():
            try:
                if sdl_controller.is_controller(device_index):
                    c = sdl_controller.Controller(device_index)
                    js = c.as_joystick()
                    return JoystickDevice(c, "gamepad", c.name or js.get_name(), js.get_instance_id())
            except Exception:
                pass                        # fall back to the plain joystick interface
        j = pygame.joystick.Joystick(device_index)
        j.init()
        return JoystickDevice(j, "joystick", j.get_name(), j.get_instance_id())

    def close(self) -> None:
        try:
            self.raw.quit()
        except Exception:
            pass

    # ---- low-level access ---------------------------------------------
    def axis(self, key) -> float:
        """Axis value in -1..1 (triggers 0..1). key: number (joystick) or name (gamepad).
        Reads 0 until the axis has first moved (see __init__)."""
        v = self._raw_axis(key)
        if key in self._axis_awake:
            return v
        first = self._axis_first.setdefault(key, v)
        if abs(v - first) > AXIS_WAKE:
            self._axis_awake.add(key)
            return v
        return 0.0

    def _raw_axis(self, key) -> float:
        if self.kind == "gamepad":
            if key not in GAMEPAD_AXES:
                return 0.0
            return max(-1.0, self.raw.get_axis(_const(GAMEPAD_AXES[key])) / 32767.0)
        if not isinstance(key, int) or not (0 <= key < self.raw.get_numaxes()):
            return 0.0
        return self.raw.get_axis(key)

    def button(self, key) -> bool:
        if self.kind == "gamepad":
            if key in GAMEPAD_BUTTONS:
                return bool(self.raw.get_button(_const(GAMEPAD_BUTTONS[key])))
            if key in ("triggerleft", "triggerright"):
                return self.axis(key) > TRIGGER_PRESSED
            return False
        if not isinstance(key, int) or not (0 <= key < self.raw.get_numbuttons()):
            return False
        return bool(self.raw.get_button(key))

    def axis_keys(self) -> list:
        if self.kind == "gamepad":
            return list(GAMEPAD_AXES)
        return list(range(self.raw.get_numaxes()))

    def button_keys(self) -> list:
        if self.kind == "gamepad":
            return list(GAMEPAD_BUTTONS) + ["triggerleft", "triggerright"]
        return list(range(self.raw.get_numbuttons()))

    def hat(self) -> tuple[int, int]:
        if self.kind == "gamepad":
            return (self.button("dpad_right") - self.button("dpad_left"),
                    self.button("dpad_up") - self.button("dpad_down"))
        if self.raw.get_numhats() > 0:
            return self.raw.get_hat(0)
        return (0, 0)

    # ---- flight controls ----------------------------------------------
    def read(self, js_cfg: dict, gp_cfg: dict) -> ControlState:
        dz = js_cfg["deadzone"]
        cfg = gp_cfg if self.kind == "gamepad" else js_cfg
        axes, inv = cfg["axes"], cfg["invert"]

        def ax(action: str) -> float:
            key = axes.get(action, -1)
            if key in (-1, None, ""):
                return 0.0
            v = apply_deadzone(self.axis(key), dz)
            return -v if inv.get(action) else v

        def pressed(action: str) -> bool:
            return any(self.button(k) for k in cfg["buttons"].get(action, ()))

        # SDL reports stick-forward as negative Y. Stick forward = nose down,
        # which is pitch -1, so pitch is simply +Y.
        ctl = ControlState(pitch=ax("pitch"), yaw=ax("yaw"), roll=ax("roll"),
                           fire=pressed("fire"), missile=pressed("missile"),
                           target_cycle=pressed("target_cycle"))

        if self.kind == "gamepad":
            ctl.throttle = -ax("throttle")       # stick forward = speed up (a rate)
        else:
            ctl.throttle = float(pressed("throttle_up")) - float(pressed("throttle_down"))
            key = axes.get("throttle", -1)
            if key not in (-1, None, ""):
                raw = self.axis(key)
                if inv.get("throttle"):
                    raw = -raw
                if self.lever_rest is None:
                    self.lever_rest = raw
                if abs(raw - self.lever_rest) > LEVER_WAKE:
                    self.lever_awake = True
                if self.lever_awake:
                    ctl.throttle_set = (1.0 - raw) / 2.0   # lever forward (-1) = full
        return ctl

    # ---- menu navigation ----------------------------------------------
    def nav_held(self) -> set[str]:
        """Menu directions/buttons currently held on this device."""
        held: set[str] = set()
        hx, hy = self.hat()
        if self.kind == "gamepad":
            sx, sy = self.axis("leftx"), self.axis("lefty")
            if self.button("a"):
                held.add("select")
            if self.button("b") or self.button("back"):
                held.add("back")
            if self.button("start"):
                held.add("start")
        else:
            sx, sy = self.axis(0), self.axis(1)
            if self.button(0):
                held.add("select")
            if self.button(1):
                held.add("back")
        if hy > 0 or sy < -0.6:
            held.add("up")
        if hy < 0 or sy > 0.6:
            held.add("down")
        if hx < 0 or sx < -0.6:
            held.add("left")
        if hx > 0 or sx > 0.6:
            held.add("right")
        return held
