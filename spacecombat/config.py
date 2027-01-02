"""Settings, loaded from ~/.config/spacecombat/settings.json over built-in defaults.

Only the keys you want to change need to be in the file; everything else falls
back to DEFAULTS.
"""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path

DEFAULTS: dict = {
    "video": {"width": 1280, "height": 720, "fullscreen": False, "fov": 75, "max_fps": 144,
              "glow": "off",          # phosphor glow: "off", "low" or "high"
              "text": "vector",       # "vector" (stroke lettering) or "classic"
              "hud": "visor"},        # "visor", "eagle", "halo", "deck" or "classic"
    # Overrides for the game's pace (arena size, speeds, weapons): see sim/tuning.py.
    "tuning": {},
    "aim_assist": "high",           # "off", "low" or "high": your preference
    # "port" is the one you host on, "join_port" the one you last joined on.
    # "station" (dart, gnat, anvil, maul or gun) and "turret" (1-3) are what you man in games you join.
    "net": {"port": 47800, "last_address": "", "join_port": 47800,
            "station": "dart", "turret": 1},
    "audio": {"volume": 0.7},
    "player_name": "PLAYER",
    "scenario": "dogfight",         # the last one played, and each one's options:
    "scenarios": {},                # {scenario id: {option: value}} (see scenarios.py)
    "keyboard": {
        # Flight-stick convention: "pitch_down" (W) pushes the nose down.
        "pitch_down": ["w", "up"],
        "pitch_up": ["s", "down"],
        "yaw_left": ["a", "left"],
        "yaw_right": ["d", "right"],
        "roll_left": ["q"],
        "roll_right": ["e"],
        "throttle_up": ["left shift", "right shift", "="],
        "throttle_down": ["left ctrl", "right ctrl", "-"],
        "fire": ["space"],
        "missile": ["f"],
        "target_cycle": ["tab"],
    },
    "invert_pitch": False,
    "mouse": {
        "enabled": True,
        # The mouse moves a virtual stick; it eases back to center unless recenter = 0.
        "sensitivity": 1.0,
        "recenter": 1.5,
        "deadzone": 0.06,
        "invert_y": False,          # False: mouse forward = nose up
        "x_axis": "yaw",            # "yaw" or "roll"
        "wheel_throttle": True,
        "buttons": {"fire": [1], "missile": [3], "target_cycle": [2]},
    },
    "joystick": {
        "enabled": True,
        "deadzone": 0.12,
        # Raw joysticks / flight sticks (devices SDL doesn't know as gamepads).
        # Axis numbers; -1 = unused.  "throttle" is an absolute lever.
        "axes": {"roll": 0, "pitch": 1, "yaw": 3, "throttle": 2},
        "invert": {"roll": False, "pitch": False, "yaw": False, "throttle": False},
        "buttons": {"fire": [0], "missile": [1], "target_cycle": [2],
                    "throttle_up": [], "throttle_down": []},
    },
    "gamepad": {
        # Standard-layout gamepads (Xbox / PlayStation style). Names are SDL's.
        "axes": {"pitch": "lefty", "yaw": "leftx", "roll": "rightx", "throttle": "righty"},
        "invert": {"pitch": False, "yaw": False, "roll": False, "throttle": False},
        "buttons": {"fire": ["triggerright", "a"], "missile": ["triggerleft", "b"],
                    "target_cycle": ["rightshoulder", "y"]},
    },
}


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(Path.home(), ".config")
    return Path(base) / "spacecombat" / "settings.json"


def _merge(base: dict, over: dict) -> dict:
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def _migrate(cfg: dict) -> None:
    """Settings from before there were scenarios kept one "match" section."""
    old = cfg.pop("match", None)
    if not isinstance(old, dict) or cfg["scenarios"]:
        return
    teams = old.pop("mode", "ffa") == "team"
    carriers = old.pop("capitals", False)
    cfg["scenario"] = "dogfight" if not teams else "carriers" if carriers else "team"
    # These were left out of the file when they had the old default values.
    cfg["scenarios"][cfg["scenario"]] = {"bots": 3, "score_limit": 10, **old}


def load() -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    path = config_path()
    if path.exists():
        try:
            _merge(cfg, json.loads(path.read_text()))
        except (OSError, json.JSONDecodeError) as e:
            print(f"warning: ignoring bad settings file {path}: {e}")
    _migrate(cfg)
    return cfg


def diff(cfg: dict, base: dict) -> dict:
    """Only the settings that differ from `base` (so new defaults still apply later)."""
    out = {}
    for k, v in cfg.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            sub = diff(v, base[k])
            if sub:
                out[k] = sub
        elif base.get(k, object()) != v:
            out[k] = v
    return out


def save(cfg: dict) -> Path:
    """Write the settings that differ from DEFAULTS. Returns the file path."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(diff(cfg, DEFAULTS), indent=2) + "\n")
    return path


def reset_section(cfg: dict, key: str) -> None:
    cfg[key] = copy.deepcopy(DEFAULTS[key])
