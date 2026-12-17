# Space Combat

Arcade 3D wireframe space dogfight in a wrap-around arena: fly out one face
of the cube and you come back in through the opposite face.

## Run

    python3 -m venv --system-site-packages .venv
    .venv/bin/pip install -e .[dev]
    .venv/bin/python -m spacecombat          # --drones N, --seed N, --fullscreen
    .venv/bin/python -m pytest

## Controls

Every device works at once: the strongest stick input wins and buttons
combine. Change anything in the game (Esc -> Controls); changes are saved to
`~/.config/spacecombat/settings.json` (only the settings you changed).

| Action | Keyboard | Mouse | Gamepad | Flight stick |
|---|---|---|---|---|
| Pitch (W / stick forward = nose down) | W / S, Up / Down | move forward/back | left stick Y | Y axis |
| Yaw | A / D, Left / Right | move left/right | left stick X | twist (axis 3) |
| Roll | Q / E | (or set left/right to roll) | right stick X | X axis |
| Throttle | Shift / Ctrl, = / - | wheel | right stick Y | throttle lever (axis 2) |
| Fire lasers (phase 3) | Space | left button | right trigger, A | button 0 |
| Fire missile (phase 5) | F | right button | left trigger, B | button 1 |
| Next target (phase 3) | Tab | middle button | right bumper, Y | button 2 |
| Pause menu | Esc | | Start | |

Also: P pauses, F3 shows the debug overlay, F11 toggles fullscreen.

The mouse moves a virtual stick (the faint ring on the HUD) that eases back
to center; set Recenter to OFF to make it stay where you leave it. A flight
stick's throttle lever is ignored until you first move it.

## Status

Phases 1-2 of 8 done (engine core, input devices + Controls menu). Next:
combat (lasers, shields, explosions, HUD radar).
