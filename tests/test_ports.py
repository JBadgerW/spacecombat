"""Ports: the openings in a walled arena that the carriers go round through."""
import numpy as np
import pygame
import pytest
from test_cavern import match
from test_net import Rig, run

from spacecombat import config
from spacecombat.__main__ import Game
from spacecombat.input.controls import ControlState
from spacecombat.math3d import attitude
from spacecombat.render.hud import pull_up, scope_walls
from spacecombat.render.models import CAPITAL
from spacecombat.scenarios import get
from spacecombat.sim.events import Hit
from spacecombat.sim.terrain import Terrain
from spacecombat.sim.world import DT

L = 6000.0
RED_X, BLUE_X = 1500.0, 4500.0


@pytest.fixture
def w():
    """Cavern Carriers with nothing in it but the carriers."""
    world, _, _ = match(bots=0)
    world.terrain = Terrain()
    for s in [*world.fighters(), *world.guns()]:
        world.remove_ship(s.id)
    world.powerups = []
    return world


def put_carrier(w, team, z):
    cap = w.capital_of(team)
    cap.pos[2] = z
    w._move_capital(cap, 0.0)
    cap.snap()
    w.tick += 1
    return cap


def fighter(w, x, y, z, heading=0.0, **kw):
    s = w.add_ship("A", pos=np.array([x, y, z]), R=attitude(heading, 0.0), **kw)
    s.invulnerable = 0.0
    return s


def test_each_carrier_has_its_own_ports_just_big_enough(w):
    red, blue = sorted(w.arena.ports)
    assert (red.x, red.team, blue.x, blue.team) == (RED_X, 1, BLUE_X, 2)
    for port, cap in ((red, w.capital_of(1)), (blue, w.capital_of(2))):
        v = CAPITAL.verts @ cap.R + cap.pos
        sides = port.half - np.abs(v[:, 0] - port.x).max()
        height = port.high - v[:, 1].max() if port.team == 1 else v[:, 1].min() - port.low
        assert 10 <= sides <= 20 and 10 <= height <= 20
        for t in w.turrets_of(port.team):
            assert w.arena.in_port(t.pos[0], t.pos[1], t.spec.radius)


def test_carriers_go_straight_out_of_one_port_and_in_at_the_other(w):
    red, blue = put_carrier(w, 1, L - 40.0), put_carrier(w, 2, 40.0)
    shields = red.shields, blue.shields
    for _ in range(180):                                 # 90 units
        before = red.pos.copy()
        w.step({}, DT)
        assert np.allclose(w.arena.delta(before, red.pos), [0.0, 0.0, 0.5])
    assert red.pos == pytest.approx([RED_X, 50.0, 50.0]) and blue.pos == pytest.approx([BLUE_X, 650.0, L - 50.0])
    assert (red.shields, blue.shields) == shields
    for cap in (red, blue):
        for t in w.turrets_of(cap.team):
            assert np.linalg.norm(w.arena.delta(cap.pos, t.pos)) < 250 and 0 <= t.pos[2] < L


def test_distance_goes_through_a_port_only_in_a_straight_line(w):
    a = w.arena
    here, there = np.array([RED_X, 70.0, 100.0]), np.array([RED_X, 70.0, L - 100.0])
    assert np.allclose(a.delta(here, there), [0, 0, -200]) and np.allclose(a.delta(there, here), [0, 0, 200])
    aside = np.array([RED_X + 400.0, 70.0, 100.0])
    assert np.allclose(a.delta(aside, there), [-400, 0, L - 200])
    both = a.delta(np.array([here, aside])[:, None], np.array([there, here])[None])
    assert np.allclose(both[0, 0], [0, 0, -200]) and np.allclose(both[1, 0], [-400, 0, L - 200])
    assert np.allclose(a.wrap(np.array([[RED_X, 70.0, -5.0], [RED_X + 90, 70.0, -5.0]]))[:, 2], [L - 5, -5.0])


@pytest.mark.parametrize("x, y, heading", [(RED_X, 70.0, 0.0), (RED_X, 70.0, np.pi), (BLUE_X, 630.0, 0.0),
                                           (BLUE_X, 630.0, np.pi)])
def test_a_fighter_can_fly_through_any_port(w, x, y, heading):
    for team in (1, 2):
        put_carrier(w, team, L / 2)
    north = np.cos(heading) > 0
    s = fighter(w, x, y, L - 150.0 if north else 150.0, heading)
    assert pull_up(w, s) == ""
    for _ in range(90):
        w.step({s.id: ControlState()}, DT)
    assert s.shields == 100 and s.sector.tolist() == [0, 0, 1 if north else -1]
    assert s.pos[2] < 400 if north else s.pos[2] > L - 400


@pytest.mark.parametrize("x, y", [(RED_X + 70.0, 70.0), (RED_X + 200.0, 70.0), (RED_X, 180.0), (BLUE_X, 70.0),
                                  (RED_X, 630.0)])
def test_missing_the_port_is_a_crash(w, x, y):
    s = fighter(w, x, y, L - 150.0)
    assert pull_up(w, s) == "TURN"
    hits = [e for _ in range(90) for e in w.step({s.id: ControlState()}, DT) if isinstance(e, Hit)]
    assert hits and hits[0].kind == "crash" and s.pos[2] > L / 2


