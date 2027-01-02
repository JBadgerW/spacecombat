# Space Combat

Arcade wireframe combat low over the surface of an enemy base. Fly between
its towers and bunkers, shoot down the other pilots (bots or LAN players) and
knock out the base's ground guns. You can't climb out of it: there's a
ceiling, and at the top your ship always noses over into level flight. Hit
the ground or a structure and it costs you shields; hit them often enough and
you're destroyed. The base wraps around at its edges: fly off one side and
you come back in over the opposite side (except in the caverns, which have walls).

![Closing on the Blue carrier](docs/images/carrier-attack.png)

| Dogfight | Cavern |
|---|---|
| ![An enemy Dart banking across the gunsight](docs/images/dogfight.png) | ![Missile lock on an enemy between the cavern's towers](docs/images/cavern-lock.png) |

## Download

No Python needed. Grab the file for your system, unpack it and run the game:

- **Windows:** [spacecombat-windows-x86_64.zip](https://github.com/JBadgerW/spacecombat/releases/latest/download/spacecombat-windows-x86_64.zip)
- **Linux:** [spacecombat-linux-x86_64.tar.gz](https://github.com/JBadgerW/spacecombat/releases/latest/download/spacecombat-linux-x86_64.tar.gz)

For other versions, see [all releases](https://github.com/JBadgerW/spacecombat/releases).
See [Standalone builds](#standalone-builds) for first-run tips.

## Run from source

    python3 -m venv .venv
    .venv/bin/pip install -e .[dev]
    .venv/bin/python -m spacecombat          # title screen
    .venv/bin/python -m spacecombat --quick  # straight into a match with your last settings
                                             # (also --scenario strike, --bots N, --difficulty ace,
                                             #  --gunner 2 to start in a turret)
    .venv/bin/python -m pytest

## Standalone builds

To play on a computer without Python, download the build for that system
from the GitHub release. It is one file you can copy (a USB stick works) and
run:

- **Windows:** unzip and run `spacecombat.exe`. The first time you host or join
  a LAN game, Windows asks whether to allow it through the firewall: allow it.
- **macOS (Apple Silicon):** unzip and open `SpaceCombat.app`. It isn't signed,
  so the first time, right-click it and choose Open (or run
  `xattr -cr SpaceCombat.app`).
- **Linux (x86_64):** extract and run `./spacecombat`. If you copied it off a
  FAT-formatted USB stick, run `chmod +x spacecombat` first.

Settings are kept in the same place as when you run from source.

To make a release, push a version tag: `git tag v0.1.0 && git push origin
v0.1.0`. The GitHub Actions workflow in `.github/workflows/build.yml` tests
and builds on all three systems and attaches the builds to the release. You
can also start it by hand from the Actions tab. To build only for the
computer you're on:

    .venv/bin/pip install pyinstaller
    .venv/bin/pyinstaller --noconfirm packaging/spacecombat.spec   # -> dist/

## Controls

Every device works at once: the strongest stick input wins and buttons
combine. Change anything in the game (Esc -> Controls); changes are saved to
`~/.config/spacecombat/settings.json` (only the settings you changed).

| Action | Keyboard | Mouse | Gamepad | Flight stick |
|---|---|---|---|---|
| Climb / dive (W / stick forward = dive) | W / S, Up / Down | move forward/back | left stick Y | Y axis |
| Turn | A / D, Left / Right, Q / E | move left/right | left stick X, right stick X | X axis, twist |
| Throttle | Shift / Ctrl, = / - | wheel | right stick Y | throttle lever (axis 2) |
| Fire lasers | Space | left button | right trigger, A | button 0 |
| Fire missile | F | right button | left trigger, B | button 1 |
| Next target | Tab | middle button | right bumper, Y | button 2 |
| Pause menu | Esc | | Start | |

Also: F1 (hold) scoreboard, V cockpit / chase view, P pauses without a menu,
F3 debug overlay, F11 fullscreen.

Flight is arcade-simple: left/right turns (the ship banks by itself; the
yaw and roll controls both turn), and forward/back sets how steeply you dive
or climb, up to about 34 degrees. Let go and the ship levels off. You can't
roll over or loop.

The mouse moves a virtual stick (the faint ring on the HUD) that eases back
to center; set Recenter to OFF to make it stay where you leave it. A flight
stick's throttle lever is ignored until you first move it.

## The base

- **Altitude:** from the ground up to a ceiling at 650. Over the top 220 you
  can climb less and less steeply, and at the ceiling you level off.
- **Structures:** about 50 indestructible towers (up to 330 tall) and low
  bunkers (more in the [carrier scenarios](#carriers) and the cavern). Lasers and missiles stop on them and on the ground, and they block
  missile locks and the guns' line of sight. Use them for cover.
- **Crashing:** touching the ground or a structure bounces you off it and
  costs 15 shields for a scrape, up to 60 head on. **PULL UP** (or **DIVE**, or **TURN**) flashes, with
  a warning beep, when you'll hit something within about 1.4 seconds.
- **Ground guns:** 10 orange turrets (more in the same scenarios), some on bunker roofs and some on the
  open ground. Each shoots at any pilot it can see within 1,100 (6 damage a
  hit, about one shot every 1.7 seconds, not very accurately). Four laser hits
  or one missile destroys a gun, and **it counts as a kill**. It's rebuilt 2
  minutes later. Guns shoot at every pilot, in team games too.
- **Radar:** top down, heading up: you're the triangle in the centre, flying
  up the scope. The rim is visual range (1,800); anything farther sits dim on
  the rim in its direction. Guns show as small orange squares when they're in
  range.

## Combat

- Lasers: two cannons that take turns firing, 12 damage per hit, range about
  1,700. A bolt counts as a hit within 30 units of a ship (a little more
  generous than the wireframe). Shields: 100; they recharge at 6/second once
  you've gone 5 seconds without a hit. Ramming does 45 damage to both ships.
- **Hull:** a Dart flown by a player also has 50 points of hull. Once the shields are
  down, damage comes off the hull, and you're destroyed when that's gone too. Shields
  recharge as usual, but nothing repairs the hull until you respawn. Bots and the
  other ships have none.
- **Gun heat:** 3 seconds of steady fire overheats the guns, whatever their
  fire rate (15 in a Gnat, 2.5 in an Anvil). They then lock until they're
  completely cool. Cooling from full takes 5 seconds, and each further overheat doubles that (10, 20, 40...)
  until you're destroyed. Let go before the HEAT bar fills and they never
  lock. Bots' guns heat up too, but they hold their fire in time.
- **Aim assist** (Off / Low / High, default High; set it before choosing a scenario): a bolt
  fired within 2.6 deg (Low) or 5 deg (High) of an enemy's lead point is
  steered onto it. Those angles are for your slowest speed; they shrink
  steadily to half at full throttle, so slow down for an easier shot. It's
  your preference only; bots never get it.
- When you're destroyed you respawn after 3 seconds, as far from enemies as
  possible, with 2 seconds of spawn shield (your ship blinks).
- HUD (classic style): brackets on enemies in view; the current target gets full brackets, a
  diamond **lead pip** (aim there to hit a moving ship), an edge arrow when
  off screen.
- **Next target** picks the enemy nearest the centre of the screen. Press it
  again to go through the others on screen, working outwards. Once you fire a
  gun or missile it starts over from the centre. With nobody on screen it
  goes through the enemies in visual range instead. You keep a target until
  it's destroyed; then the enemy nearest the centre takes its place.
- See-through bars flank the crosshair: throttle on the left (your speed is
  the number under it), and shields, hull (both yellow under 50%, red under 25%)
  and gun heat on the right. While the guns are locked, the number under the heat bar
  is the seconds until they fire again.
- Cockpit view has a small console at the bottom centre of the screen. It
  holds the radar and, beside it, your target's name, range and shields, and
  your missiles.
  Chase view (V) has no console; the radar and readouts float at the bottom.

## The HUD

The **visor** (the default) frames your gunsight and puts everything around it:

- **Left of the frame:** shields, with the seconds until they start recharging
  after a hit, and your speed with a throttle ladder. The frame itself turns
  red at 25% shields. A Dart's hull is the thin bar beside the shields, and the
  number under them.
- **Right of the frame:** gun heat, climbing the arc toward the red end, where
  the guns lock. While they're locked, the number is the seconds until they
  fire again.
- **On your target:** its name, range and shields, the lead pip, and the points
  of a diamond that close in as you lock (red = locked). When it's out of view,
  arrows beside the frame show which way to turn and how many degrees.
- **MISSILE:** a red wedge on the ring shows where it's coming from: up is
  ahead of you, down is behind.
- **Below the frame:** the state of your guns (ready, rapid fire or locked), the
  radar, and your missiles. Enemies are triangles on the radar,
  friends are dots, and your target is circled.
- **Top:** the score, the time left and the carriers' hulls.

There are four more styles. They all show the same information, so pick whichever
you like to look at:

- **Eagle:** the glass of a fighter jet. Speed and your target's range run on
  moving tapes at the sides (the thick part of the range tape is inside gun range), and your
  heading along the top, with your target and the carriers marked on it. A horizon
  shows which way is up. Shields, hull and gun heat wrap the ring, and the
  radar stands below on a pedestal.
- **Halo:** everything circles the crosshair: shields and hull on the left, gun heat on
  the right, speed above, missiles below. Arrowheads on the outer ring are enemies you
  can't see (up is ahead, down is behind), larger as they come closer. The radar and your
  target are in the bottom corners, and nothing else blocks the view.
- **Deck:** a full cockpit. A wide dashboard has your ship inside its shield ring (its
  color is the state of the hull), your target's wireframe as it's really
  pointing, the radar and the score. A row of caution lights stays dark until
  something needs you. It hides the most of the view.
- **Classic:** the original layout described under Combat: bars beside the
  crosshair and a console with the radar.

Switch in Options at any time, even in the middle of a match.

## Starting a game

The title screen has three tiles: **Single Player**, **Host LAN Game** and
**Join LAN Game** (Controls, Options and Quit are underneath). Pick one and:

1. **Get ready:** set your pilot name and aim assist. A host also sees this
   computer's address and can change the port. Someone joining picks a game
   from the list, or types the host's address and port.
2. **Choose a scenario** (single player, or the host). The empty frames are for
   scenarios still to come.
3. **Briefing:** the scenario's goal and its options: how many bots, how good
   they are, score and time limits, power-ups. **You Fly** picks one of the
   [ships](#the-ships) or a [gun turret](#playing-as-a-gunner). Then **Launch**. Options are
   remembered for each scenario separately.

After a match, or from the pause menu, **Change Scenario** goes back to step 2.

## Scenarios

| Scenario | | Goal |
|---|---|---|
| Dogfight | versus | everyone for themselves |
| Team Dogfight | versus | red against blue: the most kills wins |
| Carrier Battle | versus | red against blue: destroy the enemy carrier |
| Carrier Strike | co-op | all the players together: sink the enemy carrier before the bots sink yours |
| Cavern Dogfight | versus | everyone for themselves, in the cavern |
| Cavern Carriers | versus | Carrier Battle in the cavern: Red's carrier is on the floor, Blue's hangs from the roof |

**The cavern** is closed in by a solid roof (violet grid) at 700. Nothing slows
your climb toward it, and hitting it costs shields like hitting the ground.
About half of the towers, bunkers and guns hang from it, and hanging guns shoot
downward. The warning says **DIVE** instead of PULL UP when the way out is down.

The sides are solid too (blue grid), so you can't leave by one side and come back
in by the other. Walls stop lasers and missiles, and hitting one costs shields
like hitting the ground; the warning is **TURN**. They show on the radar as lines.

**Ports.** In Cavern Carriers each carrier has its own pair of openings, framed in
its team's colour, in the north and south walls at the ends of its lane. They're
just big enough for it (150 wide and 140 tall: Red's at the floor, Blue's at the
roof), and it cruises straight out through one and in through the one opposite. Anyone
can fly, shoot and see through them, if they're lined up, and there's room for a
fighter when the carrier isn't in the way. On the radar they're gaps in the walls.
Bots don't use them. While a carrier is halfway through, both ends can be shot, but
its range and target marker go by its middle, which may be at the far side.

In **co-op** all the players are red and blue is all bots, up to 8 pilots a
side. **Wingmen** are bots on your side (they fly at Normal); **Enemies** are the
ones against you, at the level you choose. Each friend who joins replaces a
wingman, never an enemy. You win or lose together; the scoreboard (F1) shows
each pilot's kills and the damage they did to the enemy carrier's hull. Teammates
can't shoot each other down, but ramming still hurts.

The versus scenarios hold up to 8 ships in all. The bots' levels:

| Level | Reaction | Aim error | Notes |
|---|---|---|---|
| Target drones | - | - | wander about and never shoot back: practice |
| Easy | 0.45 s | ~6 deg | fires in short bursts, never jinks, dodges missiles late |
| Normal | 0.25 s | ~3.5 deg | |
| Ace | 0.06 s | ~0.7 deg | never lets go of the trigger, jinks when hit |

Bots fly with the same controls and rules as you: they turn and climb onto
the lead point, slow down to turn tighter, avoid collisions, jink when shot
at from behind, and break off ("extend") from circling stalemates. They
won't dive lower than they can pull out of, and they climb over or turn away
from structures in their path. They go after ground guns too, but mostly
prefer pilots.

## Carriers

In Carrier Battle and Carrier Strike each team gets a carrier: a 520-unit wireframe warship skimming the surface,
starting half the base away from the other one.

In all three carrier scenarios the base is half as wide again: 6,000 units, so
the carriers start 3,000 apart. You can see as far as anywhere else (1,800), and
there are more structures, ground guns (22, or 27 in the cavern) and power-ups
(18) to match the extra ground.

- The carriers cruise slowly (30 units/s, a lap of the base in about 200 seconds)
  in a straight line, Red north and Blue south, so they're never closer
  together than at the start. Nothing is built in their lanes.
- **Destroy the enemy carrier to win**, whatever the score. The score limit
  applies too if you set one (it's NONE to start with).
- When a carrier goes down, everyone sees the final shot and the explosion
  again in slow motion from outside, before the results appear. Esc (or
  gamepad Start) skips it.
- Its hull has 1,250 points and is armoured: a laser bolt does only 3 damage,
  a missile its full 45. Missiles are your anti-ship weapon.
- Three turrets along its back shoot at enemy fighters within about 1,100
  units. Pilots they shoot down don't count toward the score.
- Each turret can be targeted and destroyed by itself: 22 laser hits or
  six missiles. **It counts as a kill**, but does no damage to the carrier's hull.
  A destroyed turret stays out of action for 4 minutes.
- Turrets fire homing missiles too, at pilots 350 to 1,400 units away that
  they've kept in sight for 2 seconds. Each has four, and reloads 1 minute
  after firing the first. Only one turret missile chases a pilot at a time.
- You launch, and respawn, alongside your own carrier.
- Flying into a carrier's hull destroys your fighter.
- About a third of the bots are raiders that go after the enemy carrier (and
  ground guns); the rest mostly dogfight.
- Top left: both carriers' hull gauges. You're warned when yours is under
  attack. On the radar a carrier is a bar.

## Playing as a gunner

![Tracking an attacker from a carrier's aft turret](docs/images/gun-turret.png)

Any player can man a gun instead of flying: one of their own carrier's turrets,
or a ground gun in a scenario without carriers (or when the turrets are taken).
Choose **You Fly: Gun Turret** in the briefing, and which **Turret** if there are
carriers. Someone joining a LAN game chooses on the Join screen.

- **Controls** are the ones you fly with: left/right turns the gun, W / stick
  forward lowers it, and fire, missile and next target work as usual. There's no
  throttle. A gun turns all the way round and from just below level to nearly
  straight up (guns hanging from a roof point down instead).
- **The gun is better than when it runs itself:** same damage, range, missiles
  and strength, but it fires three times as fast, and your shots go exactly where
  you aim, helped by your aim assist, without the computer's random scatter.
- **Missiles:** carrier turrets only. Keep a pilot 350 to 1,400 units away near
  your sights for 2 seconds to lock. Only one chases a target at a time.
- **HUD:** bearing along the top, elevation at the side with the gun's stops, a
  range scale with the reach of the laser and missiles, the firing solution on
  your target (range, closing speed, flight time, lead), the nearest threats, and
  the state of your carrier's other turrets.
- **When your gun is destroyed** you take another after 3 seconds: a free turret on
  your carrier if there is one, otherwise the nearest free ground gun. If none
  is free, the destroyed ground gun closest to your carrier is rebuilt for you at once,
  however long it had left (without a carrier, the one closest to where you were).
- **Friendly fire:** your own side's pilots can hit a turret with a player in it
  (nobody scores for that, and friendly bots don't aim at it). Turrets that run
  themselves are still safe from their own side.
- **Changing over:** pause menu, **Change Station**: any ship, or any free gun. What
  you leave blows up at once. A ship drops its missiles and rapid-fire guns; a
  gun is gone for its usual rebuilding time (4 minutes on a carrier, 2 minutes
  on the ground). It takes 3 seconds and doesn't count as a death.
- A gunner is one of the pilots in the match, and scores like one.

How fast a manned gun swings is under `gunner` in the tuning (see
[the pace of the game](#the-pace-of-the-game)): `traverse` and `elevate` in degrees a
second, `spin_up` and `spin_down` for how quickly it starts and stops. `fire_rate`
is how many times faster it fires than a gun that runs itself.

## The ships

Pick one under **You Fly** in the briefing (or on the Join screen), or change
during a match: pause menu, **Change Station**. Bots all fly Darts.

| | Dart | Gnat | Anvil | Maul |
|---|---|---|---|---|
| Role | all-rounder | dogfighter | heavy gunship | torpedo bomber |
| Speed | 85-380 | 0-330 | 60-243 | 65-255 |
| Turn (degrees/s) | 69 | 115 | 43 | 40 |
| Steepest climb | 34 deg | 46 deg | 26 deg | 26 deg |
| Shields | 100 | 55 | 200 | 150 |
| Hull (players only) | 50 | none | none | none |
| Laser damage, a second at the full rate | 100 | 67 | 167 | 63 |
| Bolts hit within | 30 | 22 | 42 | 40 |
| Carries | 4 missiles | none | 4 missiles | 2 torpedoes |

- **Gnat:** can stop completely at zero throttle, and fires for 15 seconds before its guns
  overheat, five times as long as a Dart. It can't lock or carry missiles, and leaves
  missile pickups for others.
- **Anvil:** its four cannons overheat in 2.5 seconds instead of 3.
- **Maul:** starts every life with both torpedoes. Each does 250 damage, so five sink
  a carrier. They're slower than missiles (450) and turn wide. A missile pickup
  reloads them.
- You start with half-rate guns in every ship, as described below.

The numbers are in `spacecombat/sim/hangar.py`. To try others, put them under
`craft` in the tuning (see [the pace of the game](#the-pace-of-the-game)). More ideas are in
`docs/ship-hangar.html`: open it in a browser.

## Starting out and drops

- You start every life, including the first, with **no missiles** (except in a Maul) and guns that
  fire at **half the full rate** (about 4 shots a second instead of 8).
- Bots always start with four missiles and full-rate guns.
- A destroyed fighter, player or bot, **drops what it had**: a missile pickup
  holding the missiles it had left, and a rapid-fire pickup if its guns were at
  the full rate. Anyone can take them, and they vanish after 30 seconds.
- Drops happen even with the Power-ups option off. Then shooting down bots (or
  better-armed players) is the only way to arm yourself.

## Power-ups (match option)

Turn on **Power-ups** in the briefing (any scenario). Eight spinning wireframe
pickups (18 in the carrier scenarios) float over the base; fly through one to take it:

- **Cyan diamond, shields:** recharged to full at once.
- **Yellow cube, rapid fire:** very rapid fire for 10 seconds (the countdown
  shows under your missiles), then the full fire rate until you're destroyed.
- **Orange pyramid, missiles:** rack refilled.

A taken power-up reappears somewhere else 12 seconds later, as a random kind.
They show on the radar as small crosses when within visual range. Bots grab
them when they need one, or when one is close and no fight is.

## Missiles

- Most ships carry up to 4, and have to pick them up: see "Starting out and drops"
  above. Keep your target within about 12 deg of the nose for 1 second to
  lock: a diamond closes in with rising beeps, then turns red with a steady
  tone. Press missile to launch.
- Missiles fly faster than any ship (550 vs 380) but turn slowly, run 5.8
  seconds and do 45 damage (two hits don't quite kill a fresh ship).
- **Dodging:** when you hear the alarm and see MISSILE, go to full throttle
  and turn hard while it is still far off. In testing, breaking at 700 units
  escapes about 75% of the time; a slow ship that does nothing is always
  hit. Better still, put a tower between you and it: missiles stop on
  structures. Incoming missiles show red on the radar.
- Bots launch when they hold a lock, and dodge too: aces break early, easy
  bots late.

## The pace of the game

One set of rules for everyone (you, the bots, and every machine in a LAN
game: the host's rules are sent to everyone who joins). The base is 4,000
units across both ways (6,000 in the carrier scenarios), the ceiling is at 650 and you can see 1,800 units.
A Dart flies at 85-380 and turns at up to 1.2 radians a second. Every number
lives in `spacecombat/sim/tuning.py` (the structures and guns are under
`terrain` and `guns`), and you can override any of them in `settings.json`:

    "tuning": {"ceiling": 800, "ship": {"max_speed": 500}, "guns": {"count": 5}}

A Dart's hull is `max_hull` under `ship`, and `bot_hull` gives the bots one.

`ship`, `laser` and `missile` are the Dart's, and the other ships' wherever they don't
have their own. To change one of those, name it under `craft`:

    "tuning": {"craft": {"gnat": {"ship": {"yaw_rate": 1.8}, "laser": {"damage": 9}}}}

## LAN games

- **Host LAN Game** opens your game as soon as you go on to the scenarios, so
  friends can join and wait while you choose; you see who's there. Going back
  from the scenarios closes it again.
- While you host, your address and port stay in the top right corner of every
  screen, so you can call them out to anyone who wants to join.
- Bots fill the empty seats. A player who joins a full match takes a bot's place
  (in co-op, any wingman's), and a player who leaves is replaced by a bot again.
  Anyone can join mid-match.
- **Teams:** joining a team match, you choose red, blue or either (the team with
  fewer ships), and keep that choice for the host's next matches. Bots change
  sides to keep the teams even; if there aren't enough bots, they can be uneven.
- **Gunners:** what you choose to fly on the Join screen, or change to during a
  match, holds for the host's next matches too. If two players want the same gun,
  the first to ask gets it and the other gets the next one. When a gunner leaves
  the game, the computer runs their gun again.
- **Join LAN Game** lists the games on your network as they answer. You can
  also type an address (`192.168.1.20`, or `192.168.1.20:47900` for another
  port).
- The game uses UDP port 47800 (the host can change it before choosing a scenario). On the host's
  computer, the firewall must let that port in; LAN discovery also uses 47801.
- The host runs the real game. Your own ship or gun responds instantly (it's
  predicted on your machine); everyone else is shown about 0.1 s behind,
  smoothed.
- In a LAN game the menu doesn't pause anything. When the host leaves, the
  game ends for everyone. At the end of a match the host chooses Play Again or
  Change Scenario, and everyone still connected goes into the next match.
- Everyone needs the same version of the game.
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
- **HUD style**: visor (the default), eagle, halo, deck or classic. See [The HUD](#the-hud).
- **Lettering**: vector (drawn with lines, like the old cabinets) or classic
  (an ordinary font).
- **Field of view**, **frame limit** and **volume**.

## Status

Phases 1-8 built an open-space dogfight in a 3D wrap-around cube (engine,
input + Controls menu, combat, single player, missiles, LAN, polish, match
options). That proved too hard to fight in, so the game was reworked into
low-level combat over an enemy base: arcade flight with a ceiling, terrain
and crashing, ground guns and a top-down radar. The asteroid and
3D reference-grid options were retired; capital ships became team
bases.

## License

[MIT](LICENSE)
