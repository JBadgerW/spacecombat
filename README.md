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
| Fire lasers | Space | left button | right trigger, A | button 0 |
| Fire missile (phase 5) | F | right button | left trigger, B | button 1 |
| Next target | Tab | middle button | right bumper, Y | button 2 |
| Pause menu | Esc | | Start | |

Also: P pauses, F3 shows the debug overlay, F11 toggles fullscreen.

The mouse moves a virtual stick (the faint ring on the HUD) that eases back
to center; set Recenter to OFF to make it stay where you leave it. A flight
stick's throttle lever is ignored until you first move it.

## Combat

- Lasers: two cannons that take turns firing, 12 damage per hit. Shields: 100,
  and they recharge after 3 seconds without being hit. Ramming does 45 damage
  to both ships.
- When you're destroyed you respawn after 3 seconds, as far from enemies as
  possible, with 2 seconds of spawn shield (your ship blinks).
- HUD: brackets on enemies in view; the current target gets full brackets, a
  diamond **lead pip** (aim there to hit a moving ship), an edge arrow when
  off screen, and an info box. Next target picks the enemies nearest your
  crosshair in turn.
- Radar: the **FWD** disc shows everything in front of you and the **AFT**
  disc everything behind. A blip's position is the way to turn; dim blips
  are beyond visual range. It sees the whole arena.

## Status

Phases 1-3 of 8 done (engine core, input devices + Controls menu, combat).
Next: real bots, FFA/team matches with a score limit, title and setup menus.
