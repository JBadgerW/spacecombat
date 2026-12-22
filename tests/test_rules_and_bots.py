import math

import numpy as np

from spacecombat.ai.bot import CombatBot, steer_toward
from spacecombat.match import MatchSetup, build_match, run_headless
from spacecombat.math3d import look_rotation
from spacecombat.sim.arena import Arena
from spacecombat.sim.events import Hit, Killed
from spacecombat.sim.rules import MatchOver
from spacecombat.sim.world import DT, World


def kill(w, victim, killer):
    w.damage(victim, 1000, killer.id, victim.pos, "laser", [])


def test_ffa_ends_at_score_limit():
    w, p, bots = build_match(MatchSetup(bots=2, score_limit=2), "ME", seed=1)
    a, b = (w.ships[x.ship_id] for x in bots)
    kill(w, a, p)
    assert not w.step({})
    kill(w, b, p)
    ev = w.step({})
    over = [e for e in ev if isinstance(e, MatchOver)]
    assert over and over[0].winner == "ME" and w.over
    assert w.step({}) == []                         # frozen afterwards


def test_team_scores_and_time_limit_draw():
    w, p, bots = build_match(MatchSetup(mode="team", bots=3, score_limit=0, time_limit_min=1), "ME", seed=1)
    enemies = [s for s in w.fighters() if s.team != p.team]
    friend = next(s for s in w.fighters() if s.team == p.team and s is not p)
    kill(w, enemies[0], p)
    kill(w, friend, enemies[1])
    w.time = 59.99
    ev = w.step({})
    assert any(isinstance(e, MatchOver) and e.winner == "DRAW" for e in ev)


def test_team_win():
    w, p, bots = build_match(MatchSetup(mode="team", bots=3, score_limit=2, player_team=2), "ME", seed=1)
    assert p.team == 2
    enemies = [s for s in w.fighters() if s.team != p.team]
    kill(w, enemies[0], p)
    friend = next(s for s in w.fighters() if s.team == p.team and s is not p)
    kill(w, enemies[1], friend)
    ev = w.step({})
    assert any(isinstance(e, MatchOver) and e.winner == "BLUE TEAM" for e in ev)


def test_steering_points_the_right_way():
    w = World(Arena(6000), seed=0)
    s = w.add_ship("s", pos=[3000, 300, 3000], R=look_rotation([0, 0, 1]))
    up_right = np.array([1.0, 1.0, 3.0]) / math.sqrt(11)
    p, y, r = steer_toward(s, up_right, 1.0)
    assert p > 0 and y > 0
    behind_left = np.array([-1.0, -0.2, -1.0])
    p, y, r = steer_toward(s, behind_left, 1.0)
    assert y == -1.0 and p < 0 and r == 0.0         # hard left, a little down


def test_bots_stay_off_the_ground_and_out_of_the_structures():
    w, _, bots = build_match(MatchSetup(bots=7, difficulty="normal", score_limit=0), None, seed=5)
    ev = run_headless(w, bots, 60)
    crashes = [e for e in ev if isinstance(e, Hit) and e.kind == "crash"]
    assert len(crashes) <= 3
    assert all(0 < s.pos[1] <= w.arena.ceiling for s in w.fighters())


def test_bot_hunts_down_a_drifting_target():
    w = World(Arena(6000), seed=1)
    a = w.add_ship("A", pos=[3000, 300, 3000], R=look_rotation([1, 0, 0]))
    b = w.add_ship("B", pos=[3000, 300, 4500], R=look_rotation([0, 0, 1]))
    b.throttle = 0.3
    bot = CombatBot(a.id, w.rng, "normal")
    for _ in range(60 * 30):
        w.step({a.id: bot.think(w, DT)})
        if a.kills:
            break
    assert a.kills == 1


def test_bot_match_produces_kills_and_few_rams():
    w, _, bots = build_match(MatchSetup(bots=6, difficulty="ace", score_limit=0), None, seed=7)
    ev = run_headless(w, bots, 90)
    kills = [e for e in ev if isinstance(e, Killed)]
    assert len(kills) >= 2
    assert sum(k.kind == "ram" for k in kills) <= len(kills) // 2


def test_bots_fire_missiles_and_score_with_them():
    from spacecombat.sim.events import Hit, MissileFired
    w, _, bots = build_match(MatchSetup(bots=6, difficulty="ace", score_limit=0), None, seed=11)
    ev = run_headless(w, bots, 120)
    assert sum(isinstance(e, MissileFired) for e in ev) >= 3
    assert any(isinstance(e, Hit) and e.kind == "missile" for e in ev)
