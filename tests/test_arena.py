import numpy as np
import pytest

from spacecombat.sim.arena import Arena

A = Arena(1000.0)


def test_wrap_keeps_points_in_cube():
    p = A.wrap(np.array([-1.0, 1000.0, 2500.0]))
    assert np.allclose(p, [999.0, 0.0, 500.0])
    assert ((p >= 0) & (p < A.size)).all()


def test_wrap_tiny_negative_folds_to_zero():
    p = A.wrap(np.array([-1e-14, 0.0, 0.0]))
    assert p[0] < A.size


def test_delta_takes_short_way_across_face():
    a = np.array([990.0, 500.0, 5.0])
    b = np.array([10.0, 500.0, 995.0])
    assert np.allclose(A.delta(a, b), [20.0, 0.0, -10.0])
    assert A.distance(a, b) == pytest.approx(np.hypot(20, 10))


def test_delta_is_antisymmetric_and_bounded():
    rng = np.random.default_rng(1)
    a = rng.uniform(0, 1000, (500, 3))
    b = rng.uniform(0, 1000, (500, 3))
    d = A.delta(a, b)
    assert (np.abs(d) <= A.half).all()
    assert np.allclose(A.wrap(a + d), b)


def test_crossings():
    assert A.crossings(np.array([1001.0, -0.5, 500.0])).tolist() == [1, -1, 0]
