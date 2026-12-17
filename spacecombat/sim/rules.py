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
    capitals: bool = False          # team mode: each team has a capital ship to defend
    powerups: bool = False          # pickups float in the arena
    asteroids: bool = False         # a field of rocks: cover and obstacles
    grid: bool = False              # a faint reference grid fills space (visual only)

    def to_dict(self) -> dict:
        return {"mode": self.mode, "score_limit": self.score_limit,
                "time_limit": self.time_limit, "capitals": self.capitals,
                "powerups": self.powerups, "asteroids": self.asteroids, "grid": self.grid}

    @staticmethod
    def from_dict(d: dict) -> "MatchRules":
        return MatchRules(str(d.get("mode", FFA)), int(d.get("score_limit", 0)),
                          float(d.get("time_limit", 0.0)), bool(d.get("capitals", False)),
                          bool(d.get("powerups", False)), bool(d.get("asteroids", False)),
                          bool(d.get("grid", False)))


@dataclass
class MatchOver:
    """Event: the match just ended."""
    winner: str                     # display text, e.g. "VIPER" or "RED TEAM" or "DRAW"
    winner_ship: int = 0
    winner_team: int = 0


def fighters(world) -> list:
    """The pilots' ships (everything except capital ships)."""
    return [s for s in world.ships.values() if not s.is_capital]


def team_scores(world) -> dict[int, int]:
    scores = {1: 0, 2: 0}
    for s in fighters(world):
        if s.team in scores:
            scores[s.team] += s.kills
    return scores


def standings(world) -> list:
    """Ships sorted best first: most kills, then fewest deaths."""
    return sorted(fighters(world), key=lambda s: (-s.kills, s.deaths, s.id))


def check_end(world) -> MatchOver | None:
    """Returns a MatchOver if the rules say the match has ended."""
    rules = world.rules
    timed_out = rules.time_limit > 0 and world.time >= rules.time_limit
    if rules.mode == TEAMS:
        if rules.capitals:
            lost = {s.team for s in world.ships.values() if s.is_capital and not s.alive}
            if len(lost) == 2:
                return MatchOver("DRAW")
            if lost:
                best = 3 - lost.pop()
                return MatchOver(f"{TEAM_NAMES[best]} TEAM", winner_team=best)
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
