"""Players in guns over the network: a host and its clients on this computer."""
import time

import numpy as np
import pytest

from spacecombat import config, scenarios
from spacecombat.input.controls import ControlState
from spacecombat.match import DART, GUN, MatchSetup, build_match, start_in_gun
from spacecombat.math3d import heading_climb
from spacecombat.net.client import ClientSession
from spacecombat.sim import events as ev
from spacecombat.sim import gunnery
from spacecombat.sim.world import DT
from test_net import Rig, run

CARRIERS = MatchSetup(mode="team", capitals=True, bots=0, score_limit=0)


def join(rig, name, station=GUN, turret=1, team=1):
    c = ClientSession(("127.0.0.1", rig.host.port), name, team=team, station=station, turret=turret)
    rig.clients.append(c)
    for _ in range(100):
        c.poll()
        rig.host.poll()
        if c.status == "connected":
            return c
        time.sleep(0.002)
    raise AssertionError(c.status)


def post_of(rig, c):
    """The gun a client is in, by the host's reckoning."""
    return rig.world.ships.get(rig.world.ships[c.own_id].post)


def name_of(rig, c):
    return gunnery.station_name(rig.world, post_of(rig, c))


def quiet(rig):
    """No shots from the empty guns."""
    for g in rig.world.ships.values():
        if (g.is_gun or g.is_turret) and not g.manned_by:
            g.fire_cooldown = g.missile_cooldown = 1e9


@pytest.fixture
def rig():
    r = Rig(CARRIERS)
    quiet(r)
    yield r
    r.close()


def test_joining_in_the_turret_you_want_or_the_next_one(rig):
    a, b = join(rig, "a", turret=2), join(rig, "b", turret=2)
    d = join(rig, "d", station=DART)
    run(rig, 30)
    assert name_of(rig, a) == "MIDSHIPS TURRET"
    assert post_of(rig, b) is not post_of(rig, a) and post_of(rig, b).is_turret
    assert not rig.world.ships[d.own_id].gunner
    for c in (a, b, d):                                     # everyone sees who is where
        for s in rig.world.ships.values():
            m = c.world.ships[s.id]
            assert (m.gunner, m.post, m.manned_by) == (s.gunner, s.post, s.manned_by)
        assert [t.id for t in gunnery.battery(c.world, 1)] == [t.id for t in gunnery.battery(rig.world, 1)]
    assert a.own.carrier is a.world.capital_of(1)


def test_a_ground_gun_without_carriers():
    r = Rig(MatchSetup(bots=0, score_limit=0))
    try:
        c = join(r, "a", team=None)
        assert post_of(r, c).is_gun
    finally:
        r.close()


def test_with_every_gun_down_you_join_waiting_for_one(rig):
    for g in rig.world.guns() + rig.world.turrets_of(1):
        g.alive, g.respawn_timer = False, 0.5
    c = join(rig, "a")
    me = rig.world.ships[c.own_id]
    assert me.gunner and not me.alive
    run(rig, 60)
    assert me.alive and post_of(rig, c).manned_by == me.id and c.own.alive


def test_your_aim_is_instant_and_agrees_with_the_host(rig):
    c = join(rig, "a", turret=2)
    run(rig, 30)
    before = heading_climb(c.own.R[2])[0]
    ctl = rig.client_inputs["a"] = ControlState(yaw=1.0, pitch=0.5)
    c.tick(ctl)                                             # (nothing has reached the host yet)
    assert heading_climb(c.own.R[2])[0] != before
    run(rig, 60)
    rig.client_inputs["a"] = ControlState()
    run(rig, 30)
    host = rig.world.ships[c.own_id]
    assert np.allclose(c.own.R, host.R, atol=1e-3)
    assert np.allclose(c.world.ships[host.post].R[2], host.R[2], atol=1e-3)
    run(rig, 60)                                            # it rides along with the carrier
    gap = np.linalg.norm(rig.world.arena.delta(c.own.pos, host.pos))
    assert gap < 10 and np.allclose(c.own.pos, c.world.ships[host.post].pos)


