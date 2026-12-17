# Space Combat

Arcade 3D wireframe space dogfight in a wrap-around arena: fly out one face
of the cube and you come back in through the opposite face.

## Run

    python3 -m venv --system-site-packages .venv
    .venv/bin/pip install -e .[dev]
    .venv/bin/python -m spacecombat          # title screen
    .venv/bin/python -m spacecombat --quick  # straight into a match with your last settings
                                             # (also --bots N, --difficulty ace, --teams)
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
| Fire missile | F | right button | left trigger, B | button 1 |
| Next target | Tab | middle button | right bumper, Y | button 2 |
| Pause menu | Esc | | Start | |

Also: F1 (hold) scoreboard, V cockpit / chase view, P pauses without a menu,
F3 debug overlay, F11 fullscreen.

The mouse moves a virtual stick (the faint ring on the HUD) that eases back
to center; set Recenter to OFF to make it stay where you leave it. A flight
stick's throttle lever is ignored until you first move it.

## Combat

- Lasers: two cannons that take turns firing, 12 damage per hit, range about
  1,700. A bolt counts as a hit within 30 units of a ship (a little more
  generous than the wireframe). Shields: 100; they recharge at 6/second once
  you've gone 5 seconds without a hit. Ramming does 45 damage to both ships.
- **Aim assist** (title screen: Off / Low / High, default High): a bolt
  fired within 2.6 deg (Low) or 5 deg (High) of an enemy's lead point is
  steered onto it. It's your preference only; bots never get it.
- When you're destroyed you respawn after 3 seconds, as far from enemies as
  possible, with 2 seconds of spawn shield (your ship blinks).
- HUD: brackets on enemies in view; the current target gets full brackets, a
  diamond **lead pip** (aim there to hit a moving ship), an edge arrow when
  off screen, and an info box. Next target picks the enemies nearest your
  crosshair in turn.
- Radar: the **FWD** disc shows everything in front of you and the **AFT**
  disc everything behind. A blip's position is the way to turn; dim blips
  are beyond visual range. It sees the whole arena.
- Cockpit view has an instrument panel across the bottom quarter of the
  screen. The radar scopes are set into its centre hood, and warning lights
  on the left console show **LOCK** (missile lock), **MSL** (missile
  incoming, flashing), **SHLD** (shields under 25%) and **SPWN** (spawn
  shield). Chase view (V) has no panel; the radar floats at the bottom.

## Single player

Title screen -> Single Player: free-for-all or teams (red vs blue), 1-7 bots
(8 ships in all), a score limit and an optional time limit. Settings are
remembered. Difficulty:

| Level | Reaction | Aim error | Notes |
|---|---|---|---|
| Target drones | - | - | wander about and never shoot back: practice |
| Easy | 0.45 s | ~6 deg | fires in short bursts, never jinks, dodges missiles late |
| Normal | 0.25 s | ~3.5 deg | |
| Ace | 0.06 s | ~0.7 deg | never lets go of the trigger, jinks when hit |

Bots fly with the same controls and rules as you: they bank and pull onto
the lead point, slow down to turn tighter, avoid collisions, jink when shot
at from behind, and break off ("extend") from circling stalemates.

## Capital ships (team option)

Turn on **Capital Ships** in a team match (Single Player or Host LAN Game).
Each team gets a carrier: a 520-unit wireframe warship that cruises slowly
in a straight line, half an arena away from the other one.

- **Destroy the enemy carrier to win**, whatever the score. The score limit
  still applies too, so set it to NONE for a pure carrier battle.
- Its hull has 2,500 points and is armoured: a laser bolt does only 3 damage,
  a missile its full 45. Missiles are your anti-ship weapon.
- Four turrets (two above, two below) shoot at enemy fighters within about
  1,100 units. Turret kills don't count toward the score.
- You launch, and respawn, alongside your own carrier.
- Flying into a carrier's hull destroys your fighter.
- About a third of the bots are raiders that go after the enemy carrier; the
  rest mostly dogfight.
- Top left: both carriers' hull gauges. You're warned when yours is under
  attack. On the radar a carrier is a bar.

## Power-ups (match option)

Turn on **Power-ups** in match setup (any mode). Eight spinning wireframe
pickups float around the arena; fly through one to take it:

