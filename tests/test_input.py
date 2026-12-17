import copy

import pygame
import pytest

from spacecombat import config
from spacecombat.input.controls import ControlState
from spacecombat.input.joystick import JoystickDevice
from spacecombat.input.manager import InputManager
from spacecombat.input.mouse import MouseInput, apply_deadzone
from spacecombat.sim.arena import Arena
from spacecombat.sim.world import World


class FakeJoystick:
    def __init__(self, axes, buttons=0, hats=0):
        self.axes = list(axes)
        self.buttons = [0] * buttons
        self.hats = [(0, 0)] * hats

    def get_numaxes(self): return len(self.axes)
    def get_axis(self, i): return self.axes[i]
    def get_numbuttons(self): return len(self.buttons)
    def get_button(self, i): return self.buttons[i]
    def get_numhats(self): return len(self.hats)
    def get_hat(self, i): return self.hats[i]
    def quit(self): pass


class FakeController:
    def __init__(self):
        self.axes = {}
        self.buttons = set()

    def get_axis(self, c): return self.axes.get(c, 0)
    def get_button(self, c): return int(c in self.buttons)
    def quit(self): pass


@pytest.fixture
def cfg():
    return copy.deepcopy(config.DEFAULTS)


def test_flight_stick_axes_deadzone_and_buttons(cfg):
    raw = FakeJoystick([0.0, 0.0, 0.0, 0.0], buttons=4)
    d = JoystickDevice(raw, "joystick", "stick", 1)
    d.read(cfg["joystick"], cfg["gamepad"])          # first reading, at rest
    raw.axes[:] = [0.04, -1.0, 0.0, 0.5]
    raw.buttons[0] = 1
    c = d.read(cfg["joystick"], cfg["gamepad"])
    assert c.roll == 0.0                   # inside the dead zone
    assert c.pitch == pytest.approx(-1.0)  # stick pushed forward = nose down
    assert c.yaw > 0.4                     # twist (axis 3)
    assert c.fire and not c.missile


def test_throttle_lever_wakes_only_after_moving(cfg):
    raw = FakeJoystick([0, 0, 0.0, 0], buttons=2)
    d = JoystickDevice(raw, "joystick", "stick", 1)
    assert d.read(cfg["joystick"], cfg["gamepad"]).throttle_set < 0
    raw.axes[2] = -1.0                      # lever all the way forward
    assert d.read(cfg["joystick"], cfg["gamepad"]).throttle_set == pytest.approx(1.0)
    raw.axes[2] = 0.0                       # back to the middle: stays awake
    assert d.read(cfg["joystick"], cfg["gamepad"]).throttle_set == pytest.approx(0.5)


def test_gamepad_mapping(cfg):
    pygame.init()
    c = FakeController()
    d = JoystickDevice(c, "gamepad", "pad", 2)
    d.read(cfg["joystick"], cfg["gamepad"])          # first reading, at rest
    d.nav_held()
    c.axes[pygame.CONTROLLER_AXIS_LEFTX] = 32767
    c.axes[pygame.CONTROLLER_AXIS_RIGHTY] = -32768      # right stick forward
    c.axes[pygame.CONTROLLER_AXIS_TRIGGERRIGHT] = 30000
    c.buttons.add(pygame.CONTROLLER_BUTTON_B)
    s = d.read(cfg["joystick"], cfg["gamepad"])
    assert s.yaw == pytest.approx(1.0)
    assert s.throttle == pytest.approx(1.0)
    assert s.fire and s.missile and not s.target_cycle
    assert "right" in d.nav_held() and "back" in d.nav_held()


def test_merge_keeps_lever_and_ship_follows_it():
    m = ControlState.merge(ControlState(), ControlState(throttle_set=1.0))
    assert m.throttle_set == 1.0
    w = World(Arena(1000), seed=0)
    s = w.add_ship("t")
    s.throttle = 0.0
    for _ in range(120):
        w.step({s.id: m})
    assert s.throttle == pytest.approx(1.0)
    # Pushing the throttle rate overrides the lever while it is held.
    for _ in range(30):
        w.step({s.id: ControlState(throttle=-1, throttle_set=1.0)})
    assert s.throttle < 1.0


