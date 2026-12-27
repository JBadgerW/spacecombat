import numpy as np
import pytest

from spacecombat.ai.bot import CombatBot
from spacecombat.input.controls import ControlState
from spacecombat.net import protocol as P
from spacecombat.sim.events import LaserFired
from spacecombat.sim.world import DT, World

FIRE = ControlState(fire=True)


def lone_ship():
    w = World(seed=1)
    me = w.add_ship("ME", pos=[1000, 300, 1000])
    me.spec.min_speed = me.spec.max_speed = 0.0
    return w, me


def seconds_until(w, me, done, ctl, limit=60.0):
    for tick in range(1, int(limit / DT)):
        w.step({me.id: ctl})
        if done():
            return tick * DT
    raise AssertionError("never happened")


@pytest.mark.parametrize("full_rate, rapid", [(False, 0.0), (True, 0.0), (True, 99.0)])
def test_three_seconds_of_fire_overheats_at_any_fire_rate(full_rate, rapid):
    w, me = lone_ship()
    me.full_rate, me.rapid = full_rate, rapid
    assert seconds_until(w, me, lambda: me.overheated, FIRE) == pytest.approx(3.0, abs=0.05)


def test_locked_until_cool_and_each_overheat_doubles_the_cooling_time():
    w, me = lone_ship()
    for cooling in (5.0, 10.0, 20.0):
        assert seconds_until(w, me, lambda: me.overheated, FIRE) == pytest.approx(3.0, abs=0.05)
        # Holding the trigger neither fires nor slows the cooling.
        shots = []
        for _ in range(int((cooling - 0.1) / DT)):
            shots += [e for e in w.step({me.id: FIRE}) if isinstance(e, LaserFired)]
        assert not shots and me.overheated
        assert seconds_until(w, me, lambda: not me.overheated, ControlState()) == pytest.approx(0.1, abs=0.05)
        assert me.heat == 0.0
    assert any(isinstance(e, LaserFired) for e in w.step({me.id: FIRE}))


def test_letting_go_early_cools_steadily_without_locking():
    w, me = lone_ship()
    for _ in range(int(1.5 / DT)):
        w.step({me.id: FIRE})
    assert me.heat == pytest.approx(0.5, abs=0.02)
    seconds_until(w, me, lambda: me.fire_cooldown == 0, ControlState())
    hot = me.heat
    for _ in range(int(1.0 / DT)):
        w.step({})
    assert hot - me.heat == pytest.approx(0.2, abs=0.01) and not me.overheated
    assert any(isinstance(e, LaserFired) for e in w.step({me.id: FIRE}))


def test_tapping_the_trigger_is_no_cooler_than_holding_it():
    w, me = lone_ship()
    for _ in range(int(3.2 / DT)):
        w.step({me.id: ControlState(fire=me.fire_cooldown <= DT)})
    assert me.overheats == 1


def test_respawning_resets_the_guns():
    w, me = lone_ship()
    me.heat, me.overheated, me.overheats = 1.0, True, 3
    w.respawn(me, [])
    assert (me.heat, me.overheated, me.overheats) == (0.0, False, 0)


def test_heat_travels_over_the_wire():
    _, me = lone_ship()
    me.heat, me.overheated, me.overheats = 0.75, True, 2
    st = P.ship_from_wire(P.ship_to_wire(me))
    assert (st["heat"], st["overheated"], st["overheats"]) == (0.75, True, 2)


def test_bots_hold_fire_before_their_guns_lock():
    w, me = lone_ship()
    foe = w.add_ship("FOE", pos=me.pos + 400 * me.forward, R=me.R)
    foe.throttle, foe.spec = 0.0, me.spec
    bot = CombatBot(me.id, np.random.default_rng(1), "ace")
    hottest = 0.0
    for _ in range(int(20 / DT)):
        foe.shields = 100.0
        w.step({me.id: bot.think(w, DT)})
        hottest = max(hottest, me.heat)
    assert 0.8 < hottest < 1.0 and me.overheats == 0
