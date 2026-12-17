import numpy as np

from spacecombat.input.controls import ControlState
from spacecombat.match import MatchSetup, build_match
from spacecombat.math3d import look_rotation
from spacecombat.net import protocol as P
from spacecombat.sim import events as ev
from spacecombat.sim.asteroids import AsteroidField, segments_vs_spheres
from spacecombat.sim.arena import Arena
from spacecombat.sim.rules import MatchRules
from spacecombat.sim.weapons import Missile
from spacecombat.sim.world import DT, World


def one_rock_world(radius=100.0):
    """A world with a single still rock in the middle."""
    w = World(seed=1, rules=MatchRules(score_limit=0, asteroids=True))
    c = np.full(3, w.arena.size / 2)
    w.asteroids = AsteroidField([c], [np.zeros(3)], [radius], [[0, 0, 1.0]], [0.0], [7])
    return w, c


def place(w, name, pos, facing):
    s = w.add_ship(name, pos=w.arena.wrap(pos), R=look_rotation(facing))
    s.invulnerable = 0
    return s


def test_segments_vs_spheres_finds_the_first_rock():
    a = Arena(1000)
    starts = np.array([[100.0, 500, 500], [100.0, 100, 100]])
    moves = np.array([[800.0, 0, 0], [800.0, 0, 0]])
    centers = np.array([[700.0, 500, 500], [400.0, 500, 500]])
    hit, t, which = segments_vs_spheres(a, starts, moves, centers, np.array([50.0, 50.0]))
    assert hit[0] and which[0] == 1 and abs(t[0] - 250 / 800) < 1e-6
    assert not hit[1]


def test_field_generation_keeps_rocks_apart_and_out_of_carrier_lanes():
    w = World(seed=3, rules=MatchRules("team", score_limit=0, capitals=True, asteroids=True))
    w.add_capital(1), w.add_capital(2)
    w.setup_asteroids()
    f = w.asteroids
    assert len(f) >= 25
    c = f.p0
    for i in range(len(f)):
        d = w.arena.distance(c[i], np.delete(c, i, axis=0))
        assert (d > f.radius[i] + np.delete(f.radius, i)).all()
    assert np.allclose(f.vel[:, :2], 0)              # drift along the lanes only
    L = w.arena.size
    for x, y in ((0.25 * L, 0.5 * L), (0.75 * L, 0.5 * L)):
        dx = (c[:, 0] - x + L / 2) % L - L / 2
        dy = (c[:, 1] - y + L / 2) % L - L / 2
        assert (np.hypot(dx, dy) > f.radius + w.tuning.asteroid.lane_clearance - 1e-6).all()


def test_lasers_stop_on_rocks():
    w, c = one_rock_world()
    shooter = place(w, "A", c - np.array([400.0, 0, 0]), np.array([1.0, 0, 0]))
    target = place(w, "B", c + np.array([300.0, 0, 0]), np.array([0, 1.0, 0]))
    out = []
    for _ in range(40):
        out += w.step({shooter.id: ControlState(fire=True, throttle_set=0.0)}, DT)
        shooter.pos = w.arena.wrap(c - np.array([400.0, 0, 0]))    # hold position
        target.pos = w.arena.wrap(c + np.array([300.0, 0, 0]))
    assert any(isinstance(e, ev.Impact) for e in out)
    assert not any(isinstance(e, ev.Hit) and e.target_id == target.id for e in out)


def test_crashing_into_a_rock_bounces_and_hurts():
    w, c = one_rock_world()
    me = place(w, "ME", c - np.array([160.0, 0, 0]), np.array([1.0, 0, 0]))
    hits = []
    for _ in range(60):
        hits += [e for e in w.step({}, DT) if isinstance(e, ev.Hit)]
    assert hits and hits[0].kind == "asteroid" and hits[0].damage == w.tuning.asteroid.crash_damage
    assert me.forward[0] < 0                          # turned back the way it came
    assert w.arena.distance(me.pos, c) >= 100 + me.spec.radius


def test_rocks_break_locks_and_stop_missiles():
    w, c = one_rock_world()
    me = place(w, "ME", c - np.array([500.0, 0, 0]), np.array([1.0, 0, 0]))
    foe = place(w, "FOE", c + np.array([500.0, 0, 0]), np.array([1.0, 0, 0]))
    me.target_id = foe.id
    for _ in range(90):
        w.step({}, DT)
        me.pos = w.arena.wrap(c - np.array([500.0, 0, 0]))
        foe.pos = w.arena.wrap(c + np.array([500.0, 0, 0]))
    assert me.lock_progress == 0.0
    assert not w.line_clear(me.pos, foe.pos)
    w.missiles.append(Missile(1, me.id, 0, foe.id, w.arena.wrap(c - np.array([300.0, 0, 0])),
                              np.array([1.0, 0, 0]), 600.0, 1.0))
    gone = []
    for _ in range(30):
        gone += [e for e in w.step({}, DT) if isinstance(e, ev.MissileGone)]
    assert gone and not w.missiles and foe.shields == foe.spec.max_shields


def test_nobody_spawns_inside_a_rock_and_bots_avoid_them():
    w, me, bots = build_match(MatchSetup(bots=7, score_limit=0, asteroids=True, powerups=True), "ME", seed=6)
    centers, radii = w.rocks()
    for s in w.ships.values():
        assert (w.arena.distance(s.pos, centers) > radii + s.spec.radius).all()
    for pu in w.powerups:
        assert (w.arena.distance(pu.pos, centers) > radii).all()
    bumps = 0
    for _ in range(int(60 / DT)):
        bumps += sum(isinstance(e, ev.Hit) and e.kind == "asteroid"
                     for e in w.step({b.ship_id: b.think(w, DT) for b in bots}, DT))
    assert bumps <= 2


def test_field_on_the_wire_matches_the_host():
    w, me, bots = build_match(MatchSetup(bots=1, asteroids=True), "ME", seed=2)
    f = w.asteroids
    back = AsteroidField.from_wire(P.decode(P.encode(P.WELCOME, {"a": f.to_wire()}))[1]["a"])
    for t in (0.0, 37.5):
        assert np.allclose(back.positions(t, w.arena), f.positions(t, w.arena), atol=0.1)
        assert np.allclose(back.rotation(3, t), f.rotation(3, t), atol=1e-3)
    e = P.event_from_wire(P.event_to_wire(ev.Impact(np.array([1.0, 2, 3]))))
    assert isinstance(e, ev.Impact)


def test_lan_client_gets_the_field():
    import time

    from spacecombat.net.client import ClientSession
    from spacecombat.net.host import HostSession
    setup = MatchSetup(bots=2, score_limit=0, asteroids=True)
    world, me, bots = build_match(setup, "HOSTY", seed=2)
    host = HostSession("HOSTY", port=0, discovery_port=0, bind="127.0.0.1")
    client = ClientSession(("127.0.0.1", host.port), "guest")
    try:
        host.attach(world, bots, setup, me.id)
        for _ in range(100):
            client.poll()
            host.poll()
            if client.status == "connected":
                break
            time.sleep(0.002)
        cw = client.world
        assert cw.rules.asteroids and len(cw.asteroids) == len(world.asteroids)
        assert np.allclose(cw.asteroids.positions(12.0, cw.arena),
                           world.asteroids.positions(12.0, world.arena), atol=0.1)
    finally:
        client.close()
        host.close()
