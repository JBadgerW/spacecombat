import numpy as np
import pygame

from spacecombat.render import vecfont
from spacecombat.render.hud import Hud
from spacecombat.render.visor import VisorHud
from spacecombat.render.glow import Glow
from spacecombat.render.vecfont import STROKES, Font, glyph_bounds_ok


def test_glyphs_cover_the_text_the_game_uses():
    assert glyph_bounds_ok()
    needed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,:;-+/!?()[]%<>='\"_*#|^&")
    assert needed <= set(STROKES)


def test_font_renders_in_both_styles(headless):
    f = Font(20)
    try:
        for style in ("vector", "classic"):
            vecfont.set_style(style)
            img = f.render("KILLS 3  shields 76%", True, (80, 255, 120))
            assert img.get_width() > 100 and img.get_height() > 10
            assert pygame.surfarray.array_alpha(img).max() > 200 if style == "vector" else True
    finally:
        vecfont.set_style("vector")


def test_glow_stays_on_the_lines(headless):
    """The halo is centred on what made it, everywhere on screen."""
    for size in ((1280, 720), (1920, 1080)):
        for cx, cy in ((40, 40), (size[0] // 2, size[1] // 2), (size[0] - 40, size[1] - 40)):
            s = pygame.Surface(size)
            pygame.draw.rect(s, (255, 255, 255), (cx - 2, cy - 2, 4, 4))
            before = pygame.surfarray.array_red(s).astype(float)
            Glow("high").apply(s)
            d = np.clip(pygame.surfarray.array_red(s).astype(float) - before, 0, None)
            assert d.sum() > 0
            xs, ys = np.indices(d.shape)
            assert abs((d * xs).sum() / d.sum() - (cx - 0.5)) < 1.0
            assert abs((d * ys).sum() / d.sum() - (cy - 0.5)) < 1.0


def test_glow_off_changes_nothing(headless):
    s = pygame.Surface((320, 200))
    pygame.draw.line(s, (0, 255, 0), (10, 10), (300, 150))
    before = pygame.image.tobytes(s, "RGB")
    Glow("off").apply(s)
    assert pygame.image.tobytes(s, "RGB") == before


def test_options_menu_applies_and_saves(game):
    from spacecombat import config
    from spacecombat.ui.menus import OptionsMenu
    m = OptionsMenu(game)
    game.menus.push(m)
    labels = [it.label for it in m.items]
    def adjust(label, d=1):
        m.selected = labels.index(label)
        m.act("right" if d > 0 else "left")
    adjust("PHOSPHOR GLOW")
    assert game.glow.level == game.cfg["video"]["glow"] != "off"
    adjust("HUD STYLE")
    assert type(game.hud) is Hud
    adjust("LETTERING")
    assert vecfont.STYLE == "classic"
    adjust("FIELD OF VIEW")
    assert game.camera.fov_deg == 80
    adjust("WINDOW SIZE")
    assert game.screen.get_size() == (game.cfg["video"]["width"], game.cfg["video"]["height"])
    assert config.load()["video"]["text"] == "classic"
    m.selected = labels.index("RESET OPTIONS")
    m.act("select")
    assert vecfont.STYLE == "vector" and game.glow.level == "off" and game.camera.fov_deg == 75
    assert isinstance(game.hud, VisorHud)


def test_cockpit_panel_layout():
    from spacecombat.render.cockpit import PanelLayout
    for w, h in ((1024, 576), (1280, 720), (1920, 1080), (2560, 1440)):
        L = PanelLayout(w, h)
        assert L.top == int(h * 0.75)
        r = L.radar_r
        cx, cy = L.radar                                   # both instruments sit inside the hood
        assert L.top < cy - r - 18 and cy + r + 6 < h
        assert L.hood_l < cx - r and cx + r < L.readouts.left
        assert L.top < L.readouts.top and L.readouts.bottom < h and L.readouts.right < L.hood_r


def test_panel_only_in_cockpit_view(game):
    from spacecombat.match import MatchSetup
    game.cfg["video"]["hud"] = "classic"
    game.video_changed()
    game.start_match(MatchSetup(bots=2))
    game.frame(1 / 60)
    assert game.hud.panel_top == int(game.screen.get_height() * 0.75)
    game.chase_view = True
    game.frame(1 / 60)
    assert game.hud.panel_top is None
