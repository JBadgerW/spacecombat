import numpy as np
import pytest

from spacecombat.input.controls import ControlState
from spacecombat.math3d import IDENTITY, look_rotation, rotate_local
from spacecombat.sim.arena import Arena
from spacecombat.sim.world import DT, World


def is_orthonormal(R):
    return np.allclose(R @ R.T, np.eye(3), atol=1e-9) and np.isclose(np.linalg.det(R), 1.0)


def test_rotation_directions():
    R = rotate_local(IDENTITY, 0.1, 0, 0)
    assert R[2][1] > 0                      # pitch up: nose rises
    R = rotate_local(IDENTITY, 0, 0.1, 0)
    assert R[2][0] > 0                      # yaw right: nose goes right
    R = rotate_local(IDENTITY, 0, 0, 0.1)
    assert R[0][1] < 0                      # roll right: right wing drops


def test_orientation_stays_orthonormal_after_long_flight():
    w = World(Arena(1000), seed=3)
    s = w.add_ship("t")
    ctl = ControlState(pitch=0.7, yaw=-0.4, roll=1.0)
    for _ in range(20_000):
        w.step({s.id: ctl})
    assert is_orthonormal(s.R)


def test_ship_flies_forward_and_wraps_with_sector_count():
    w = World(Arena(1000), seed=0)
    s = w.add_ship("t", pos=[900, 500, 500], R=look_rotation([1, 0, 0]))
    s.throttle = 1.0
    start = s.speed
    for _ in range(60):                      # one second
        w.step({})
    assert ((s.pos >= 0) & (s.pos < 1000)).all()
    expected_x = (900 + start) % 1000
    assert s.pos[0] == pytest.approx(expected_x, abs=1e-6)
    assert s.sector.tolist() == [int((900 + start) // 1000), 0, 0]


def test_throttle_clamps():
    w = World(Arena(1000), seed=0)
    s = w.add_ship("t")
    for _ in range(600):
        w.step({s.id: ControlState(throttle=1)})
    assert s.throttle == 1.0 and s.speed == s.spec.max_speed
    for _ in range(600):
        w.step({s.id: ControlState(throttle=-1)})
    assert s.throttle == 0.0 and s.speed == s.spec.min_speed


def test_merge_controls():
    m = ControlState.merge(ControlState(pitch=0.3, fire=True), ControlState(pitch=-0.8, yaw=0.2))
    assert m.pitch == -0.8 and m.yaw == 0.2 and m.fire
