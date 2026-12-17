"""Runs the real game loop pieces headless (SDL dummy driver)."""
import pygame

from spacecombat import config
from spacecombat.__main__ import Game
from spacecombat.input.controls import ControlState
from spacecombat.sim.events import Killed


def test_game_renders_frames():
    g = Game(config.load(), drones=6, seed=1)
    try:
        for _ in range(120):
            g.step_sim()
            g.render(0.5)
        assert g.world.tick == 120
    finally:
        pygame.quit()


def test_combat_renders_kill_death_and_respawn():
    g = Game(config.load(), drones=3, seed=4)
    try:
        g.input.read = lambda dt: ControlState(fire=True)
        for b in g.bots:
            b.think = lambda world, dt: ControlState()
        killed = False
        for _ in range(600):
            ev = g.step_sim()
            g.frame_dt = 1 / 60
            g.render(0.7)
            killed |= any(isinstance(e, Killed) for e in ev)
        assert killed and g.player.kills >= 1
        # Player death screen and respawn path.
        g.world.damage(g.player, 500, 2, g.player.pos, "laser", g.pending_events)
        assert not g.player.alive
        for _ in range(200):
            g.step_sim()
            g.render(0.0)
        assert g.player.alive and g.player.deaths == 1
    finally:
        pygame.quit()
