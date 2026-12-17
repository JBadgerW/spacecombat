import numpy as np

from spacecombat.render.camera import Camera, clip_segments


def test_point_ahead_projects_to_center():
    c = Camera(800, 600)
    s = c.project(np.array([[0.0, 0.0, 100.0]]))
    assert np.allclose(s, [[400, 300]])


def test_up_is_up_on_screen():
    c = Camera(800, 600)
    s = c.project(np.array([[10.0, 10.0, 100.0]]))
    assert s[0, 0] > 400 and s[0, 1] < 300


def test_clip_segments():
    a = np.array([[0, 0, -10.0], [0, 0, -5.0], [0, 0, 5.0]])
    b = np.array([[0, 0, 10.0], [0, 0, -1.0], [0, 0, 8.0]])
    ca, cb, keep = clip_segments(a, b, near=1.0)
    assert keep.tolist() == [True, False, True]
    assert np.isclose(ca[0, 2], 1.0) and np.isclose(cb[0, 2], 10.0)
    assert np.allclose(ca[1], a[2])
