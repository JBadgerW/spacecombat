"""Building a match: the world, the ships, the bots. No pygame here."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from .ai.bot import CALLSIGNS, DIFFICULTIES, CombatBot, WanderBot
from .sim.arena import Arena
from .sim.rules import FFA, TEAM_COLORS, TEAMS, MatchRules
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

    @staticmethod
    def from_cfg(d: dict) -> "MatchSetup":
        known = MatchSetup.__dataclass_fields__
        return MatchSetup(**{k: v for k, v in d.items() if k in known})

    def to_cfg(self) -> dict:
        return asdict(self)


def build_match(setup: MatchSetup, player_name: str | None, arena_size: float = 6000,
                view_range_fraction: float = 0.45, seed: int | None = None):
    """Returns (world, player_ship_or_None, bots). player_name None = bots only (demo)."""
    rules = MatchRules(setup.mode, setup.score_limit, setup.time_limit_min * 60.0)
    world = World(Arena(arena_size), seed=seed, view_range_fraction=view_range_fraction, rules=rules)
    rng = world.rng
    n_bots = max(0, min(setup.bots, MAX_SHIPS - (1 if player_name else 0)))
    difficulty = setup.difficulty if setup.difficulty in DIFFICULTIES or setup.difficulty == "drones" \
        else "normal"
    names = [n for n in CALLSIGNS if n != (player_name or "").upper()]
    rng.shuffle(names)

    team_sizes = {1: 0, 2: 0}
    player = None
    if player_name:
        team = setup.player_team if setup.mode == TEAMS else 0
        color = TEAM_COLORS[team] if team else 0
        player = world.add_ship(player_name, team=team, color=color)
        if team:
            team_sizes[team] += 1

    bots = []
    for i in range(n_bots):
        if setup.mode == TEAMS:
            # Fill the smaller team; ties go to the team without the player.
            other = 2 if setup.player_team == 1 else 1
            team = other if team_sizes[other] <= team_sizes[3 - other] else 3 - other
            team_sizes[team] += 1
            color = TEAM_COLORS[team]
        else:
            team, color = 0, 1 + i % 7
        ship = world.add_ship(names[i % len(names)], team=team, color=color)
        if difficulty == "drones":
            bots.append(WanderBot(ship.id, rng))
        else:
            bots.append(CombatBot(ship.id, rng, difficulty))
    return world, player, bots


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
