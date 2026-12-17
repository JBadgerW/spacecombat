"""Match rules: free-for-all or teams, first to the score limit, optional time limit."""
from __future__ import annotations

from dataclasses import dataclass

FFA = "ffa"
TEAMS = "team"
TEAM_NAMES = {1: "RED", 2: "BLUE"}
TEAM_COLORS = {1: 1, 2: 2}          # palette indices


@dataclass
class MatchRules:
    mode: str = FFA
    score_limit: int = 10           # kills (FFA) or team kills (teams); 0 = none
    time_limit: float = 0.0         # seconds; 0 = none


@dataclass
class MatchOver:
    """Event: the match just ended."""
    winner: str                     # display text, e.g. "VIPER" or "RED TEAM" or "DRAW"
    winner_ship: int = 0
    winner_team: int = 0


def team_scores(world) -> dict[int, int]:
    scores = {1: 0, 2: 0}
    for s in world.ships.values():
        if s.team in scores:
            scores[s.team] += s.kills
    return scores


def standings(world) -> list:
    """Ships sorted best first: most kills, then fewest deaths."""
    return sorted(world.ships.values(), key=lambda s: (-s.kills, s.deaths, s.id))


def check_end(world) -> MatchOver | None:
    """Returns a MatchOver if the rules say the match has ended."""
    rules = world.rules
    timed_out = rules.time_limit > 0 and world.time >= rules.time_limit
    if rules.mode == TEAMS:
        scores = team_scores(world)
        best = max(scores, key=scores.get)
        reached = rules.score_limit > 0 and scores[best] >= rules.score_limit
        if reached or timed_out:
            if scores[1] == scores[2]:
                return MatchOver("DRAW")
            return MatchOver(f"{TEAM_NAMES[best]} TEAM", winner_team=best)
        return None
    order = standings(world)
    if not order:
        return None
    top = order[0]
    reached = rules.score_limit > 0 and top.kills >= rules.score_limit
    if reached or timed_out:
        if len(order) > 1 and order[1].kills == top.kills and not reached:
            return MatchOver("DRAW")
        return MatchOver(top.name, winner_ship=top.id)
    return None
