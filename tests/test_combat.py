import numpy as np
import pytest

from spacecombat.input.controls import ControlState
from spacecombat.math3d import look_rotation
from spacecombat.sim.arena import Arena
from spacecombat.sim.events import Hit, Killed, LaserFired, Respawned
from spacecombat.sim.weapons import LASER
from spacecombat.sim.world import RESPAWN_TIME, World

FIRE = ControlState(fire=True)


def duel(arena_size=6000, gap=400.0, start=(100.0, 3000.0, 3000.0)):
    """Shooter at `start` facing +x; target `gap` ahead, facing away."""
    w = World(Arena(arena_size), seed=2)
    east = look_rotation([1, 0, 0])
    a = w.add_ship("A", pos=start, R=east)
    b = w.add_ship("B", pos=w.arena.wrap(np.array(start) + [gap, 0, 0]), R=east)
    a.throttle = b.throttle = 0.0
    return w, a, b


def run(w, ticks, inputs=None):
    events = []
    for _ in range(ticks):
        events += w.step(inputs or {})
    return events


def test_lasers_hit_and_damage():
    w, a, b = duel()
    ev = run(w, 30, {a.id: FIRE})
    assert any(isinstance(e, LaserFired) for e in ev)
    hits = [e for e in ev if isinstance(e, Hit)]
    assert hits and all(h.target_id == b.id and h.attacker_id == a.id for h in hits)
    assert b.shields == pytest.approx(100 - LASER.damage * len(hits))


def test_laser_hits_across_the_wrap():
    # Shooter near the +x face, target just past it on the other side.
    w, a, b = duel(start=(5900.0, 3000.0, 3000.0), gap=300.0)
    assert b.pos[0] < 300                      # target really is on the far side
    ev = run(w, 20, {a.id: FIRE})
    assert any(isinstance(e, Hit) and e.target_id == b.id for e in ev)


def test_fast_bolt_cannot_tunnel_through_a_ship():
    # One tick moves a bolt ~45 units, more than a ship's diameter... make it more.
    w, a, b = duel(gap=200.0)
    w.lasers.add(a.pos + [30, 0, 0], np.array([30000.0, 0, 0]), a.id, 0)
    ev = run(w, 1)
    assert any(isinstance(e, Hit) for e in ev)


def test_kill_score_and_respawn_with_protection():
    w, a, b = duel()
    ev = []
    while not any(isinstance(e, Killed) for e in ev):
        ev = w.step({a.id: FIRE})
        assert w.tick < 600
    kill = next(e for e in ev if isinstance(e, Killed))
    assert kill.victim_id == b.id and kill.killer_id == a.id
    assert a.kills == 1 and b.deaths == 1 and not b.alive
    ev = run(w, int(RESPAWN_TIME * 60) + 1)
    assert any(isinstance(e, Respawned) and e.ship_id == b.id for e in ev)
    assert b.alive and b.shields == b.spec.max_shields and b.invulnerable > 0
    # Spawn protection: damage is ignored.
    w.damage(b, 50, a.id, b.pos, "laser", [])
    assert b.shields == b.spec.max_shields


def test_shields_regenerate_after_delay():
    w, a, b = duel()
    w.damage(b, 40, a.id, b.pos, "laser", [])
    run(w, 60)
    assert b.shields == pytest.approx(60)       # still inside the regen delay
    run(w, 60 * 25)
    assert b.shields == b.spec.max_shields


def test_no_friendly_fire_in_teams():
    w, a, b = duel()
    a.team = b.team = 1
    ev = run(w, 30, {a.id: FIRE})
    assert not any(isinstance(e, Hit) for e in ev)


def test_ramming_damages_both():
    w, a, b = duel(gap=30.0)
    ev = run(w, 1)
    rams = [e for e in ev if isinstance(e, Hit) and e.kind == "ram"]
    assert {h.target_id for h in rams} == {a.id, b.id}


def test_targeting_auto_and_cycle():
    w, a, b = duel()
    c = w.add_ship("C", pos=a.pos + [300, 200, 0], R=a.R)
    w.step({})
    assert a.target_id == b.id                  # nearest the crosshair
    w.step({a.id: ControlState(target_cycle=True)})
    assert a.target_id == c.id
    w.step({a.id: ControlState(target_cycle=True)})   # held: no further change
    assert a.target_id == c.id
    w.step({})
    w.step({a.id: ControlState(target_cycle=True)})
    assert a.target_id == b.id


def test_respawn_point_is_far_from_enemies():
    w = World(Arena(6000), seed=5)
    ships = [w.add_ship(f"s{i}") for i in range(7)]
    others = np.array([s.pos for s in ships])
    d = [float(w.arena.distance(w.spawn_point(), others).min()) for _ in range(20)]
    assert np.median(d) > 1000
