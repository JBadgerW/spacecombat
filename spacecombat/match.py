"""Building a match: the world, the ships, the bots. No pygame here."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .ai.bot import CALLSIGNS, DIFFICULTIES, CombatBot, WanderBot
from .sim.rules import FFA, TEAM_COLORS, TEAMS, MatchRules
from .sim.tuning import Tuning
from .sim.world import World

MAX_SHIPS = 8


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

    @property
    def has_capitals(self) -> bool:
        return self.mode == TEAMS and self.capitals

    @staticmethod
    def from_cfg(d: dict) -> "MatchSetup":
        known = MatchSetup.__dataclass_fields__
        return MatchSetup(**{k: v for k, v in d.items() if k in known})

    def to_cfg(self) -> dict:
        return asdict(self)


def build_match(setup: MatchSetup, player_name: str | None, tuning: Tuning | None = None,
                seed: int | None = None, aim_assist: float = 0.0):
    """Returns (world, player_ship_or_None, bots). player_name None = bots only (demo)."""
    rules = MatchRules(setup.mode, setup.score_limit, setup.time_limit_min * 60.0,
                       capitals=setup.has_capitals, powerups=setup.powerups)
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
        team = setup.player_team if setup.mode == TEAMS else 0
        color = TEAM_COLORS[team] if team else 0
        player = world.add_ship(player_name, team=team, color=color)
        player.aim_assist = aim_assist

    bots = []
    for _ in range(n_bots):
        add_bot(world, bots, setup, avoid_team=setup.player_team if setup.mode == TEAMS else 0)
    return world, player, bots


def team_counts(world) -> dict[int, int]:
    counts = {1: 0, 2: 0}
    for s in world.fighters():
        if s.team in counts:
            counts[s.team] += 1
    return counts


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
               armed: bool = False):
    """Add a ship with a sensible color, on `team` if given (team games only),
    otherwise on the smaller one. `armed` ships (bots) start every life with
    missiles and full-rate guns."""
    if setup.mode == TEAMS:
        team = team or smaller_team(world, avoid_team)
        return world.add_ship(name, team=team, color=TEAM_COLORS[team], armed=armed)
    return world.add_ship(name, team=0, color=free_color(world), armed=armed)


def add_bot(world, bots: list, setup: MatchSetup, avoid_team: int = 0):
    """Add one bot (pilot + ship) to the match."""
    ship = place_ship(world, setup, free_callsign(world), avoid_team, armed=True)
    difficulty = setup.difficulty if setup.difficulty in DIFFICULTIES else "normal"
    if setup.difficulty == "drones":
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
    if setup.mode == TEAMS:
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
    if setup.mode != TEAMS:
        return
    while True:
        c = team_counts(world)
        bigger = 1 if c[1] > c[2] else 2
        if abs(c[1] - c[2]) < 2 or not any(world.ships[b.ship_id].team == bigger for b in bots):
            return
        remove_bot(world, bots, setup, bigger)
        add_bot(world, bots, setup)


def run_headless(world, bots, seconds: float, player_inputs=None) -> list:
    """Run a match without a window. Returns every event."""
    from .sim.world import DT
    events = []
    for _ in range(int(seconds / DT)):
        inputs = {b.ship_id: b.think(world, DT) for b in bots}
        if player_inputs:
            inputs.update(player_inputs)
        events += world.step(inputs, DT)
        if world.over:
            break
    return events