- **Cyan diamond, shields:** recharged to full at once.
- **Yellow cube, rapid fire:** twice the fire rate for 10 seconds (the
  countdown shows next to your missiles).
- **Orange pyramid, missiles:** rack refilled.

A taken power-up reappears somewhere else 12 seconds later, as a random kind.
They show on the radar as small crosses when within visual range. Bots grab
them when they need one, or when one is close and no fight is.

## Asteroids (match option)

Turn on **Asteroids** in match setup (any mode) for a field of about 30
tumbling, slowly drifting rocks.

- They're indestructible cover: lasers and missiles stop on them, they break
  missile locks, and bots (and carrier turrets) can't see or shoot through
  them. Duck behind one to shake a missile.
- Flying into one bounces you off it and costs 35 shields.
- In a Capital Ships match the rocks keep clear of the carriers' lanes.

## Reference grid (match option)

Turn on **Reference Grid** in match setup for a faint blue 3D lattice of
lines through space, 500 units apart. It wraps seamlessly at the arena's
faces and fades out about 1,300 units away. It changes nothing in play; it
just shows your speed, heading and roll when there's nothing else nearby.

## Missiles

- You carry 4 (restocked when you respawn). Keep your target within about
  12 deg of the nose for 1 second to lock: a diamond closes in with rising
  beeps, then turns red with a steady tone. Press missile to launch.
- Missiles fly faster than any ship (550 vs 380) but turn slowly, run 5.8
  seconds and do 45 damage (two hits don't quite kill a fresh ship).
- **Dodging:** when you hear the alarm and see MISSILE, go to full throttle
  and break hard (pull up) while it is still far off. In testing, breaking
  at 700 units escapes about 80% of the time; at 150 units, about 40%;
  a slow ship that does nothing is always hit. Incoming missiles show red on
  the radar.
- Bots launch when they hold a lock, and dodge too: aces break early, easy
  bots late.

## The pace of the game

One set of rules for everyone (you, the bots, and every machine in a LAN
game: the host's rules are sent to everyone who joins). The arena is a 4,000-unit cube and you can see 1,800 units. Ships
fly at 85-380. Every number lives in `spacecombat/sim/tuning.py`, and you
can override any of them in `settings.json`:

    "tuning": {"arena_size": 5000, "ship": {"max_speed": 500}, "laser": {"hit_radius": 35}}

## LAN games

- **Host LAN Game** sets up a match like Single Player and starts it at once.
  Bots fill the empty seats; each player who joins takes a bot's place, and a
  player who leaves is replaced by a bot again. Anyone can join mid-match.
- **Join LAN Game** lists the games on your network as they answer. You can
  also type an address (`192.168.1.20`, or `192.168.1.20:47900` for another
  port).
- The game uses UDP port 47800 (change it under Host LAN Game). On the host's
  computer, the firewall must let that port in; LAN discovery also uses 47801.
- The host runs the real game. Your own ship responds instantly (it's
  predicted on your machine); everyone else is shown about 0.1 s behind,
  smoothed.
- In a LAN game the menu doesn't pause anything. When the host leaves, the
  game ends for everyone. At the end of a match the host chooses Play Again,
  and everyone still connected goes into the next match.
- From the command line: `python -m spacecombat --host` or
  `python -m spacecombat --join 192.168.1.20` (add `--name ACE` to set the
  pilot name, which is handy for two copies on one computer).

## Options

Options (title screen or the in-game menu) changes things right away:

- **Window size** and **Fullscreen** (fullscreen uses your screen's own
  resolution; F11 also switches). Resizing the window by dragging is
  remembered too.
- **Phosphor glow**: off (the default), low or high. A soft halo around every
  line, like a vector monitor. It costs about 6 ms a frame at 1280 x 720; turn
  it off if the game stutters.
- **Lettering**: vector (drawn with lines, like the old cabinets) or classic
  (an ordinary font).
- **Field of view**, **frame limit** and **volume**.

## Status

Phases 1-7 (engine, input + Controls menu, combat, single player,
missiles, LAN, polish) and Phase 8, optional match features: capital ships,
power-ups, asteroids and a reference grid. All eight phases are done.
