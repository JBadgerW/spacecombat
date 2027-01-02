"""Arenas with a solid roof: hanging structures and guns, and a carrier upside down."""
import numpy as np
import pygame
import pytest
from test_net import Rig, run

from spacecombat import config
from spacecombat.__main__ import FINALE, Game
from spacecombat.ai.bot import terrain_safety
from spacecombat.input.controls import ControlState
from spacecombat.match import GUN, build_match
from spacecombat.math3d import attitude, heading_climb
from spacecombat.render.hud import pull_up, scope_walls
from spacecombat.render.styles import STYLES, make_hud
from spacecombat.scenarios import get, merged_tuning
from spacecombat.sim.arena import Arena
from spacecombat.sim.events import Hit, LaserFired
from spacecombat.sim.terrain import Terrain
from spacecombat.sim.tuning import Tuning
from spacecombat.sim.view import pilot_camera
from spacecombat.sim.world import DT, World


def tuning(scenario="cavern_carriers"):
    return Tuning.from_overrides(merged_tuning(scenario, None))


def match(scenario="cavern_carriers", seed=3, **options):
    return build_match(get(scenario).setup(options), "ME", tuning(scenario), seed=seed)


def empty_world():
    return World(seed=1, tuning=tuning("cavern"))


def test_structures_and_guns_stand_and_hang():
    w, _, _ = match("cavern")
    t, top = w.terrain, w.arena.ceiling
    up = [k for k in range(len(t)) if t.hangs(k)]
    assert 0.3 < len(up) / len(t) < 0.7
    for k in range(len(t)):
        assert t.top(k) == pytest.approx(top) if k in up else t.bottom(k) == pytest.approx(0.0)
    signs = {g.up_sign for g in w.guns()}
    assert signs == {1.0, -1.0}
    for g in w.guns():                              # each stands on something solid
        behind = g.pos - np.array([0.0, 30.0 * g.up_sign, 0.0])
        assert not w.line_clear(g.pos, behind)


def test_the_open_arena_has_nothing_hanging():
    w, _, _ = build_match(get("dogfight").setup(), "ME", seed=3)
    assert not w.arena.roof and not any(w.terrain.hangs(k) for k in range(len(w.terrain)))
    assert all(g.up_sign > 0 for g in w.guns())


def test_flying_into_the_roof_bounces_you_down_and_hurts():
    w = empty_world()
    s = w.add_ship("A", pos=np.array([1000.0, 640.0, 1000.0]), R=attitude(0.0, 0.5))
    s.invulnerable = 0.0
    assert pull_up(w, s) == "DIVE"
    hits = []
    for _ in range(90):
        hits += [e for e in w.step({s.id: ControlState(pitch=1.0)}, DT) if isinstance(e, Hit)]
        assert s.pos[1] <= w.arena.ceiling
        if hits:
            break
    assert hits[0].kind == "crash" and s.shields < 85
    assert heading_climb(s.forward)[1] < 0


def test_the_warning_says_which_way_to_go():
    w = empty_world()
    s = w.add_ship("A", pos=np.array([1000.0, 350.0, 1000.0]), R=attitude(0.0, 0.0))
    assert pull_up(w, s) == ""
    half = np.array([[60.0, 200.0, 60.0]])
    w.terrain = Terrain(np.array([[1000.0, 500.0, 1250.0]]), half)
    w.tick += 1
    assert pull_up(w, s) == "DIVE"
    w.terrain = Terrain(np.array([[1000.0, 200.0, 1250.0]]), half)
    w.tick += 1
    assert pull_up(w, s) == "PULL UP"


def test_the_roof_stops_shots_only_where_there_is_one():
    start, move = np.array([[10.0, 600.0, 10.0]]), np.array([[0.0, 200.0, 0.0]])
    hit, t, k = Terrain().segment_hits(Arena(ceiling=700.0, roof=True), start, move)
    assert hit[0] and t[0] == pytest.approx(0.5) and k[0] == -1
    assert not Terrain().segment_hits(Arena(ceiling=700.0), start, move)[0][0]


