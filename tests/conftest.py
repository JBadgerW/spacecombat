import os

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """Never read or write the real ~/.config/spacecombat during tests."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    yield tmp_path / "config"


@pytest.fixture
def headless():
    """pygame with a (dummy) display, for drawing tests."""
    import pygame
    pygame.init()
    pygame.display.set_mode((64, 64))
    yield
    pygame.quit()


@pytest.fixture
def game(isolated_config):
    """A whole Game at the title screen, with a dummy window."""
    import pygame

    from spacecombat import config
    from spacecombat.__main__ import Game
    g = Game(config.load(), seed=1)
    yield g
    g._close_net()
    pygame.quit()
