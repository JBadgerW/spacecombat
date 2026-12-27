import numpy as np
import pytest

from spacecombat.input.controls import ControlState
from spacecombat.math3d import look_rotation
from spacecombat.sim.arena import Arena
from spacecombat.sim.events import Hit, MissileFired
from spacecombat.sim.weapons import MISSILE, turn_toward
from spacecombat.sim.world import World

LAUNCH = ControlState(missile=True)


def setup(gap=1200.0, start=(1000.0, 300.0, 2000.0), target_dir=(1, 0, 0)):
    w = World(seed=3)
    a = w.add_ship("A", pos=start, R=look_rotation([1, 0, 0]), armed=True)
    b = w.add_ship("B", pos=w.arena.wrap(np.array(start) + [gap, 0, 0]), R=look_rotation(target_dir))
    a.throttle = b.throttle = 0.0
    return w, a, b


def lock_on(w, a, ticks=70):
    for _ in range(ticks):
        w.step({})
    return a.lock_progress


def test_lock_takes_about_a_second():
    w, a, b = setup()
    w.step({})
    assert a.target_id == b.id
    assert 0 < lock_on(w, a, 30) < 1.0
    assert lock_on(w, a, 40) == 1.0


def test_no_launch_without_lock_and_launch_with_lock():
    w, a, b = setup()
    ev = w.step({a.id: LAUNCH})
    assert not any(isinstance(e, MissileFired) for e in ev)
    w.step({})                                   # release the button
    lock_on(w, a)
    ev = w.step({a.id: LAUNCH})
    assert any(isinstance(e, MissileFired) for e in ev)
    assert a.missiles == MISSILE.carried - 1 and len(w.missiles) == 1
    ev = w.step({a.id: LAUNCH})                  # held button: no second launch
    assert len(w.missiles) == 1
    assert b.incoming == 1


def test_lock_lost_when_target_leaves_cone():
    w, a, b = setup()
    lock_on(w, a)
    a.R = look_rotation([-1, 0, 0])              # look away
    w.step({})
    assert a.lock_progress == 0.0


def test_missile_hits_straight_flier_across_the_wrap():
    w, a, b = setup(start=(3500.0, 300.0, 2000.0), gap=1000.0, target_dir=(0, 0, 1))
    lock_on(w, a)
    w.step({a.id: LAUNCH})
    b.throttle = 1.0                              # runs sideways, past the +x face
    hits = []
    for _ in range(60 * 6):
        hits += [e for e in w.step({}) if isinstance(e, Hit) and e.kind == "missile"]
        if hits:
            break
    assert hits and hits[0].target_id == b.id
    assert b.shields == pytest.approx(100 - MISSILE.damage, abs=1)


def chase(seed: int, evade: bool) -> bool:
    """Missile fired at a target 1000 ahead heading in a random (level)
    direction. Evading: full throttle, then a hard turn once it's close. Returns hit?"""
    rng = np.random.default_rng(seed)
    d = rng.normal(size=3)
    d[1] = 0.0
    w, a, b = setup(gap=900.0, target_dir=d / np.linalg.norm(d))
    lock_on(w, a, 62)
    w.step({a.id: LAUNCH})
    if not w.missiles:
        return None
    b.throttle = 1.0 if evade else 0.0
    breaking = False
    for _ in range(60 * 7):
        if evade and w.missiles:
            breaking |= np.linalg.norm(w.arena.delta(w.missiles[0].pos, b.pos)) < 700
        ev = w.step({b.id: ControlState(yaw=1.0 if breaking else 0.0)})
        if any(isinstance(e, Hit) and e.kind == "missile" for e in ev):
            return True
        if not w.missiles:
            return False
    return False


def test_missile_always_catches_a_slow_target_that_does_nothing():
    results = [r for r in (chase(s, evade=False) for s in range(8)) if r is not None]
    assert results and all(results)


def test_fast_early_break_usually_shakes_a_missile():
    results = [r for r in (chase(s, evade=True) for s in range(16)) if r is not None]
    assert len(results) >= 10
    assert sum(results) <= len(results) // 2


def test_only_armed_ships_restock_on_respawn():
    w, a, b = setup()
    assert a.missiles == MISSILE.carried and a.full_rate            # armed, like a bot
    assert b.missiles == 0 and not b.full_rate                      # a player
    a.missiles, b.missiles, b.full_rate, b.rapid = 0, 3, True, 5.0
    w.damage(a, 999, b.id, a.pos, "laser", [])
    w.damage(b, 999, a.id, b.pos, "laser", [])
    w.powerups = []
    for _ in range(60 * 4):
        w.step({})
    assert a.alive and a.missiles == MISSILE.carried and a.full_rate
    assert b.alive and b.missiles == 0 and not b.full_rate and b.rapid == 0


def test_turn_toward_limits_angle():
    out = turn_toward(np.array([1.0, 0, 0]), np.array([0, 1.0, 0]), 0.1)
    assert np.isclose(np.linalg.norm(out), 1.0)
    assert np.isclose(np.arccos(out[0]), 0.1)
    assert np.allclose(turn_toward(np.array([1.0, 0, 0]), np.array([1.0, 0, 0]), 0.1), [1, 0, 0])
    back = turn_toward(np.array([1.0, 0, 0]), np.array([-1.0, 0, 0]), 0.2)
    assert np.isclose(np.arccos(back[0]), 0.2)