@pytest.mark.parametrize("hangs", [False, True])
def test_a_gun_shoots_away_from_its_mounting(hangs):
    w = empty_world()
    y = w.arena.ceiling - 13.0 if hangs else 13.0
    gun = w.add_ship("GUN", team=-1, pos=np.array([1000.0, y, 1000.0]), kind="gun",
                     R=attitude(0.0, 0.0, np.pi if hangs else 0.0))
    s = w.add_ship("A", pos=np.array([1000.0, 350.0, 1400.0]))
    s.invulnerable = 0.0
    shots = []
    for _ in range(30):
        shots += [e for e in w.step({}, DT) if isinstance(e, LaserFired) and e.ship_id == gun.id]
    assert shots and (shots[0].vel[1] < 0) == hangs
    assert (gun.up_sign < 0) == hangs                 # still mounted the same way after turning


def test_blue_carrier_hangs_and_its_pilots_launch_the_right_way_up():
    w, me, _ = match(player_team=2)
    red, blue = w.capital_of(1), w.capital_of(2)
    top = w.arena.ceiling
    assert red.up_sign == 1 and blue.up_sign == -1
    assert red.pos[1] == pytest.approx(top - blue.pos[1])
    assert all(t.pos[1] < blue.pos[1] for t in w.turrets_of(2))
    assert all(t.pos[1] > red.pos[1] for t in w.turrets_of(1))
    assert me.up_sign == 1 and top - 300 <= me.pos[1] <= top - 160
    before = blue.pos.copy()
    for _ in range(60):
        w.step({}, DT)
    assert blue.pos[1] == before[1] and w.arena.distance(before, blue.pos) == pytest.approx(30, abs=1)


def test_a_hanging_turret_fires_down_at_enemies_and_can_be_hit():
    w, me, _ = match(player_team=1, bots=1)
    blue = w.capital_of(2)
    w.terrain = Terrain()
    for s in w.ships.values():
        s.invulnerable = 0.0
    me.pos = w.arena.wrap(blue.pos + np.array([500.0, -350.0, 0.0]))
    fired = [e for _ in range(30) for e in w.step({}, DT)
             if isinstance(e, LaserFired) and w.ships[e.ship_id].is_turret and w.ships[e.ship_id].team == 2]
    assert fired and all(e.vel[1] < 0 for e in fired)
    tur = w.turrets_of(2)[1]
    hull, health = blue.shields, tur.shields
    path = w.arena.delta(me.pos, tur.pos)
    path /= np.linalg.norm(path)
    w.lasers.add(w.arena.wrap(tur.pos - path * 200), path * 1500.0, me.id, 1, 1.0)
    for _ in range(12):
        w.step({}, DT)
    assert tur.shields < health and blue.shields == hull


def test_bots_level_out_under_the_roof_and_go_under_hanging_structures():
    w = empty_world()
    s = w.add_ship("A", pos=np.array([1000.0, 660.0, 1000.0]), R=attitude(0.0, 0.4))
    assert terrain_safety(w, s, ControlState(pitch=1.0)).pitch < 0
    s.pos, s.R = np.array([1000.0, 420.0, 1000.0]), attitude(0.0, 0.0)
    w.terrain = Terrain(np.array([[1000.0, 540.0, 1300.0]]), np.array([[60.0, 160.0, 60.0]]))
    assert terrain_safety(w, s, ControlState()).pitch == -1.0


def test_the_chase_camera_stays_below_the_roof():
    arena = Arena(ceiling=700.0, roof=True)
    pos, _ = pilot_camera(arena, np.array([0.0, 695.0, 0.0]), attitude(0.0, -0.3), 175.0, 30.0)
    assert pos[1] <= 692.0


def test_a_lan_guest_sees_the_same_cavern():
    setup = get("cavern_carriers").setup({"bots": 2})
    r = Rig(setup)
    try:
        r.world, r.me, r.bots = match(bots=2)
        r.host.attach(r.world, r.bots, setup, r.me.id)
        c = r.join("guest", team=2)
        run(r, 30)
        assert c.world.arena.roof and c.world.arena.ceiling == r.world.arena.ceiling
        assert c.world.terrain.to_wire() == r.world.terrain.to_wire()
        for sid, s in r.world.ships.items():
            assert c.world.ships[sid].up_sign == s.up_sign
        assert np.linalg.norm(c.world.arena.delta(c.own.pos, r.world.ships[c.own_id].pos)) < 60
        assert r.host.describe()["scenario"] == "CAVERN CARRIERS"
    finally:
        r.close()


