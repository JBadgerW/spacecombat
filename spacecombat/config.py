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
    "video": {"width": 1280, "height": 720, "fullscreen": False, "fov": 75, "max_fps": 144},
    "game": {"arena_size": 6000, "view_range_fraction": 0.45},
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


def load() -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    path = config_path()
    if path.exists():
        try:
            _merge(cfg, json.loads(path.read_text()))
        except (OSError, json.JSONDecodeError) as e:
            print(f"warning: ignoring bad settings file {path}: {e}")
    return cfg


def save(cfg: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2))
