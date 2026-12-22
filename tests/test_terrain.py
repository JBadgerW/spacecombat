import numpy as np
import pytest

from spacecombat.input.controls import ControlState
from spacecombat.match import MatchSetup, build_match
from spacecombat.math3d import attitude, heading_climb
from spacecombat.sim.arena import Arena
from spacecombat.sim.events import Hit, Impact, Killed, LaserFired, Respawned
from spacecombat.sim.terrain import GUN_TEAM, Terrain, TerrainSpec
from spacecombat.sim.world import DT, World

A = Arena(4000.0)


def one_box(x=1000.0, z=1000.0, half=(50.0, 100.0, 50.0)):
    """A single 200-tall structure."""
    return Terrain(np.array([[x, half[1], z]]), np.array([half]), np.array([0]))


def step_for(w, seconds, inputs=None):
    ev = []
    for _ in range(int(seconds / DT)):
        ev += w.step(inputs or {})
    return ev


# ---- geometry ------------------------------------------------------------------
def test_layout_keeps_its_gaps_and_leaves_bases_clear():
    spec = TerrainSpec()
    t = Terrain.generate(np.random.default_rng(1), A, spec, keep_out=[(1000.0, 2000.0, 480.0)])
    assert len(t) > 30
    assert (t.center[:, 1] == pytest.approx(t.half[:, 1]))          # standing on the ground
    for i in range(len(t)):
        d = np.abs(A.delta(t.center, t.center[i]))
        room = d - t.half - t.half[i]
        others = np.arange(len(t)) != i
        assert ((room[others, 0] > spec.gap - 1e-6) | (room[others, 2] > spec.gap - 1e-6)).all()
        near = A.delta(t.center[i], np.array([1000.0, t.center[i, 1], 2000.0]))
        assert np.hypot(max(0, abs(near[0]) - t.half[i, 0]), max(0, abs(near[2]) - t.half[i, 2])) >= 480


def test_segments_hit_boxes_and_the_ground():
    t = one_box()
    starts = np.array([[800.0, 50.0, 1000.0],      # flies into the box's side
                       [800.0, 250.0, 1000.0],     # passes over the top
                       [800.0, 50.0, 1000.0],      # dives into the ground first
                       [3990.0, 50.0, 1000.0]])    # comes at it across the wrap ... and misses short
    moves = np.array([[400.0, 0.0, 0.0], [400.0, 0.0, 0.0], [100.0, -100.0, 0.0], [500.0, 0.0, 0.0]])
    hit, tt, idx = t.segment_hits(A, starts, moves)
    assert hit.tolist() == [True, False, True, False]
    assert tt[0] == pytest.approx(150 / 400) and idx[0] == 0
    assert tt[2] == pytest.approx(0.5) and idx[2] == -1
    far = t.segment_hits(A, np.array([[3990.0, 50.0, 1000.0]]), np.array([[1100.0, 0.0, 0.0]]))
    assert far[0][0] and far[1][0] == pytest.approx(960 / 1100)       # across the edge
    assert t.line_clear(A, np.array([800.0, 250.0, 1000.0]), np.array([1200.0, 250.0, 1000.0]))
    assert not t.line_clear(A, np.array([800.0, 50.0, 1000.0]), np.array([1200.0, 50.0, 1000.0]))


def test_push_out_finds_the_nearest_face():
    t = one_box()
    k, n, depth = t.push_out(A, np.array([945.0, 80.0, 1000.0]), 20.0)    # just touching the -x face
    assert k == 0 and np.allclose(n, [-1, 0, 0]) and depth == pytest.approx(15.0)
    _, n, _ = t.push_out(A, np.array([1000.0, 195.0, 1010.0]), 20.0)       # inside, near the roof
    assert np.allclose(n, [0, 1, 0])
    assert t.push_out(A, np.array([900.0, 80.0, 1000.0]), 20.0) is None


def test_terrain_goes_over_the_wire():
    t = Terrain.generate(np.random.default_rng(3), A, TerrainSpec())
    back = Terrain.from_wire(t.to_wire())
    assert np.allclose(back.center, t.center, atol=0.06) and np.allclose(back.half, t.half, atol=0.06)
    assert (back.kind == t.kind).all()
    assert len(Terrain.from_wire([])) == 0


# ---- crashing ----------------------------------------------------------------------
def test_hitting_the_ground_hurts_and_bounces_you_up():
    w = World(seed=1)
    s = w.add_ship("s", pos=[500, 30, 500], R=attitude(0.0, -0.6))
    s.throttle = 1.0
    ev = step_for(w, 0.5, {s.id: ControlState(pitch=-1.0)})
    crashes = [e for e in ev if isinstance(e, Hit) and e.kind == "crash"]
    assert len(crashes) == 1
    assert 15 < crashes[0].damage < 60
    assert s.pos[1] > 0 and heading_climb(s.forward)[1] > 0


def test_a_scrape_costs_less_than_a_dive():
    def crash_damage(climb):
        w = World(seed=1)
        s = w.add_ship("s", pos=[500, 11, 500], R=attitude(0.0, climb))
        ev = step_for(w, 0.2, {s.id: ControlState(pitch=climb / s.spec.max_climb)})
        return sum(e.damage for e in ev if isinstance(e, Hit) and e.kind == "crash")
    assert 0 < crash_damage(-0.05) < crash_damage(-0.6)