def test_your_shots_appear_at_once_and_only_once(rig):
    c = join(rig, "a", turret=2)
    run(rig, 30)
    post_of(rig, c).fire_cooldown = 0.0                     # (it was one of the quiet ones)
    rig.client_events.clear()
    rig.events.clear()
    rig.client_inputs["a"] = ControlState(fire=True, pitch=0.3)
    run(rig, 90)                                            # (the second shot is in the air)
    fired = [e for e in rig.events if isinstance(e, ev.LaserFired) and e.ship_id == c.own_id]
    drawn = [e for e in rig.client_events["a"] if isinstance(e, ev.LaserFired) and e.ship_id == c.own_id]
    assert len(fired) >= 2 and abs(len(drawn) - len(fired)) <= 1
    assert (c.world.lasers.gun == post_of(rig, c).id).any()


def test_a_pilots_own_shots_are_heard(rig):
    c = join(rig, "a", station=DART)
    run(rig, 30)
    rig.client_inputs["a"] = ControlState(fire=True)
    run(rig, 30)
    assert any(isinstance(e, ev.LaserFired) and e.ship_id == c.own_id for e in rig.client_events["a"])


@pytest.mark.parametrize("drop", [0.0, 0.4])
def test_changing_station(drop):
    rig = Rig(CARRIERS, drop=drop)
    try:
        quiet(rig)
        c = join(rig, "a", station=DART)
        run(rig, 30)
        me = rig.world.ships[c.own_id]
        aft = gunnery.battery(c.world, 1)[2]
        c.change_station(True, aft.id)
        run(rig, 240)
        assert me.alive and me.post == aft.id and me.deaths == 0
        assert c.own.gunner and c.own.post == aft.id and c.own.alive
        kills = [e for e in rig.events if isinstance(e, ev.Killed) and e.victim_id == me.id]
        assert [e.kind for e in kills] == ["station"]        # asked for in every packet, done once
        c.change_station(False)
        run(rig, 240)
        gun = rig.world.ships[aft.id]
        assert me.alive and not me.gunner and not gun.alive and gun.respawn_timer > 200
        assert not c.own.gunner and c.own.carrier is None and c.own.speed > 0
        assert not c.world.ships[aft.id].alive and c.world.ships[aft.id].respawn_timer > 200
    finally:
        rig.close()


def test_two_players_asking_for_one_gun(rig):
    a, b = join(rig, "a", station=DART), join(rig, "b", station=DART)
    run(rig, 30)
    fore = gunnery.battery(rig.world, 1)[0]
    a.change_station(True, fore.id)
    b.change_station(True, fore.id)
    run(rig, 240)
    posts = {post_of(rig, a).id, post_of(rig, b).id}
    assert len(posts) == 2 and fore.id in posts


def test_the_gun_goes_back_to_the_computer_when_you_leave(rig):
    c = join(rig, "a")
    run(rig, 10)
    gun = post_of(rig, c)
    c.close()
    rig.clients.remove(c)
    run(rig, 10)
    assert gun.alive and gun.manned_by == 0 and c.own_id not in rig.world.ships


def test_the_next_match_starts_where_you_last_were(rig):
    c = join(rig, "a", station=DART)
    run(rig, 20)
    c.change_station(True, gunnery.battery(c.world, 1)[2].id)
    run(rig, 240)
    rig.world, rig.me, rig.bots = build_match(rig.setup, "HOSTY", seed=9)
    rig.host.attach(rig.world, rig.bots, rig.setup, rig.me.id)
    run(rig, 30)
    assert name_of(rig, c) == "AFT TURRET" and c.own.gunner
    assert rig.world.ships[c.own_id].deaths == 0


def test_an_old_request_does_not_follow_you_into_a_new_game(rig):
    """The count of requests starts again when the host lets you back in from the lobby."""
    c = join(rig, "a", station=DART)
    run(rig, 20)
    c.change_station(True, 0)
    run(rig, 240)
    rig.host.open_lobby()
    for _ in range(50):
        c.poll()
        rig.host.poll()
        time.sleep(0.001)
    assert c.status == "waiting"
    rig.world, rig.me, rig.bots = build_match(rig.setup, "HOSTY", seed=9)
    rig.host.attach(rig.world, rig.bots, rig.setup, rig.me.id)
    c.last_hello = 0.0
    for _ in range(50):
        c.poll()
        rig.host.poll()
        time.sleep(0.001)
    assert c.status == "connected"
    run(rig, 30)
    me = rig.world.ships[c.own_id]
    assert me.alive and me.gunner
    c.change_station(False)
    run(rig, 240)
    assert not me.gunner and me.alive