def test_mouse_virtual_stick(cfg, monkeypatch):
    pygame.init()
    rel = [(0, 0)]
    monkeypatch.setattr(pygame.mouse, "get_rel", lambda: rel[0])
    monkeypatch.setattr(pygame.mouse, "get_pressed", lambda n=3: (True, False, False, False, False))
    m = MouseInput(cfg["mouse"])
    m.active = True
    rel[0] = (125, -125)                     # right and forward, half deflection
    s = m.read(1 / 60)
    assert s.yaw > 0.3 and s.pitch > 0.3 and s.fire
    rel[0] = (0, 0)
    for _ in range(600):                     # 10 s: recenters
        s = m.read(1 / 60)
    assert s.yaw == 0.0 and s.pitch == 0.0
    cfg["mouse"]["invert_y"] = True
    rel[0] = (0, -200)
    assert m.read(1 / 60).pitch < 0
    rel[0] = (0, 0)
    m.handle_event(pygame.event.Event(pygame.MOUSEWHEEL, x=0, y=1))
    assert m.read(1 / 60).throttle == 1.0


def test_nav_events_edge_and_repeat(cfg):
    mgr = InputManager(cfg)
    raw = FakeJoystick([0, 0], buttons=2, hats=1)
    mgr.devices[1] = JoystickDevice(raw, "joystick", "stick", 1)
    raw.hats[0] = (0, -1)
    assert mgr.nav_events(0.01) == ["down"]
    assert mgr.nav_events(0.1) == []         # held, before repeat delay
    assert mgr.nav_events(0.5) == ["down"]   # auto-repeat
    raw.hats[0] = (0, 0)
    raw.buttons[0] = 1
    assert mgr.nav_events(0.01) == ["select"]
    assert mgr.nav_events(0.01) == []


def test_config_diff_and_save_roundtrip(isolated_config):
    cfg = config.load()
    cfg["mouse"]["sensitivity"] = 2.5
    cfg["keyboard"]["fire"] = ["return"]
    path = config.save(cfg)
    assert str(path).startswith(str(isolated_config))
    import json
    saved = json.loads(path.read_text())
    assert saved == {"mouse": {"sensitivity": 2.5}, "keyboard": {"fire": ["return"]}}
    again = config.load()
    assert again["mouse"]["sensitivity"] == 2.5 and again["mouse"]["recenter"] == 1.5


def test_stick_that_reports_full_deflection_until_touched(cfg):
    """Some sticks (e.g. a USB SideWinder) send nothing until moved, so SDL
    reads every axis at -1.0. That must not fly the ship or scroll the menus."""
    raw = FakeJoystick([-1.0, -1.0, -1.0], buttons=8)
    d = JoystickDevice(raw, "joystick", "SideWinder", 1)
    for _ in range(3):
        c = d.read(cfg["joystick"], cfg["gamepad"])
        assert c.pitch == 0 and c.yaw == 0 and c.roll == 0 and c.throttle_set < 0
        assert not d.nav_held() & {"up", "down", "left", "right"}
    raw.axes[:] = [0.0, 0.3, -1.0]                    # first real report: centred, nudged
    c = d.read(cfg["joystick"], cfg["gamepad"])
    assert c.pitch == pytest.approx(apply_deadzone(0.3, cfg["joystick"]["deadzone"]))


def test_open_falls_back_to_joystick_when_gamepad_check_fails(monkeypatch):
    import spacecombat.input.joystick as J
    pygame.init()

    class Broken:
        @staticmethod
        def get_init(): return True
        @staticmethod
        def init(): pass
        @staticmethod
        def is_controller(i): raise RuntimeError("gamecontroller system not initialized")

    opened = []

    class FakeJS(FakeJoystick):
        def __init__(self, i):
            super().__init__([0, 0, 0], buttons=8)
            opened.append(i)
        def init(self): pass
        def get_name(self): return "Microsoft SideWinder Joystick"
        def get_instance_id(self): return 5

    monkeypatch.setattr(J, "sdl_controller", Broken)
    monkeypatch.setattr(J.pygame.joystick, "Joystick", FakeJS)
    d = J.JoystickDevice.open(0)
    assert d.kind == "joystick" and opened == [0] and "SideWinder" in d.name


def test_plugging_in_a_broken_device_never_crashes(monkeypatch, cfg):
    import spacecombat.input.joystick as J
    pygame.init()

    def boom(i):
        raise RuntimeError("weird SDL error")
    monkeypatch.setattr(J.JoystickDevice, "open", staticmethod(boom))
    mgr = InputManager(cfg)
    msg = mgr.handle_event(pygame.event.Event(pygame.JOYDEVICEADDED, device_index=0))
    assert "JOYSTICK ERROR" in msg and not mgr.devices
