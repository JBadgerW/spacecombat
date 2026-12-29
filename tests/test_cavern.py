"""Arenas with a solid roof: hanging structures and guns, and a carrier upside down."""
import numpy as np
import pygame
import pytest
from test_net import Rig, run

from spacecombat import config
from spacecombat.__main__ import FINALE, Game
from spacecombat.ai.bot import terrain_safety
from spacecombat.input.controls import ControlState
from spacecombat.match import build_match
from spacecombat.math3d import attitude, heading_climb
from spacecombat.render.hud import pull_up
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
