import numpy as np

from spacecombat.match import MatchSetup
from spacecombat.render.grid import ReferenceGrid
from spacecombat.sim.rules import MatchRules


def absolute(grid, cam, reach=1300):
    """Grid piece start points in absolute, wrapped coordinates (rounded)."""
    a, b = grid.segments(np.asarray(cam, float), reach)
    keep = np.linalg.norm((a + b) / 2, axis=1) < reach
    pts = np.mod(np.round(a[keep] + cam, 3), 4000.0)
    return {tuple(p) for p in pts.tolist()}


def test_spacing_divides_the_arena():
    for size in (4000, 3000, 5000, 3700):
        g = ReferenceGrid(size)
        assert abs(size / g.spacing - round(size / g.spacing)) < 1e-9


def test_lines_lie_on_the_lattice_and_dont_crawl():
    g = ReferenceGrid(4000)
    cam = np.array([1234.0, 2100.0, 777.0])
    a, b = g.segments(cam, 1300)
    pts = a + cam
    for axis in range(3):                       # each piece runs along one axis...
        along = np.isclose(b[:, axis] - a[:, axis], g.piece)
        others = [k for k in range(3) if k != axis]
        for k in others:                         # ...on a grid line of the other two
            r = np.mod(pts[along, k], g.spacing)
            assert np.allclose(np.minimum(r, g.spacing - r), 0, atol=1e-6)
    # Moving the camera a little keeps the pieces where they were.
    before = absolute(g, cam)
    after = absolute(g, cam + np.array([30.0, -20.0, 45.0]))
    assert len(before & after) > 0.8 * min(len(before), len(after))


def test_grid_wraps_seamlessly():
    g = ReferenceGrid(4000)
    assert absolute(g, [3990.0, 2000.0, 2000.0]) == absolute(g, [-10.0, 2000.0, 2000.0])


def test_grid_option_reaches_the_game_and_lan(game):
    assert MatchRules.from_dict(MatchRules(grid=True).to_dict()).grid
    game.start_match(MatchSetup(bots=1, grid=True))
    game.frame(1 / 60)
    assert game.grid is not None
    game.start_match(MatchSetup(bots=1))
    assert game.grid is None