def test_the_hanging_carriers_end_is_filmed_from_below(isolated_config):
    g = Game(config.load(), seed=3, start=get("cavern_carriers").setup({"bots": 1, "difficulty": "drones"}))
    try:
        g.frame(1 / 60)
        blue = g.world.capital_of(2)
        g.world.damage(blue, 1e6, g.player.id, blue.pos, "missile", g.pending_events)
        for _ in range(3):
            g.frame(1 / 60)
        assert g.state == FINALE
        assert 0 < g.finale.view()[0][1] < blue.pos[1]
    finally:
        pygame.quit()


# ---- walls -----------------------------------------------------------------------
def test_both_caverns_are_walled():
    walled = {s for s in ("dogfight", "team", "carriers", "strike", "cavern", "cavern_carriers")
              if tuning(s).make_arena().walls}
    assert walled == {"cavern", "cavern_carriers"}
    assert not match("cavern")[0].arena.ports


def test_a_walled_arena_does_not_wrap():
    a = Arena(4000.0, ceiling=700.0, roof=True, walls=True)
    here, there = np.array([50.0, 100.0, 50.0]), np.array([3950.0, 100.0, 3950.0])
    assert np.allclose(a.delta(here, there), [3900.0, 0.0, 3900.0])
    assert np.allclose(a.delta(here[None], np.array([there]))[0], [3900.0, 0.0, 3900.0])
    assert np.allclose(a.wrap(np.array([-5.0, 100.0, 4005.0])), [-5.0, 100.0, 4005.0])
    assert a.crossings(np.array([-5.0, 100.0, 4005.0])).tolist() == [0, 0, 0]


@pytest.mark.parametrize("heading, axis, end", [(0.0, 2, 4000.0), (np.pi, 2, 0.0),
                                                (np.pi / 2, 0, 4000.0), (-np.pi / 2, 0, 0.0)])
def test_flying_into_a_wall_bounces_you_back_and_hurts(heading, axis, end):
    w = empty_world()
    pos = np.array([2000.0, 350.0, 2000.0])
    pos[axis] = abs(end - 200.0)
    s = w.add_ship("A", pos=pos, R=attitude(heading, 0.0))
    s.invulnerable = 0.0
    assert pull_up(w, s) == "TURN"
    hits = []
    for _ in range(120):
        hits += [e for e in w.step({s.id: ControlState()}, DT) if isinstance(e, Hit)]
        assert 0.0 <= s.pos[axis] <= 4000.0
    assert [h.kind for h in hits] == ["crash"] and hits[0].damage == pytest.approx(60.0, abs=1)
    assert w.arena.wall_room(s.pos) > 50 and pull_up(w, s) == ""


def test_a_ship_wedged_in_a_corner_gets_out():
    w = empty_world()
    s = w.add_ship("A", pos=np.array([3990.0, 690.0, 3990.0]), R=attitude(np.pi / 4, 0.5))
    for _ in range(180):
        w.step({s.id: ControlState()}, DT)
    assert w.arena.wall_room(s.pos) > 50


def test_walls_stop_shots_and_sight():
    a = Arena(4000.0, ceiling=700.0, roof=True, walls=True)
    starts = np.array([[3950.0, 300.0, 2000.0], [50.0, 300.0, 2000.0], [2000.0, 300.0, 50.0], [50.0, 300.0, 50.0]])
    moves = np.array([[100.0, 0.0, 0.0], [-100.0, 0.0, 0.0], [0.0, 0.0, 40.0], [60.0, 0.0, 60.0]])
    hit, t, k = Terrain().segment_hits(a, starts, moves)
    assert hit.tolist() == [True, True, False, False] and np.allclose(t[:2], 0.5) and (k == -1).all()
    w = empty_world()
    s = w.add_ship("A", pos=np.array([20.0, 350.0, 2000.0]), R=attitude(-np.pi / 2, 0.0))
    far = w.add_ship("B", pos=np.array([3900.0, 350.0, 2000.0]))       # just over the edge, if it wrapped
    far.invulnerable = 0.0
    w.lasers.add(s.pos, np.array([-2600.0, 0.0, 0.0]), s.id, 0)
    w.step({}, DT)
    assert len(w.lasers) == 0 and far.shields == 100


