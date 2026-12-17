"""Runs the real game loop headless (SDL dummy driver)."""
import pygame

from spacecombat import config
from spacecombat.__main__ import OVER, PLAYING, TITLE, Game
from spacecombat.input.controls import ControlState
from spacecombat.match import MatchSetup
from spacecombat.sim.events import Killed


def test_title_demo_runs_and_renders():
    g = Game(config.load(), seed=1)
    try:
        assert g.state == TITLE and g.menus.open and g.player is None
        for _ in range(240):
            g.frame(1 / 60)
        assert g.world.tick >= 230              # the demo battle runs behind the menu
    finally:
        pygame.quit()


def test_combat_renders_kill_death_and_respawn():
    g = Game(config.load(), seed=4, start=MatchSetup(bots=3, difficulty="drones", score_limit=0))
    try:
        assert g.state == PLAYING
        g.input.read = lambda dt: ControlState(fire=True)
        # Park the drones in front of the player.
        for i, b in enumerate(g.bots):
            ship = g.world.ships[b.ship_id]
            ship.pos = g.world.arena.wrap(g.player.pos + g.player.R[2] * (300 + 150 * i))
            ship.R = g.player.R.copy()
            ship.throttle = 0.0
            ship.snap()
            b.think = lambda world, dt: ControlState()
        g.player.throttle = 0.0
        killed = False
        for _ in range(600):
            ev = g.step_sim()
            g.frame_dt = 1 / 60
            g.render(0.7)
            killed |= any(isinstance(e, Killed) for e in ev)
        assert killed and g.player.kills >= 1
        g.chase_view = True
        g.render(0.5)
        g.world.damage(g.player, 500, g.bots[0].ship_id, g.player.pos, "laser", g.pending_events)
        assert not g.player.alive
        for _ in range(200):
            g.step_sim()
            g.render(0.0)
        assert g.player.alive and g.player.deaths == 1
    finally:
        pygame.quit()


def test_match_ends_at_score_limit_and_returns_to_title():
    g = Game(config.load(), seed=2, start=MatchSetup(bots=2, difficulty="drones", score_limit=1))
    try:
        victim = g.world.ships[g.bots[0].ship_id]
        g.world.damage(victim, 500, g.player.id, victim.pos, "laser", g.pending_events)
        g.step_sim()
        assert g.state == OVER and g.menus.screens[-1].title == "MATCH OVER"
        assert "VICTORY" in g.menus.screens[-1].subtitle
        g.render(0.0)
        g.to_title()
        assert g.state == TITLE
        g.render(0.0)
    finally:
        pygame.quit()
