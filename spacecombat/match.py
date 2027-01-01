"""Building a match: the world, the ships, the bots. No pygame here."""
from __future__ import annotations

from dataclasses import dataclass

from .ai.bot import CALLSIGNS, DIFFICULTIES, CombatBot, WanderBot
from .sim import gunnery
from .sim.hangar import CRAFT, DART
from .sim.rules import FFA, TEAM_COLORS, TEAMS, MatchRules
from .sim.tuning import Tuning
from .sim.world import World

CROWD = 8                           # more bots than this take turns to think
MAX_SHIPS = 8                       # pilots in a match; in co-op, on each side


GUN = "gun"
STATIONS = [*CRAFT, GUN]            # what a player can fly (or shoot from)


@dataclass
class MatchSetup:
    mode: str = FFA                 # "ffa" or "team"
    bots: int = 3
    difficulty: str = "normal"      # "drones" (harmless targets), "easy", "normal", "ace"
    score_limit: int = 10
    time_limit_min: int = 0         # 0 = none
    player_team: int = 1            # team mode only: 1 red, 2 blue
    capitals: bool = False          # team mode only: each team defends a slowly moving carrier
    powerups: bool = False          # pickups float over the base
    coop: bool = False              # team mode only: all players are red, against an all-bot blue
    wingmen: int = 2                # co-op: bots on the players' side ...
    enemies: int = 4                # ... and against them (`bots` isn't used)
    station: str = DART             # what the player mans at first: one of STATIONS ...
    turret: int = 1                 # ... and which of their carrier's turrets, from the bow (if there is one)
    scenario: str = ""              # its id in scenarios.py ("" = none in particular)

    @property
    def has_capitals(self) -> bool:
        return self.mode == TEAMS and self.capitals

    @property
    def is_coop(self) -> bool:
        return self.mode == TEAMS and self.coop


def build_match(setup: MatchSetup, player_name: str | None, tuning: Tuning | None = None,
                seed: int | None = None, aim_assist: float = 0.0):
    """Returns (world, player_ship_or_None, bots). player_name None = bots only (demo)."""
    rules = MatchRules(setup.mode, setup.score_limit, setup.time_limit_min * 60.0,
                       capitals=setup.has_capitals, powerups=setup.powerups,
                       coop=setup.is_coop)
    world = World(seed=seed, rules=rules, tuning=tuning)
    if setup.has_capitals:
        for team in (1, 2):
            world.add_capital(team)
    world.setup_base()
    if setup.powerups:
        world.setup_powerups()
    n_bots = max(0, min(setup.bots, MAX_SHIPS - (1 if player_name else 0)))

    player = None
    if player_name:
        team = 1 if setup.is_coop else setup.player_team if setup.mode == TEAMS else 0
        color = TEAM_COLORS[team] if team else 0
        player = world.add_ship(player_name, team=team, color=color, craft=setup.station)
        player.aim_assist = aim_assist
        if setup.station == GUN:
            start_in_gun(world, player, setup.turret)

    bots = []
    if setup.is_coop:
        for _ in range(max(0, min(setup.wingmen, MAX_SHIPS - (1 if player_name else 0)))):
            add_bot(world, bots, setup, team=1)
        for _ in range(max(1, min(setup.enemies, MAX_SHIPS))):
            add_bot(world, bots, setup, team=2)
        return world, player, bots
    for _ in range(n_bots):
        add_bot(world, bots, setup, avoid_team=setup.player_team if setup.mode == TEAMS else 0)
    return world, player, bots


def start_in_gun(world, pilot, turret: int = 1) -> None:
    """Join the match in a gun: this one of the carrier's turrets if it's free
    (or the next that is, or the closest ground gun), or any ground gun when
    there's no carrier. With none free, the pilot waits for one (see gunnery.step)."""
    free = gunnery.free_guns(world, pilot)
    battery = gunnery.battery(world, pilot.team) if pilot.team else []
    if not free:
        if battery or world.guns():
            pilot.gunner, pilot.alive, pilot.shields = True, False, 0.0
        return
    gun = free[0]
    if battery:
        wanted = battery[max(0, turret - 1):turret]
        gun = wanted[0] if wanted and wanted[0] in free else gun
    else:
        gun = free[int(world.rng.integers(len(free)))]
    gunnery.man(world, pilot, gun)


def team_counts(world) -> dict[int, int]:
    counts = {1: 0, 2: 0}
    for s in world.fighters():
        if s.team in counts:
            counts[s.team] += 1
    return counts


def pilots_in(world, setup: MatchSetup) -> int:
    """Pilots counted against MAX_SHIPS: everyone, or in co-op the players' side."""
    return team_counts(world)[1] if setup.is_coop else len(world.fighters())