@pytest.mark.parametrize("seed", range(4))
def test_everything_is_laid_out_clear_of_the_walls(seed):
    w, _, _ = match("cavern", seed=seed)
    t = w.terrain
    assert len(t) >= 66                                  # of 70: they still nearly all fit
    for axis in (0, 2):
        assert (t.center[:, axis] - t.half[:, axis] >= 149).all()
        assert (t.center[:, axis] + t.half[:, axis] <= w.arena.size - 149).all()
    for s in [*w.ships.values(), *w.powerups]:
        assert w.arena.wall_room(s.pos) >= 149
    for s in w.fighters():                               # nobody starts out facing a wall close by
        assert w.arena.wall_room(s.pos + s.forward * np.array([1.0, 0.0, 1.0]) * 200) > 100


@pytest.mark.parametrize("x, z, heading", [(3000.0, 2000.0, np.pi / 2), (3000.0, 2000.0, 1.0),
                                           (3200.0, 3200.0, np.pi / 4), (3900.0, 3000.0, 0.05),
                                           (100.0, 800.0, np.pi)])
@pytest.mark.parametrize("throttle", [0.0, 1.0])
def test_bots_turn_before_they_reach_a_wall(x, z, heading, throttle):
    w = empty_world()
    s = w.add_ship("A", pos=np.array([x, 350.0, z]), R=attitude(heading, 0.0))
    s.throttle = throttle
    for _ in range(900):
        w.step({s.id: terrain_safety(w, s, ControlState())}, DT)
        assert w.arena.wall_room(s.pos) > 20
    assert s.deaths == 0


def test_the_chase_camera_stays_inside_the_walls():
    arena = Arena(ceiling=700.0, roof=True, walls=True)
    pos, _ = pilot_camera(arena, np.array([30.0, 300.0, 2000.0]), attitude(np.pi / 2, 0.0), 175.0, 30.0)
    assert pos[0] == pytest.approx(8.0)


def test_the_radar_shows_the_walls_in_reach():
    arena = Arena(4000.0, walls=True)
    assert scope_walls(arena, np.array([2000.0, 300.0, 2000.0]), 0.0, 1800.0) == []
    (a, b), = scope_walls(arena, np.array([3000.0, 300.0, 2000.0]), np.pi / 2, 1800.0)
    assert a[1] == pytest.approx(1000) and b[1] == pytest.approx(1000)       # dead ahead
    assert np.hypot(*a) == pytest.approx(1800) and np.hypot(*b) == pytest.approx(1800)
    assert len(scope_walls(arena, np.array([100.0, 300.0, 100.0]), 0.0, 1800.0)) == 2
    assert scope_walls(Arena(4000.0), np.array([100.0, 300.0, 100.0]), 0.0, 1800.0) == []


def test_a_lan_guest_gets_the_walls():
    setup = get("cavern").setup({"bots": 1})
    r = Rig(setup)
    try:
        r.world, r.me, r.bots = match("cavern", bots=1)
        r.host.attach(r.world, r.bots, setup, r.me.id)
        c = r.join("guest")
        run(r, 30)
        assert c.world.arena.walls and c.world.arena.size == r.world.arena.size
    finally:
        r.close()


@pytest.mark.parametrize("style", list(STYLES))
@pytest.mark.parametrize("station", ["dart", GUN])
def test_every_hud_draws_by_a_wall(style, station):
    g = Game(config.load(), seed=3, start=get("cavern").setup({"bots": 1, "difficulty": "drones", "station": station}))
    try:
        g.hud = make_hud(style, g.hud)
        assert g.player.gunner == (station == GUN)
        if station != GUN:
            g.player.pos, g.player.R = np.array([3800.0, 350.0, 3800.0]), attitude(1.5, 0.0)
            g.player.snap()
        for _ in range(3):
            g.frame(1 / 60)
        if station != GUN:
            assert g.wall_grid.draw(g.screen, g.camera) > 0
    finally:
        pygame.quit()
