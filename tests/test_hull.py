"""The hull a player's Dart has under its shields."""
import numpy as np
import pytest

from spacecombat.match import MatchSetup
from spacecombat.net import protocol as P
from spacecombat.sim import events as ev
from spacecombat.sim.hangar import ANVIL, DART, GNAT, MAUL
from spacecombat.sim.powerups import Powerup
from spacecombat.sim.tuning import Tuning
from spacecombat.sim.world import DT, World

from test_net import Rig
from test_net import run as run_rig


def dart(tuning=None, **kw):
    w = World(seed=1, **({"tuning": tuning} if tuning else {}))
    s = w.add_ship("ME", pos=np.array([1000.0, 300.0, 1000.0]), R=np.eye(3), **kw)
    return w, s


def hurt(w, s, amount):
    found = []
    w.damage(s, amount, 0, s.pos, "laser", found)
    return any(isinstance(e, ev.Killed) for e in found)


def test_only_a_players_dart_has_a_hull():
    assert dart()[1].hull == 50
    assert dart(armed=True)[1].hull == 0
    assert all(dart(craft=c)[1].hull == 0 for c in (GNAT, ANVIL, MAUL))
    w, _ = dart()
    assert w.add_capital(1).hull == 0


def test_damage_spills_from_the_shields_into_the_hull():
    w, s = dart()
    assert not hurt(w, s, 90) and (s.shields, s.hull) == (10, 50)
    assert not hurt(w, s, 12) and (s.shields, s.hull) == (0, 48)
    assert not hurt(w, s, 40) and (s.shields, s.hull) == (0, 8)
    assert hurt(w, s, 8) and not s.alive


@pytest.mark.parametrize("armed,hits", [(False, 13), (True, 9)])
def test_laser_hits_to_kill(armed, hits):
    w, s = dart(armed=armed)
    n = 1
    while not hurt(w, s, w.tuning.laser.damage):
        n += 1
    assert n == hits


def test_shields_recover_but_the_hull_does_not_until_respawn():
    w, s = dart()
    hurt(w, s, 120)
    s.throttle = 0.0
    for _ in range(round(25 / DT)):
        w.step({}, DT)
    assert s.shields == 100 and s.hull == 30
    hurt(w, s, 110)
    w._apply_powerup(s, Powerup(1, "shield", s.pos))
    assert s.shields == 100 and s.hull == 20
    assert hurt(w, s, 120)
    w.respawn(s, [])
    assert s.craft == DART and s.hull == 50


def test_tuning_can_give_bots_a_hull_and_take_the_players_away():
    t = Tuning.from_overrides({"ship": {"max_hull": 0, "bot_hull": 25}})
    assert dart(t)[1].hull == 0 and dart(t, armed=True)[1].hull == 25


def test_the_wire_carries_the_hull():
    _, s = dart()
    s.hull = 12.5
    assert P.ship_from_wire(P.ship_to_wire(s))["hull"] == 12.5 and "hull" in P.SHIP_FIELDS


def test_lan_players_see_everyones_hull():
    rig = Rig(MatchSetup(bots=2, score_limit=0))
    try:
        c = rig.join("GUEST")
        run_rig(rig, 30)
        rig.me.hull = 20.0
        run_rig(rig, 30)
        seen = c.world.ships
        assert seen[rig.me.id].hull == 20 and seen[rig.me.id].max_hull == 50
        assert seen[c.own_id].max_hull == 50
        assert all(seen[b.ship_id].max_hull == 0 for b in rig.bots)
    finally:
        rig.close()