def replaceable_bots(world, bots: list, setup: MatchSetup) -> list:
    """The bots a joining player may take the place of (never a co-op enemy)."""
    if not setup.is_coop:
        return list(bots)
    return [b for b in bots if world.ships[b.ship_id].team == 1]


def smaller_team(world, avoid_team: int = 0) -> int:
    """The team with fewer ships; on a tie, not `avoid_team` (else red)."""
    c = team_counts(world)
    if c[1] != c[2]:
        return 1 if c[1] < c[2] else 2
    return 2 if avoid_team == 1 else 1


def free_color(world) -> int:
    used = {s.color for s in world.ships.values()}
    for c in range(1, 8):
        if c not in used:
            return c
    return 1 + len(world.ships) % 7


def free_callsign(world) -> str:
    used = {s.name.upper() for s in world.ships.values()}
    names = [n for n in CALLSIGNS if n not in used]
    if not names:
        return f"BOT{len(world.ships) + 1}"
    return names[int(world.rng.integers(len(names)))]


def place_ship(world, setup: MatchSetup, name: str, avoid_team: int = 0, team: int = 0,
               armed: bool = False, craft: str = DART):
    """Add a ship with a sensible color, on `team` if given (team games only),
    otherwise on the smaller one. `armed` ships (bots) start every life with
    missiles and full-rate guns."""
    if setup.mode == TEAMS:
        team = team or smaller_team(world, avoid_team)
        return world.add_ship(name, team=team, color=TEAM_COLORS[team], armed=armed, craft=craft)
    return world.add_ship(name, team=0, color=free_color(world), armed=armed, craft=craft)


def add_bot(world, bots: list, setup: MatchSetup, avoid_team: int = 0, team: int = 0):
    """Add one bot (pilot + ship) to the match. Co-op wingmen always fly at
    normal skill: the difficulty is the enemy's."""
    ship = place_ship(world, setup, free_callsign(world), avoid_team, team, armed=True)
    difficulty = setup.difficulty if setup.difficulty in DIFFICULTIES else "normal"
    if setup.is_coop and ship.team == 1:
        bots.append(CombatBot(ship.id, world.rng, "normal"))
    elif setup.difficulty == "drones":
        bots.append(WanderBot(ship.id, world.rng))
    else:
        bots.append(CombatBot(ship.id, world.rng, difficulty))
    return ship


def remove_bot(world, bots: list, setup: MatchSetup, team: int = 0) -> bool:
    """Take one bot out. In team games it comes from `team`, or from the bigger
    team if not given, when that team has one. False if there are no bots."""
    if not bots:
        return False
    choice = bots[-1]
    if setup.is_coop:
        friends = replaceable_bots(world, bots, setup)
        if not friends:
            return False
        choice = friends[-1]
    elif setup.mode == TEAMS:
        c = team_counts(world)
        team = team or (1 if c[1] > c[2] else 2)
        for b in reversed(bots):
            if world.ships[b.ship_id].team == team:
                choice = b
                break
    bots.remove(choice)
    world.remove_ship(choice.ship_id)
    return True


def balance_bots(world, bots: list, setup: MatchSetup) -> None:
    """Even out the teams by moving bots across. Humans stay where they are."""
    if setup.mode != TEAMS or setup.is_coop:
        return
    while True:
        c = team_counts(world)
        bigger = 1 if c[1] > c[2] else 2
        if abs(c[1] - c[2]) < 2 or not any(world.ships[b.ship_id].team == bigger for b in bots):
            return
        remove_bot(world, bots, setup, bigger)
        add_bot(world, bots, setup)


def bot_inputs(world, bots: list, dt: float) -> dict:
    """What every bot does this tick. In a crowd they take turns, each thinking
    every other tick and holding its controls in between: that keeps the big
    co-op matches as smooth as the small ones."""
    if len(bots) <= CROWD:
        return {b.ship_id: b.think(world, dt) for b in bots}
    out = {}
    for b in bots:
        held = getattr(b, "held", None)
        ship = world.ships.get(b.ship_id)
        if held is None or ship is None or not ship.alive or (b.ship_id + world.tick) % 2 == 0:
            held = b.held = b.think(world, dt if held is None else 2 * dt)
        out[b.ship_id] = held
    return out


def run_headless(world, bots, seconds: float, player_inputs=None) -> list:
    """Run a match without a window. Returns every event."""
    from .sim.world import DT
    events = []
    for _ in range(int(seconds / DT)):
        inputs = bot_inputs(world, bots, DT)
        if player_inputs:
            inputs.update(player_inputs)
        events += world.step(inputs, DT)
        if world.over:
            break
    return events
