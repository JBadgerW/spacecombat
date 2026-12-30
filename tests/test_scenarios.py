"""The scenario list, saved options, and the co-op rules."""
import json

import pytest

from spacecombat import config
from spacecombat.match import CROWD, MAX_SHIPS, bot_inputs, build_match, team_counts
from spacecombat.render import art
from spacecombat.scenarios import BY_ID, COOP, SCENARIOS, load_setup, merged_tuning, remember
from spacecombat.sim.tuning import Tuning
from spacecombat.sim.rules import MatchRules
from spacecombat.sim.world import DT
from test_net import Rig, run

STRIKE = BY_ID["strike"]


@pytest.mark.parametrize("sc", SCENARIOS, ids=lambda s: s.id)
def test_every_scenario_builds(sc):
    assert sc.art in art.PICTURES and len(sc.name) <= 15
    setup = sc.setup()
    assert all(hasattr(setup, name) for name in sc.options)
    w, p, bots = build_match(setup, "ME", seed=2)
    assert bots and p.team == (0 if sc.sides == "solo" else 1)
    assert w.rules.capitals == sc.capitals and w.rules.coop == (sc.sides == COOP)
    assert MatchRules.from_dict(w.rules.to_dict()) == w.rules


def test_options_are_remembered_per_scenario(isolated_config):
    cfg = config.load()
    a = load_setup(cfg, "dogfight")
    a.bots = 7
    remember(cfg, a)
    b = load_setup(cfg, "strike")
    b.enemies = 2
    remember(cfg, b)
    config.save(cfg)
    cfg = config.load()
    assert load_setup(cfg).scenario == "strike" and load_setup(cfg).enemies == 2
    assert load_setup(cfg, "dogfight").bots == 7 and load_setup(cfg, "team").bots == 3


def test_saved_options_cannot_change_the_rules_or_break_the_setup():
    s = STRIKE.setup({"coop": False, "mode": "ffa", "enemies": "lots", "wingmen": 1, "junk": 3})
    assert s.is_coop and s.enemies == STRIKE.setup().enemies and s.wingmen == 1


@pytest.mark.parametrize("old, scenario, bots", [
    ({"bots": 5}, "dogfight", 5), ({"mode": "team"}, "team", 3),
    ({"mode": "team", "capitals": True, "bots": 7, "score_limit": 0}, "carriers", 7)])
def test_settings_from_before_scenarios_carry_over(isolated_config, old, scenario, bots):
    path = config.config_path()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"player_name": "ACE", "match": old}))
    cfg = config.load()
    setup = load_setup(cfg)
    assert (setup.scenario, setup.bots) == (scenario, bots)
    assert setup.score_limit == old.get("score_limit", 10)
    assert "match" not in cfg


def test_the_players_tuning_goes_on_top_of_the_scenarios(monkeypatch):
    monkeypatch.setitem(STRIKE.tuning, "ceiling", 500.0)
    monkeypatch.setitem(STRIKE.tuning, "guns", {"count": 3, "damage": 1.0})
    t = merged_tuning("strike", {"guns": {"count": 9}})
    assert t == {**STRIKE.tuning, "guns": {"count": 9, "damage": 1.0}} and t["ceiling"] == 500.0
    assert STRIKE.tuning["guns"]["count"] == 3 and merged_tuning("", None) == {}


@pytest.mark.parametrize("scenario, structures, guns", [
    ("carriers", 118, 22), ("strike", 118, 22), ("cavern_carriers", 157, 27)])
def test_carrier_scenarios_have_a_wider_base_and_the_same_sight(scenario, structures, guns):
    t = Tuning.from_overrides(merged_tuning(scenario, None))
    w, _, _ = build_match(BY_ID[scenario].setup({"powerups": True}), "ME", t, seed=3)
    red, blue = w.capital_of(1), w.capital_of(2)
    assert abs(w.arena.delta(red.pos, blue.pos)[0]) == 3000
    assert w.view_range == pytest.approx(Tuning().view_range)
    assert structures - 5 <= len(w.terrain) <= structures       # (a few may not find room)
    assert len(w.powerups) == 18
    assert sum(s.is_gun for s in w.ships.values()) == guns
    assert t.terrain.tower_half == Tuning().terrain.tower_half       # more of them, not bigger


def rig(**options):
    return Rig(STRIKE.setup(options))


def test_coop_joiners_take_wingmens_places_never_enemies():
    r = rig(wingmen=1, enemies=6)
    try:
        assert team_counts(r.world) == {1: 2, 2: 6}
        a = r.join("one", team=None)                       # not asked for a team
        assert a.status == "connected" and r.world.ships[a.own_id].team == 1
        assert team_counts(r.world) == {1: 2, 2: 6}        # in the wingman's place
        r.join("two", team=2)                              # asking for the other side is no use
        assert team_counts(r.world) == {1: 3, 2: 6}
        a.close()
        r.clients.remove(a)
        run(r, 5)
        assert team_counts(r.world) == {1: 2, 2: 6}
        r.clients.pop().close()
        run(r, 5)
        assert team_counts(r.world) == {1: 2, 2: 6}        # the wingman is back
    finally:
        r.close()


def test_coop_holds_eight_players_against_eight_bots():
    r = rig(wingmen=0, enemies=8)
    try:
        for i in range(MAX_SHIPS - 1):
            assert r.join(f"p{i}", team=None).status == "connected"
        assert team_counts(r.world) == {1: 8, 2: 8}
        late = r.join("late", team=None)
        assert late.status == "rejected" and "FULL" in late.reason
    finally:
        r.close()


def test_hull_damage_is_credited_and_sinking_the_carrier_wins():
    r = rig(wingmen=0, enemies=1)
    try:
        c = r.join("guest", team=None)
        guest, cap = r.world.ships[c.own_id], r.world.capital_of(2)
        cap.invulnerable = 0.0
        r.world.damage(cap, 45.0, guest.id, cap.pos, "missile", [])
        run(r, 20)
        assert guest.hull_damage == c.own.hull_damage == 45
        r.world.damage(cap, 1e6, guest.id, cap.pos, "missile", [])
        run(r, 2)
        assert guest.hull_damage == cap.spec.max_shields   # no credit for overkill
        assert r.world.over.winner_team == 1
    finally:
        r.close()


def test_a_crowd_of_bots_takes_turns_thinking():
    w, p, bots = build_match(STRIKE.setup({"wingmen": 7, "enemies": 8}), "ME", seed=3)
    assert len(bots) > CROWD
    thoughts = []
    for b in bots:
        real = b.think
        b.think = lambda world, dt, b=b, real=real: thoughts.append((b.ship_id, dt)) or real(world, dt)
    w.step(bot_inputs(w, bots, DT), DT)
    assert len(thoughts) == len(bots)                      # everyone needs a first thought
    for _ in range(2):
        thoughts.clear()
        inputs = bot_inputs(w, bots, DT)
        assert len(inputs) == len(bots) and abs(len(thoughts) - len(bots) / 2) <= 1
        assert all(dt == 2 * DT for _, dt in thoughts)
        w.step(inputs, DT)
