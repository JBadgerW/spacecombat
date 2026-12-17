"""Runs the real game loop pieces headless (SDL dummy driver) for a few frames."""
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

from spacecombat import config  # noqa: E402
from spacecombat.__main__ import Game  # noqa: E402


def test_game_renders_frames():
    cfg = config.load()
    g = Game(cfg, drones=6, seed=1)
    try:
        for i in range(120):
            g.step_sim()
            g.render(0.5)
        assert g.world.tick == 120
        g.render(0.0)
    finally:
        import pygame
        pygame.quit()
