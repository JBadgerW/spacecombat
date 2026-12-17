# Space Combat

Arcade 3D wireframe space dogfight in a wrap-around arena: fly out one face
of the cube and you come back in through the opposite face.

## Run

    python3 -m venv --system-site-packages .venv
    .venv/bin/pip install -e .[dev]
    .venv/bin/python -m spacecombat          # --drones N, --seed N, --fullscreen
    .venv/bin/python -m pytest

## Keys (phase 1, rebindable in ~/.config/spacecombat/settings.json)

| Action | Keys |
|---|---|
| Pitch (stick style: W = nose down) | W / S, Up / Down |
| Yaw | A / D, Left / Right |
| Roll | Q / E |
| Throttle | Shift / Ctrl (or = / -) |
| Pause / debug overlay / fullscreen / quit | P / F3 / F11 / Esc |

Set `"invert_pitch": true` in settings.json if you want W = nose up.

## Status

Phase 1 of 8 (engine core) done. See the plan for the roadmap: input devices,
combat, bots, missiles, LAN, polish, optional arena features.
