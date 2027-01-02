"""The HUD styles: each draws in every situation, and switching keeps messages."""
import numpy as np
import pygame
import pytest

from spacecombat import config
from spacecombat.__main__ import Game
from spacecombat.match import MatchSetup
from spacecombat.render.hud import DANGER, HUD_GREEN, WARN, Hud
from spacecombat.render.styles import STYLES, make_hud
from spacecombat.render.visor import Art, VisorHud
from spacecombat.sim.weapons import Missile


@pytest.fixture
def game():
    g = Game(config.load(), seed=3, start=MatchSetup(mode="team", bots=3, difficulty="drones", capitals=True,
                                                     powerups=True, time_limit_min=5))
    yield g
    pygame.quit()


def draw(g, stick=(0.4, -0.2), chase=False):
    poses = {i: (s.pos, s.R) for i, s in g.world.ships.items()}
    g.camera.set_view(g.player.pos, g.player.R)
    g.screen.fill((0, 0, 0))
    g.hud.draw(g.screen, g.world, g.player, g.camera, poses, 60.0, True, ["X"], stick, chase)
    g.hud.draw_match_status(g.screen, g.world, g.player)


def test_visor_is_the_default_and_switching_keeps_messages():
    hud = make_hud(config.DEFAULTS["video"]["hud"])
    assert isinstance(hud, VisorHud) and make_hud("visor", hud) is hud
    hud.toast("HELLO")
    hud.killed_by = "ACE"
    old = make_hud("classic", hud)
    assert type(old) is Hud and old.toasts == hud.toasts and old.killed_by == "ACE"


@pytest.mark.parametrize("style", list(STYLES))
def test_draws_in_every_state(game, style):
    g, p = game, game.player
    g.hud = make_hud(style)
    assert type(g.hud) is STYLES[style]
    enemy = next(s for s in g.world.fighters() if s.team != p.team)
    everyone = [enemy] + [s for s in g.world.ships.values() if s.is_capital or s.is_turret or s.is_gun]
    for target in everyone + [None]:                      # each kind of target, ahead and out of view
        p.target_id = target.id if target else 0
        draw(g)
    p.target_id = enemy.id
    for offset in (300 * p.R[2], -300 * p.R[2], 300 * p.R[0], -300 * p.R[0]):
        enemy.pos = g.world.arena.wrap(p.pos + offset)
        for lock in (0.0, 0.5, 1.0):
            p.lock_progress = lock
            draw(g)
    g.world.missiles.append(Missile(1, enemy.id, enemy.team, p.id, p.pos - 200 * p.R[2], p.R[2].copy(), 500.0))
    p.incoming, p.rapid, p.missiles = 1, 4.0, 2
    draw(g, stick=None, chase=True)
    p.shields, p.heat, p.overheated, p.overheats = 10.0, 0.9, True, 1
    draw(g)
    g.world.capital_of(1).alive = False
    p.alive, g.hud.killed_by = False, "ACE"
    draw(g)


@pytest.mark.parametrize("style", list(STYLES))
def test_free_for_all_with_and_without_rivals(style):
    for bots in (0, 2):
        g = Game(config.load(), seed=3, start=MatchSetup(bots=bots, difficulty="drones", score_limit=0))
        g.hud = make_hud(style)
        try:
            draw(g)
        finally:
            pygame.quit()


def test_frame_turns_red_when_shields_are_critical(game):
    a = Art(game.screen.get_size()).mid(-248, -140)       # on the frame's left edge
    spot = (round(a[0]), round(a[1]))
    game.player.incoming = 0
    for shields, color in ((100.0, HUD_GREEN), (20.0, DANGER)):
        game.player.shields = shields
        draw(game)
        near = pygame.surfarray.array3d(game.screen)[spot[0] - 2:spot[0] + 3, spot[1]]
        assert np.abs(near.astype(int) - color).sum(axis=1).min() < 60


