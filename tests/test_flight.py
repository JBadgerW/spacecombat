import math

import numpy as np
import pytest

from spacecombat.input.controls import ControlState
from spacecombat.math3d import IDENTITY, attitude, bank_of, heading_climb, rotate_local
from spacecombat.sim.arena import Arena
from spacecombat.sim.world import DT, World


def is_orthonormal(R):
    return np.allclose(R @ R.T, np.eye(3), atol=1e-9) and np.isclose(np.linalg.det(R), 1.0)


def fly(w, s, ctl, seconds):
    for _ in range(int(seconds / DT)):
        w.step({s.id: ctl})


def test_rotation_directions():
    R = rotate_local(IDENTITY, 0.1, 0, 0)
    assert R[2][1] > 0                      # pitch up: nose rises
    R = rotate_local(IDENTITY, 0, 0.1, 0)
    assert R[2][0] > 0                      # yaw right: nose goes right
    R = rotate_local(IDENTITY, 0, 0, 0.1)
    assert R[0][1] < 0                      # roll right: right wing drops


def test_attitude_round_trips():
    for h, c, b in ((0.0, 0.0, 0.0), (0.3, 0.2, 0.5), (2.5, -0.5, -0.8), (-3.0, 0.1, 0.0)):
        R = attitude(h, c, b)
        assert is_orthonormal(R)
        assert np.allclose(np.cross(R[0], R[1]), R[2])
        assert heading_climb(R[2]) == pytest.approx((h, c))
        assert bank_of(R) == pytest.approx(b)
    R = attitude(0.0, 0.0, 0.4)
    assert R[0][1] < 0                      # bank right: right wing down


def test_orientation_stays_orthonormal_after_long_flight():
    w = World(Arena(1000), seed=3)
    s = w.add_ship("t", pos=[500, 300, 500])
    fly(w, s, ControlState(pitch=0.7, yaw=-0.4, roll=1.0), 120)
    assert is_orthonormal(s.R)


def test_ship_flies_forward_and_wraps_with_sector_count():
    w = World(Arena(1000), seed=0)
    s = w.add_ship("t", pos=[900, 300, 500], R=attitude(math.pi / 2, 0.0))
    s.throttle = 1.0
    start = s.speed
    fly(w, s, ControlState(), 1.0)
    assert ((s.pos[[0, 2]] >= 0) & (s.pos[[0, 2]] < 1000)).all()
    assert s.pos[0] == pytest.approx((900 + start) % 1000, abs=1e-6)
    assert s.pos[1] == pytest.approx(300)
    assert s.sector.tolist() == [int((900 + start) // 1000), 0, 0]


def test_stick_sets_climb_angle_and_levels_off_when_released():
    w = World(seed=0)
    s = w.add_ship("t", pos=[500, 200, 500], R=attitude(0.0, 0.0))
    fly(w, s, ControlState(pitch=1.0), 1.5)
    assert heading_climb(s.forward)[1] == pytest.approx(s.spec.max_climb, abs=0.02)
    fly(w, s, ControlState(pitch=-1.0), 2.0)
    assert heading_climb(s.forward)[1] == pytest.approx(-s.spec.max_climb, abs=0.02)
    s.pos[1] = 400.0
    fly(w, s, ControlState(), 2.0)
    assert abs(heading_climb(s.forward)[1]) < 0.02


def test_turning_banks_and_never_rolls_over():
    w = World(seed=0)
    s = w.add_ship("t", pos=[500, 300, 500], R=attitude(0.0, 0.0))
    start = heading_climb(s.forward)[0]
    fly(w, s, ControlState(yaw=1.0), 1.0)
    assert heading_climb(s.forward)[0] > start + 0.8         # turned right ...
    assert bank_of(s.R) == pytest.approx(s.spec.max_bank, abs=0.05)   # ... banked right
    fly(w, s, ControlState(roll=-1.0), 1.0)                   # roll input turns too
    assert bank_of(s.R) == pytest.approx(-s.spec.max_bank, abs=0.05)
    fly(w, s, ControlState(roll=1.0, pitch=1.0), 20.0)
    assert s.R[1][1] > 0.3                                    # always right way up


def test_ceiling_noses_the_ship_over():
    w = World(seed=0)
    s = w.add_ship("t", pos=[500, 300, 500], R=attitude(0.0, 0.0))
    s.throttle = 1.0
    top = 0.0
    for _ in range(int(10 / DT)):
        w.step({s.id: ControlState(pitch=1.0)})
        top = max(top, s.pos[1])
    assert top <= w.arena.ceiling + 1e-6
    assert s.pos[1] > w.arena.ceiling - 30
    assert abs(heading_climb(s.forward)[1]) < 0.05            # flying level at the top


def test_throttle_clamps():
    w = World(seed=0)
    s = w.add_ship("t", pos=[500, 300, 500])
    fly(w, s, ControlState(throttle=1), 10)
    assert s.throttle == 1.0 and s.speed == s.spec.max_speed
    fly(w, s, ControlState(throttle=-1), 10)
    assert s.throttle == 0.0 and s.speed == s.spec.min_speed


def test_merge_controls():
    m = ControlState.merge(ControlState(pitch=0.3, fire=True), ControlState(pitch=-0.8, yaw=0.2))
    assert m.pitch == -0.8 and m.yaw == 0.2 and m.fire
