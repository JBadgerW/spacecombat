import numpy as np
import pytest

from spacecombat.sim.arena import Arena

A = Arena(1000.0, ceiling=600.0)


def test_wrap_is_horizontal_only():
    p = A.wrap(np.array([-1.0, 450.0, 2500.0]))
    assert np.allclose(p, [999.0, 450.0, 500.0])        # altitude is left alone


def test_wrap_tiny_negative_folds_to_zero():
    p = A.wrap(np.array([-1e-14, 0.0, 0.0]))
    assert p[0] < A.size


def test_delta_takes_short_way_across_edge_but_not_vertically():
    a = np.array([990.0, 100.0, 5.0])
    b = np.array([10.0, 900.0, 995.0])
    assert np.allclose(A.delta(a, b), [20.0, 800.0, -10.0])
    assert A.distance(a, b) == pytest.approx(np.sqrt(20 ** 2 + 800 ** 2 + 10 ** 2))


def test_delta_is_antisymmetric_and_bounded():
    rng = np.random.default_rng(1)
    a = rng.uniform(0, 1000, (500, 3))
    b = rng.uniform(0, 1000, (500, 3))
    d = A.delta(a, b)
    assert (np.abs(d[:, [0, 2]]) <= A.half).all()
    assert np.allclose(A.wrap(a + d), b)
    assert np.allclose(d, -A.delta(b, a))


def test_delta_broadcasts():
    a = np.zeros((4, 1, 3))
    b = np.full((1, 5, 3), 990.0)
    d = A.delta(a, b)
    assert d.shape == (4, 5, 3)
    assert np.allclose(d[..., 0], -10.0) and np.allclose(d[..., 1], 990.0)


def test_crossings_ignore_altitude():
    assert A.crossings(np.array([1001.0, -0.5, -500.0])).tolist() == [1, 0, -1]


def test_random_points_are_in_the_flying_height():
    rng = np.random.default_rng(2)
    pts = np.array([A.random_point(rng) for _ in range(200)])
    assert (pts[:, 1] > 0).all() and (pts[:, 1] < A.ceiling).all()
    assert ((pts[:, [0, 2]] >= 0) & (pts[:, [0, 2]] < A.size)).all()
