"""Entry point: python -m spacecombat

Phase 1 sandbox: fly your ship around the wrap-around arena among a few
wandering drones.  Esc quits, P pauses, F3 toggles the debug overlay,
F11 toggles fullscreen.
"""
from __future__ import annotations

import argparse

import numpy as np
import pygame

from . import config
from .ai.bot import WanderBot
from .input.keyboard import KeyboardInput
from .math3d import lerp_rotation
from .render.camera import Camera
from .render.hud import Hud
from .render.models import DART, PALETTE
from .render.starfield import NearStars, SkyStars
from .render.wire import WireRenderer
from .sim.arena import Arena
from .sim.world import DT, World

MAX_STEPS_PER_FRAME = 5


class Game:
    def __init__(self, cfg: dict, drones: int = 6, seed: int | None = None):
        self.cfg = cfg
        v = cfg["video"]
        pygame.init()
        pygame.display.set_caption("Space Combat")
        self.fullscreen = bool(v["fullscreen"])
        self.windowed_size = (v["width"], v["height"])
        self.screen = self._make_screen()

        arena = Arena(cfg["game"]["arena_size"])
        self.world = World(arena, seed=seed)
        self.player = self.world.add_ship("PLAYER", color=0)
        self.bots = []
        for i in range(drones):
            s = self.world.add_ship(f"DRONE{i + 1}", color=1 + i % (len(PALETTE) - 1))
            # Start a few drones close by so there is something to see right away.
            if i < 3:
                offset = self.player.R[2] * (300 + 150 * i) + self.player.R[0] * (i - 1) * 120
                s.pos = arena.wrap(self.player.pos + offset)
                s.prev_pos = s.pos.copy()
                s.R = self.player.R.copy()          # in formation, flying away from you
                s.prev_R = s.R.copy()
                s.throttle = 0.3
            self.bots.append(WanderBot(s.id, self.world.rng))

        w, h = self.screen.get_size()
        self.camera = Camera(w, h, v["fov"], view_range=arena.size * cfg["game"]["view_range_fraction"])
        self.wire = WireRenderer(self.camera, arena)
        self.near_stars = NearStars(arena)
        self.sky = SkyStars()
        self.hud = Hud()
        self.keyboard = KeyboardInput(cfg["keyboard"], cfg["invert_pitch"])
        self.clock = pygame.time.Clock()
        self.paused = False
        self.debug = False
        self.running = True

    def _make_screen(self):
        if self.fullscreen:
            return pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        return pygame.display.set_mode(self.windowed_size, pygame.RESIZABLE)

    def handle_events(self):
        for e in pygame.event.get():
            if e.type == pygame.QUIT:
                self.running = False
            elif e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    self.running = False
                elif e.key == pygame.K_p:
                    self.paused = not self.paused
                elif e.key == pygame.K_F3:
                    self.debug = not self.debug
                elif e.key == pygame.K_F11:
                    self.fullscreen = not self.fullscreen
                    self.screen = self._make_screen()
                    self.camera.resize(*self.screen.get_size())
            elif e.type == pygame.VIDEORESIZE and not self.fullscreen:
                self.camera.resize(*self.screen.get_size())

    def step_sim(self):
        inputs = {self.player.id: self.keyboard.read()}
        for b in self.bots:
            inputs[b.ship_id] = b.think(self.world, DT)
        self.world.step(inputs, DT)

    def interp(self, ship, alpha: float):
        """Position/orientation between the last two sim ticks, wrap-aware."""
        arena = self.world.arena
        pos = arena.wrap(ship.prev_pos + arena.delta(ship.prev_pos, ship.pos) * alpha)
        return pos, lerp_rotation(ship.prev_R, ship.R, alpha)

    def render(self, alpha: float):
        surf = self.screen
        surf.fill((0, 0, 0))
        cam_pos, cam_R = self.interp(self.player, alpha)
        self.camera.set_view(cam_pos, cam_R)
        self.sky.draw(surf, self.camera)
        self.near_stars.draw(surf, self.camera)
        self.wire.lines_drawn = 0
        for ship in self.world.ships.values():
            if ship is self.player:
                continue
            pos, R = self.interp(ship, alpha)
            self.wire.draw_model(surf, DART, pos, R, PALETTE[ship.color])
        self.hud.draw(surf, self.player, self.clock.get_fps(), self.debug,
                      [f"LINES {self.wire.lines_drawn}", f"TICK {self.world.tick}"])
        if self.paused:
            w, h = surf.get_size()
            self.hud.text(surf, "PAUSED", (w // 2, h // 3), big=True, center=True)
        pygame.display.flip()

    def run(self):
        acc = 0.0
        max_fps = self.cfg["video"]["max_fps"]
        while self.running:
            frame = self.clock.tick(max_fps) / 1000.0
            self.handle_events()
            if not self.paused:
                acc += min(frame, DT * MAX_STEPS_PER_FRAME)
                while acc >= DT:
                    self.step_sim()
                    acc -= DT
            self.render(acc / DT)
        pygame.quit()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="spacecombat", description="Arcade 3D wireframe space combat")
    ap.add_argument("--drones", type=int, default=6, help="number of wandering drones (phase 1 sandbox)")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--fullscreen", action="store_true")
    args = ap.parse_args(argv)
    cfg = config.load()
    if args.fullscreen:
        cfg["video"]["fullscreen"] = True
    Game(cfg, drones=args.drones, seed=args.seed).run()


if __name__ == "__main__":
    main()
