"""The scenarios: what the host (or a single player) can choose to fly.

Each Scenario fixes who fights whom and what the goal is, and names the
options the player may change on its briefing screen. Adding one to SCENARIOS
is enough to put it on the scenario screen.

  sides = SOLO     everyone for themselves
          VERSUS   red against blue; bots keep the teams even
          COOP     the players (red, with wingmen) against an all-bot blue

`tuning` holds overrides like the ones in settings.json, for scenarios that
want another arena; the player's own overrides are applied on top.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from .match import STATIONS, MatchSetup
from .sim.rules import FFA, TEAMS

SOLO, VERSUS, COOP = "solo", "versus", "coop"

STATION = ("station", "turret")      # (the turret only shows if there are carriers)
LIMITS = ("score_limit", "time_limit_min")


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str                       # at most 15 letters, to fit its tile
    goal: str                       # one line
    sides: str
    options: tuple                  # MatchSetup fields the player may change, in screen order
    art: str                        # a picture in render/art.py
    capitals: bool = False
    defaults: dict = field(default_factory=dict)
    tuning: dict = field(default_factory=dict)

    @property
    def tag(self) -> str:
        return "CO-OP" if self.sides == COOP else "VERSUS"

    def setup(self, saved: dict | None = None) -> MatchSetup:
        """The match to play: this scenario's rules, with the player's saved options."""
        s = MatchSetup(scenario=self.id, mode=FFA if self.sides == SOLO else TEAMS,
                       coop=self.sides == COOP, capitals=self.capitals, **self.defaults)
        for k, v in (saved or {}).items():
            if k in self.options and type(v) is type(getattr(s, k)) and (k != "station" or v in STATIONS):
                setattr(s, k, v)
        return s

    def saved(self, setup: MatchSetup) -> dict:
        """The part of `setup` worth remembering."""
        return {k: getattr(setup, k) for k in self.options}


# An arena walled in under a solid roof, which half of the structures and guns hang from.
# (Carriers go through ports in the walls.)
CAVERN = {"roof": True, "walls": True, "ceiling": 700.0,
          "terrain": {"hanging": 0.5, "towers": 44, "tower_height": (140.0, 420.0),
                      "bunkers": 26, "bunker_height": (30.0, 110.0)},
          "guns": {"count": 12}}

# The carrier scenarios are half as wide again (6000, not 4000), so the carriers
# start farther apart. You see as far as ever (1800), and there are 2.25 times as
# many structures, guns and power-ups, to keep the ground as busy.
WIDE = {"arena_size": 6000.0, "view_range_fraction": 0.3,
        "terrain": {"towers": 68, "bunkers": 50}, "guns": {"count": 22}, "powerup": {"count": 18}}
WIDE_CAVERN = {**CAVERN, **WIDE, "terrain": {**CAVERN["terrain"], "towers": 99, "bunkers": 58},
               "guns": {"count": 27}, "capital": {"blue_hangs": True}}

SCENARIOS = [
    Scenario("dogfight", "DOGFIGHT", "EVERY PILOT FOR THEMSELVES: SHOOT DOWN THE MOST SHIPS", SOLO,
             (*STATION, "bots", "difficulty", *LIMITS, "powerups"), art="dogfight"),
    Scenario("team", "TEAM DOGFIGHT", "RED AGAINST BLUE: THE TEAM WITH THE MOST KILLS WINS", VERSUS,
             ("player_team", *STATION, "bots", "difficulty", *LIMITS, "powerups"), art="team"),
    Scenario("carriers", "CARRIER BATTLE", "RED AGAINST BLUE: DESTROY THE ENEMY CARRIER, DEFEND YOUR OWN", VERSUS,
             ("player_team", *STATION, "bots", "difficulty", *LIMITS, "powerups"), art="carriers",
             capitals=True, defaults={"score_limit": 0, "bots": 5}, tuning=WIDE),
    Scenario("strike", "CARRIER STRIKE", "ALL PILOTS TOGETHER: SINK THE ENEMY CARRIER BEFORE THEY SINK YOURS", COOP,
             (*STATION, "wingmen", "enemies", "difficulty", *LIMITS, "powerups"), art="strike",
             capitals=True, defaults={"score_limit": 0}, tuning=WIDE),
    Scenario("cavern", "CAVERN DOGFIGHT", "EVERY PILOT FOR THEMSELVES, SHUT IN BY SOLID WALLS AND A ROOF", SOLO,
             (*STATION, "bots", "difficulty", *LIMITS, "powerups"), art="cavern", tuning=CAVERN),
    Scenario("cavern_carriers", "CAVERN CARRIERS", "RED'S CARRIER IS ON THE FLOOR, BLUE'S HANGS FROM THE ROOF: DESTROY THE ENEMY'S",
             VERSUS, ("player_team", *STATION, "bots", "difficulty", *LIMITS, "powerups"), art="cavern_carriers",
             capitals=True, defaults={"score_limit": 0, "bots": 5},
             tuning=WIDE_CAVERN),
]
BY_ID = {s.id: s for s in SCENARIOS}


def get(scenario_id: str) -> Scenario:
    return BY_ID.get(scenario_id, SCENARIOS[0])


def load_setup(cfg: dict, scenario_id: str | None = None) -> MatchSetup:
    """The setup for a scenario (default: the last one played) with its saved options."""
    sc = get(scenario_id or cfg.get("scenario", ""))
    saved = cfg.get("scenarios", {}).get(sc.id)
    return sc.setup(saved if isinstance(saved, dict) else None)


def remember(cfg: dict, setup: MatchSetup) -> None:
    """Note `setup` in the settings as the last one played."""
    sc = get(setup.scenario)
    cfg["scenario"] = sc.id
    cfg.setdefault("scenarios", {})[sc.id] = sc.saved(setup)


def merged_tuning(scenario_id: str, player_overrides: dict | None) -> dict:
    """Tuning overrides for a match: the scenario's, then the player's own."""
    out = copy.deepcopy(BY_ID[scenario_id].tuning) if scenario_id in BY_ID else {}
    for k, v in (player_overrides or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = {**out[k], **v}
        else:
            out[k] = v
    return out