def test_shots_and_sight_go_through_ports_but_not_walls(w):
    for team in (1, 2):
        put_carrier(w, team, L / 2)
    s, foe = fighter(w, RED_X, 70.0, L - 200.0), fighter(w, RED_X, 70.0, 300.0)
    assert w.line_clear(s.pos, foe.pos)
    w.lasers.add(s.pos, np.array([0.0, 0.0, 2600.0]), s.id, 0)
    for _ in range(20):
        w.step({x.id: ControlState(throttle=-1.0) for x in (s, foe)}, DT)
    assert foe.shields == 88
    # Something just beyond the port blocks the view; so does the wall beside it.
    w.terrain = Terrain(np.array([[RED_X, 100.0, 150.0]]), np.array([[40.0, 100.0, 20.0]]))
    a, b = np.array([RED_X, 70.0, L - 200.0]), np.array([RED_X, 70.0, 300.0])
    assert not w.line_clear(a, b)
    hit, t, k = w.terrain.segment_hits(w.arena, a[None], np.array([[0.0, 0.0, 500.0]]))
    assert hit[0] and k[0] == 0 and t[0] == pytest.approx(330 / 500)
    hit, t, k = w.terrain.segment_hits(w.arena, a[None] + [100.0, 0, 0], np.array([[0.0, 0.0, 500.0]]))
    assert hit[0] and k[0] == -1 and t[0] == pytest.approx(200 / 500)


@pytest.mark.parametrize("end, centre", [(1, L - 60.0), (-1, 60.0)])
def test_both_ends_of_a_carrier_halfway_through_are_solid(w, end, centre):
    """Its centre is beyond the wall from where the shots and the ship come from."""
    cap = put_carrier(w, 1, centre)
    z = 100.0 if end == 1 else L - 100.0                  # part of the hull sticks out here
    side = np.array([RED_X + 300.0, 50.0, z])
    s = fighter(w, *side, heading=-np.pi / 2, team=2)
    hull = cap.shields
    w.lasers.add(side, np.array([-2600.0, 0.0, 0.0]), s.id, 2)
    s.pos[1] = 400.0
    for _ in range(8):
        w.step({}, DT)
    assert cap.shields == hull - 3
    from spacecombat.sim.weapons import Missile
    w.missiles.append(Missile(1, s.id, 2, 0, side.copy(), np.array([-1.0, 0.0, 0.0]), 500.0, age=1.0))
    for _ in range(40):
        w.step({}, DT)
    assert cap.shields == hull - 48
    s.pos = np.array([RED_X + 60.0, 50.0, z])
    w.tick += 1
    w._ram_checks(list(w.ships.values()), DT, events := [])
    assert any(isinstance(e, Hit) and e.kind == "ram" and e.target_id == s.id for e in events)


@pytest.mark.parametrize("z", [5.0, 200.0, L - 200.0, L - 5.0])
def test_pilots_launch_inside_and_not_at_the_wall(w, z):
    for team in (1, 2):
        cap = put_carrier(w, team, z)
        for _ in range(10):
            s = w.add_ship("P", team=team)
            assert w.arena.wall_room(s.pos) >= 149
            assert w.arena.wall_room(s.pos + s.forward * 400) > 0
            assert s.pos[0] - cap.pos[0] != 0


def test_ports_show_as_gaps_on_the_radar(w):
    lines = scope_walls(w.arena, np.array([RED_X, 300.0, 500.0]), 0.0, 1000.0)
    assert len(lines) == 2
    assert lines[0][1][0] == pytest.approx(-75) and lines[1][0][0] == pytest.approx(75)


def test_the_view_through_a_port(isolated_config):
    """Nothing is drawn beyond a wall except in the opening, where the far end shows."""
    g = Game(config.load(), seed=3, start=get("cavern_carriers").setup({"bots": 1, "difficulty": "drones"}))
    try:
        g.frame(1 / 60)
        red = g.world.capital_of(1)
        for centre in (3000.0, L - 5.0, 5.0, 200.0):
            red.pos[2] = centre
            g.world._move_capital(red, 0.0)
            for z in (L - 3.0, L - 100.0, L - 700.0):
                g.player.pos, g.player.R = np.array([RED_X, 100.0, z]), attitude(0.0, 0.0)
                g.player.snap()
                g.render(1.0)
                assert g.screen.get_clip().size == g.screen.get_size()
                assert np.allclose(g.camera.pos, g.player.pos)
    finally:
        pygame.quit()


def test_a_lan_guest_has_the_same_ports():
    setup = get("cavern_carriers").setup({"bots": 0})
    r = Rig(setup)
    try:
        r.world, r.me, r.bots = match(bots=0)
        put_carrier(r.world, 1, L - 10.0)
        r.host.attach(r.world, r.bots, setup, r.me.id)
        c = r.join("guest", team=2)
        run(r, 60)
        assert c.world.arena.ports == r.world.arena.ports and len(c.world.arena.ports) == 2
        mine, theirs = c.world.capital_of(1), r.world.capital_of(1)
        assert theirs.pos[2] < 100                       # it went through
        assert np.linalg.norm(c.world.arena.delta(mine.pos, theirs.pos)) < 20
    finally:
        r.close()
