"""Entry point: python -m spacecombat

Sandbox: fly your ship around the wrap-around arena and shoot down a few
wandering drones (real combat bots arrive in phase 4). Esc (or gamepad Start) opens the pause menu, which has Controls and
Quit. P pauses, F3 toggles the debug overlay, F11 toggles fullscreen.
"""
from __future__ import annotations

import argparse

import numpy as np
import pygame

from . import config
from .ai.bot import WanderBot
from .audio.director import AudioDirector
from .audio.synth import Sounds
from .input.manager import InputManager
from .math3d import lerp_rotation
from .render.camera import Camera
from .render.effects import Effects
from .render.hud import Hud
from .render.models import DART, PALETTE
from .sim.weapons import LASER
from .render.starfield import NearStars, SkyStars
from .render.wire import WireRenderer
from .sim.arena import Arena
from .sim.world import DT, World
from .ui.menu import MenuStack
from .ui.menus import PauseMenu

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
        self.world = World(arena, seed=seed, view_range_fraction=cfg["game"]["view_range_fraction"])
        self.player = self.world.add_ship("PLAYER", color=0)
        self.bots = []
        for i in range(drones):
            s = self.world.add_ship(f"DRONE{i + 1}", color=1 + i % (len(PALETTE) - 1))
            # Start a few drones close by so there is something to see right away.
            if i < 3:
                offset = self.player.R[2] * (300 + 150 * i) + self.player.R[0] * (i - 1) * 120
                s.pos = arena.wrap(self.player.pos + offset)
                s.R = self.player.R.copy()          # in formation, flying away from you
                s.snap()
                s.throttle = 0.3
            self.bots.append(WanderBot(s.id, self.world.rng))

        w, h = self.screen.get_size()
        self.camera = Camera(w, h, v["fov"], view_range=self.world.view_range)
        self.wire = WireRenderer(self.camera, arena)
        self.effects = Effects(arena)
        self.audio = AudioDirector(Sounds(cfg["audio"]["volume"]))
        self.pending_events: list = []
        self.near_stars = NearStars(arena)
        self.sky = SkyStars()
        self.hud = Hud()
        self.input = InputManager(cfg)
        self.menus = MenuStack(self.input)
        self.menus.on_close = self.resume
        self.clock = pygame.time.Clock()
        self.paused = False
        self.debug = False
        self.running = True
        self.frame_dt = 0.0
        self.input.mouse.capture(True)

    # ---- hooks used by the menus ---------------------------------------
    def resume(self) -> None:
        self.input.mouse.capture(True)

    def quit(self) -> None:
        self.running = False

    def settings_changed(self) -> None:
        self.input.reconfigure(self.cfg)

    def open_pause_menu(self) -> None:
        if not self.menus.open:
            self.input.mouse.capture(False)
            self.menus.push(PauseMenu(self))

    def _make_screen(self):
        if self.fullscreen:
            return pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        return pygame.display.set_mode(self.windowed_size, pygame.RESIZABLE)

    def handle_events(self):
        for e in pygame.event.get():
            msg = self.input.handle_event(e)
            if msg:
                self.hud.toast(msg)
            if e.type == pygame.QUIT:
                self.running = False
            elif e.type == pygame.WINDOWFOCUSLOST:
                self.open_pause_menu()
            elif self.menus.open:
                if e.type == pygame.KEYDOWN and e.key == pygame.K_F11:
                    self.toggle_fullscreen()
                else:
                    self.menus.handle_event(e)
            elif e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    self.open_pause_menu()
                elif e.key == pygame.K_p:
                    self.paused = not self.paused
                elif e.key == pygame.K_F3:
                    self.debug = not self.debug
                elif e.key == pygame.K_F11:
                    self.toggle_fullscreen()
            if e.type == pygame.VIDEORESIZE and not self.fullscreen:
                self.camera.resize(*self.screen.get_size())

    def toggle_fullscreen(self):
        self.fullscreen = not self.fullscreen
        self.screen = self._make_screen()
        self.camera.resize(*self.screen.get_size())

    def step_sim(self):
        inputs = {self.player.id: self.input.read(DT)}
        for b in self.bots:
            inputs[b.ship_id] = b.think(self.world, DT)
        events = self.world.step(inputs, DT)
        self.pending_events += events
        return events

    def interp(self, ship, alpha: float):
        """Position/orientation between the last two sim ticks, wrap-aware."""
        arena = self.world.arena
        pos = arena.wrap(ship.prev_pos + arena.delta(ship.prev_pos, ship.pos) * alpha)
        return pos, lerp_rotation(ship.prev_R, ship.R, alpha)

    def render(self, alpha: float):
        surf = self.screen
        surf.fill((0, 0, 0))
        world = self.world
        events, self.pending_events = self.pending_events, []
        self.effects.handle(events, world.ships)
        self.hud.handle(events, world, self.player.id)
        self.audio.handle(events, world, self.player)
        self.effects.update(self.frame_dt)
        self.hud.update(self.frame_dt)

        poses = {sid: self.interp(ship, alpha) for sid, ship in world.ships.items()}
        cam_pos, cam_R = poses[self.player.id]
        self.camera.set_view(cam_pos, cam_R)
        self.sky.draw(surf, self.camera)
        self.near_stars.draw(surf, self.camera)
        self.wire.lines_drawn = 0
        for ship in world.ships.values():
            if ship is self.player or not ship.alive:
                continue
            if ship.invulnerable > 0 and int(world.time * 10) % 2:
                continue                                     # spawn shield blink
            pos, R = poses[ship.id]
            color = (255, 255, 255) if world.time - ship.last_hit_time < 0.06 else PALETTE[ship.color]
            self.wire.draw_model(surf, DART, pos, R, color)
        self.draw_lasers(surf, alpha)
        self.effects.draw(surf, self.wire)
        mouse = self.input.mouse
        self.hud.draw(surf, world, self.player, self.camera, poses, self.clock.get_fps(), self.debug,
                      [f"LINES {self.wire.lines_drawn}", f"TICK {world.tick}",
                       f"LASERS {len(world.lasers)}"] + self.input.device_names(),
                      stick=(mouse.stick_x, mouse.stick_y) if mouse.active else None)
        if self.paused and not self.menus.open:
            w, h = surf.get_size()
            self.hud.text(surf, "PAUSED", (w // 2, h // 3), big=True, center=True)
        self.menus.draw(surf)
        pygame.display.flip()

    def draw_lasers(self, surf, alpha: float):
        lz = self.world.lasers
        if len(lz) == 0:
            return
        # Bolts move ~45 units a tick, so draw them where they are between ticks.
        pos = self.world.arena.wrap(lz.pos - lz.vel * DT * (1.0 - alpha))
        speed = np.linalg.norm(lz.vel, axis=1, keepdims=True)
        half = lz.vel / speed * (LASER.length / 2)
        centers = self.world.arena.wrap(pos - half)
        colors = [tuple(min(255, c + 90) for c in PALETTE[self.world.ships[o].color])
                  if o in self.world.ships else (255, 255, 255) for o in lz.owner.tolist()]
        self.wire.draw_segments(surf, centers, half, colors)

    def run(self):
        acc = 0.0
        max_fps = self.cfg["video"]["max_fps"]
        while self.running:
            frame = self.clock.tick(max_fps) / 1000.0
            self.frame_dt = frame
            self.handle_events()
            if self.menus.open:
                self.menus.update(frame)
            elif "start" in self.input.nav_events(frame):
                self.open_pause_menu()
            if not self.paused and not self.menus.open:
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