def test_a_shot_down_gunner_gets_another_gun(rig):
    c = join(rig, "a", turret=2)
    run(rig, 30)
    gun = post_of(rig, c)
    rig.world.damage(gun, 1e6, 0, gun.pos, "laser", rig.events)
    run(rig, 15)
    assert not c.own.alive
    run(rig, 220)
    assert c.own.alive and c.own.post == post_of(rig, c).id != gun.id
    assert post_of(rig, c).is_turret


# ---- a whole client game --------------------------------------------------------------
@pytest.mark.parametrize("scenario", ["carriers", "dogfight"])
def test_the_gunners_display_in_a_lan_game(game, scenario):
    setup = scenarios.get(scenario).setup()
    setup.bots = 2
    r = Rig(setup)
    try:
        game.cfg["net"].update(station=GUN, turret=3)
        game.join(("127.0.0.1", r.host.port))
        game.net.team = 1
        for i in range(500):
            r.host.poll()
            evs = r.world.step(r.host.inputs(), DT)
            r.host.after_step(evs)
            game.frame(DT)
            if i == 60:
                assert game.player.gunner and game.player.alive
                game.open_pause_menu()
                items = game.menus.screens[-1].items
                next(it for it in items if it.label == "CHANGE STATION").on_select()
            if i == 90:
                menu = game.menus.screens[-1]
                next(it for it in menu.items if it.label == "DART").on_select()
        assert game.state == "playing" and not game.menus.open
        assert game.player.alive and not game.player.gunner
        assert not r.world.ships[game.net.own_id].gunner
    finally:
        r.close()


# ---- the menus ------------------------------------------------------------------------
def test_the_briefing_offers_a_gun_and_remembers_it(game):
    from spacecombat.ui.menus import BriefingMenu

    def row(menu, label):
        menu.selected = [i.label for i in menu.items].index(label)
        return menu.items[menu.selected]
    menu = BriefingMenu(game, scenarios.get("carriers"))
    game.menus.push(menu)
    assert "TURRET" not in [i.label for i in menu.items]
    row(menu, "YOU FLY")
    menu.act("left")                                    # (the gun is the last choice)
    assert menu.current().value() == "GUN TURRET"
    row(menu, "TURRET")
    menu.act("right")
    assert menu.current().value() == "MIDSHIPS"
    row(menu, "LAUNCH").on_select()
    w, me = game.world, game.player
    assert gunnery.station_name(w, w.ships[me.post]) == "MIDSHIPS TURRET"
    saved = scenarios.load_setup(config.load(), "carriers")
    assert (saved.station, saved.turret) == (GUN, 2)
    assert scenarios.load_setup(config.load(), "dogfight").station == DART
    game.change_station(False)                          # PLAY AGAIN starts where you are now
    game.play_again()
    assert not game.player.gunner
    # Without carriers there's no turret to choose.
    menu = BriefingMenu(game, scenarios.get("dogfight"))
    game.menus.push(menu)
    row(menu, "YOU FLY")
    menu.act("left")                                    # (the gun is the last choice)
    assert "TURRET" not in [i.label for i in menu.items]


def test_the_join_screen_remembers_what_you_fly(game):
    from spacecombat.ui.menus import JoinMenu
    menu = JoinMenu(game)
    game.menus.push(menu)
    menu.selected = [i.label for i in menu.items].index("YOU FLY")
    menu.act("left")
    menu.selected += 1
    menu.act("left")
    game.render(0.0)
    assert (config.load()["net"]["station"], config.load()["net"]["turret"]) == (GUN, 3)


def test_starting_in_a_gun_when_the_carriers_are_all_taken():
    w, me, _ = build_match(CARRIERS, "ME", seed=2)
    for i in range(3):
        start_in_gun(w, w.add_ship(f"P{i}", team=1), 1)
    start_in_gun(w, me, 1)
    gun = w.ships[me.post]
    far = [float(w.arena.distance(w.capital_of(1).pos, g.pos)) for g in w.guns()]
    assert gun.is_gun and float(w.arena.distance(w.capital_of(1).pos, gun.pos)) <= sorted(far)[len(far) // 2]