def test_flying_into_a_structure_bounces_and_repeated_crashes_kill():
    w = World(seed=1)
    w.terrain = one_box()
    s = w.add_ship("s", pos=[800, 80, 1000], R=attitude(np.pi / 2, 0.0))     # heading +x, at it
    s.invulnerable = 0
    ev = step_for(w, 1.5)
    hits = [e for e in ev if isinstance(e, Hit) and e.kind == "crash"]
    assert hits and hits[0].damage > 45                     # head on
    assert heading_climb(s.forward)[0] < 0                  # bounced back the way it came
    assert w.terrain.clear(w.arena, s.pos, 1.0)
    for _ in range(3):
        s.pos, s.R = np.array([800.0, 80.0, 1000.0]), attitude(np.pi / 2, 0.0)
        ev += step_for(w, 1.5)
    kills = [e for e in ev if isinstance(e, Killed)]
    assert kills and kills[0].kind == "crash" and kills[0].killer_id == 0


def test_lasers_stop_on_structures_and_the_ground():
    w = World(seed=1)
    w.terrain = one_box()
    a = w.add_ship("a", pos=[700, 80, 1000], R=attitude(np.pi / 2, 0.0))
    b = w.add_ship("b", pos=[1300, 80, 1000], R=attitude(np.pi / 2, 0.0))
    a.throttle = b.throttle = 0.0
    ev = step_for(w, 0.6, {a.id: ControlState(fire=True)})
    assert any(isinstance(e, Impact) for e in ev)
    assert not any(isinstance(e, Hit) and e.target_id == b.id for e in ev)
    w.lasers.add(np.array([200.0, 50.0, 200.0]), np.array([1000.0, -1000.0, 0.0]), a.id, 0)
    ev = step_for(w, 0.1)
    assert any(isinstance(e, Impact) and e.pos[1] == pytest.approx(0, abs=1e-6) for e in ev)


# ---- ground guns ---------------------------------------------------------------------
def gun_range_world():
    w = World(seed=2)
    gun = w.add_ship("GUN", team=GUN_TEAM, color=6, pos=[1000, 13, 1000], kind="gun")
    return w, gun


def pinned(w, ships, seconds):
    """Run with these ships held still where they are."""
    spots = [s.pos.copy() for s in ships]
    ev = []
    for _ in range(int(seconds / DT)):
        for s, p in zip(ships, spots):
            s.pos = p.copy()
        ev += w.step({})
    return ev


def test_guns_shoot_pilots_in_range_but_not_each_other():
    w, gun = gun_range_world()
    other = w.add_ship("GUN2", team=GUN_TEAM, color=6, pos=[1200, 13, 1000], kind="gun")
    far = w.add_ship("far", pos=[2500, 200, 1000])
    ev = pinned(w, [far], 3)
    assert not any(isinstance(e, LaserFired) for e in ev)            # nobody in range
    assert not w.is_enemy(gun, other) and w.is_enemy(gun, far) and w.is_enemy(far, gun)
    near = w.add_ship("near", pos=[1500, 200, 1000])
    near.invulnerable = 0
    ev = pinned(w, [far, near], 3)
    shots = [e for e in ev if isinstance(e, LaserFired) and e.ship_id == gun.id]
    assert shots
    to_near = w.arena.delta(gun.pos, near.pos)
    assert all(float(e.vel @ to_near) > 0 for e in shots)


def test_guns_cant_see_through_structures():
    w, gun = gun_range_world()
    w.terrain = one_box(x=1200.0)
    hidden = w.add_ship("hidden", pos=[1500, 60, 1000])
    hidden.invulnerable = 0
    hidden.throttle = 0.0
    ev = pinned(w, [hidden], 2)
    assert not any(isinstance(e, LaserFired) and e.ship_id == gun.id for e in ev)


def test_destroying_a_gun_scores_and_it_is_rebuilt():
    w, gun = gun_range_world()
    pilot = w.add_ship("pilot", pos=[3000, 300, 3000])
    w.damage(gun, 999, pilot.id, gun.pos, "laser", [])
    assert not gun.alive and pilot.kills == 1
    assert gun not in w.fighters()
    home = gun.pos.copy()
    ev = step_for(w, w.tuning.guns.rebuild + 0.5)
    assert gun.alive and any(isinstance(e, Respawned) and e.ship_id == gun.id for e in ev)
    assert np.allclose(gun.pos, home)


def test_a_match_has_a_base_with_guns_on_roofs_and_ground():
    w, p, bots = build_match(MatchSetup(bots=3), "ME", seed=4)
    guns = w.guns()
    assert len(w.terrain) > 30 and len(guns) == w.tuning.guns.count
    assert any(g.pos[1] > 30 for g in guns) and any(g.pos[1] < 20 for g in guns)
    assert all(g.team == GUN_TEAM for g in guns)
    for s in w.fighters():
        assert w.terrain.clear(w.arena, s.pos, s.spec.radius)
        assert 0 < s.pos[1] < w.arena.ceiling