@pytest.mark.parametrize("size", [(1024, 576), (1280, 720), (1920, 1080), (800, 900), (2560, 1080)])
def test_fixed_parts_fit_the_window(size):
    pygame.init()
    A = Art(size)
    tiles = [A.top, A.ring, A.ladder, A.rail, A.you, A.card, A.scope, A.arc, *A.frame[False], *A.shades]
    for img, (x, y) in tiles:
        assert x >= 0 and y >= 0 and x + img.get_width() <= size[0] + 2 and y + img.get_height() <= size[1] + 2
    pygame.quit()


def test_radar_stays_inside_the_console():
    from spacecombat.render.visor import RADAR_R, RADAR_Y
    assert RADAR_Y - RADAR_R > -164 and RADAR_Y + RADAR_R < 0


def test_heat_arc_fills_and_turns_red(game):
    """The middle of the heat arc is dark when the guns are cool and lit when they're hot."""
    from spacecombat.render.visor import ARC_R, ARC_X, heat_angle, polar
    A = Art(game.screen.get_size())
    x, y = polar(*A.mid(ARC_X, 0), (ARC_R - 6) * A.u, heat_angle(0.45))
    seen = []
    for heat, hot in ((0.0, False), (0.6, False), (0.6, True)):
        game.player.heat, game.player.overheated, game.player.overheats = heat, hot, int(hot)
        draw(game)
        seen.append(game.screen.get_at((round(x), round(y)))[:3])
    assert max(seen[0]) < 100
    assert seen[1] == WARN and seen[2] == DANGER


def lit(g):
    """The picture, with the HUD alone on black."""
    draw(g)
    return pygame.surfarray.array3d(g.screen).astype(int)


@pytest.mark.parametrize("style", list(STYLES))
def test_every_style_shows_the_hull_if_the_ship_has_one(game, style):
    g, p = game, game.player
    g.hud = make_hud(style)
    p.invulnerable = 0.0
    full = lit(g)
    p.hull = 10.0
    assert (lit(g) != full).any()                         # damage shows
    p.craft = "gnat"
    g.world.fit(p)
    assert p.max_hull == 0
    bare = lit(g)
    p.hull = 0.0
    assert (lit(g) == bare).all()                         # nothing to show


@pytest.mark.parametrize("style", ["eagle", "deck"])
def test_the_console_covers_a_target_behind_it(game, style):
    g, p = game, game.player
    g.hud = make_hud(style)
    w, h = g.screen.get_size()
    enemy = next(s for s in g.world.fighters() if s.team != p.team)
    p.target_id = enemy.id
    at = (w // 2 + int(0.085 * w), int(0.97 * h))         # beside the radar
    c = np.array([(at[0] - w / 2) / g.camera.focal, -(at[1] - h / 2) / g.camera.focal, 1.0]) * 400.0
    enemy.pos = g.world.arena.wrap(p.pos + c @ p.R)
    near = lit(g)[at[0] - 8:at[0] + 9, at[1] - 8:at[1] + 9]
    assert near.sum() == 0


@pytest.mark.parametrize("size", [(1024, 768), (1720, 720), (2560, 1440)])
@pytest.mark.parametrize("style", list(STYLES))
def test_any_window_shape(game, style, size):
    game.screen = pygame.Surface(size)
    game.camera.resize(*size)
    game.hud = make_hud(style)
    draw(game)


def test_options_offer_every_style_and_explain_it(game):
    from spacecombat.render.styles import HINTS
    from spacecombat.ui.menus import OptionsMenu
    assert set(HINTS) == set(STYLES)
    menu = OptionsMenu(game)
    menu.build()
    item = next(i for i in menu.items if i.label == "HUD STYLE")
    seen = set()
    for _ in STYLES:
        item.on_adjust(1)
        assert type(game.hud) is STYLES[game.cfg["video"]["hud"]] and item.hint() == HINTS[game.cfg["video"]["hud"]]
        seen.add(game.cfg["video"]["hud"])
    assert seen == set(STYLES)
