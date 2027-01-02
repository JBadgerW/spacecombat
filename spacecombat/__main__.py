"""Entry point: python -m spacecombat

The game starts at the title screen, with a bots-only battle playing behind
it. Single Player goes on to choose a scenario (see scenarios.py).

In a match: Esc (or gamepad Start) pauses, F1 shows the scoreboard while
held, V switches between cockpit and chase view, P pauses without a menu,
F3 toggles the debug overlay, F11 toggles fullscreen.

LAN: Host LAN Game runs the match on this computer and lets others join;
Join LAN Game finds games on the network (or takes an address). In a LAN
game the menu doesn't pause anything.
"""
from __future__ import annotations

import argparse
import gc
import math
import time
from types import SimpleNamespace

import numpy as np
import pygame

from . import config, scenarios
from .audio.director import AudioDirector
from .audio.synth import Sounds
from .input.manager import InputManager
from .match import DART as FLY, GUN, STATIONS, MatchSetup, bot_inputs, build_match
from .input.controls import ControlState
from .math3d import lerp_rotation, look_rotation
from .render.camera import Camera
from .render.effects import Effects
from .render.finale import CHAIN_TIME, Finale, Recorder, carrier_killed
from .render import vecfont
from .render.glow import Glow
from .render.gunner_hud import GunnerHud
from .render.grid import ROOF_COLOR, GroundGrid, WallGrid
from .render.hud import DANGER, HUD_DIM, pull_up
from .render.ports import draw_through_ports
from .render.models import (CAPITAL, CRAFT_MODELS, PALETTE, POWERUP_COLORS, POWERUP_MODELS,
                            draw_gun, missile_model)
from .render.structures import StructureSet
from .render.starfield import SkyStars
from .render.styles import make_hud
from .render.wire import WireRenderer
from .sim import gunnery
from .sim.events import Killed
from .sim.rules import FFA, MatchOver
from .sim.tuning import AIM_ASSIST, Tuning
from .sim.view import View, pilot_camera
from .sim.world import DT
from .ui.menu import MenuStack
from .ui.menus import (ConnectingMenu, HostMenu, MatchOverMenu, PauseMenu, ScenarioMenu, SingleMenu,
                       TeamMenu, TitleMenu, scoreboard_lines)

MAX_STEPS_PER_FRAME = 5
DEMO_SETUP = MatchSetup(mode=FFA, bots=6, difficulty="normal", score_limit=0)
CHASE_BACK, CHASE_UP = 175.0, 30.0      # chase camera offset behind/above the ship

# FINALE: the slow-motion replay between a carrier's destruction and the match-over menu.
TITLE, PLAYING, FINALE, OVER = "title", "playing", "finale", "over"


class Game:
    def __init__(self, cfg: dict, seed: int | None = None, start: MatchSetup | None = None):
        self.cfg = cfg
        self.seed = seed
        v = cfg["video"]
        pygame.init()
        pygame.display.set_caption("Space Combat")
        gc.set_threshold(2000, 20, 100)       # see _settle_memory
        info = pygame.display.Info()
        self._desktop = (info.current_w, info.current_h)
        vecfont.set_style(v["text"])
        self.glow = Glow(v["glow"])
        self.fullscreen = bool(v["fullscreen"])
        self.windowed_size = (v["width"], v["height"])
        self.screen = self._make_screen()

        w, h = self.screen.get_size()
        self.tuning = Tuning.from_overrides(cfg.get("tuning"))
        self.camera = Camera(w, h, v["fov"], view_range=self.tuning.view_range)
        self.hud = make_hud(v["hud"])
        self.gunner_hud = GunnerHud()
        self.input = InputManager(cfg)
        self.menus = MenuStack(self.input)
        self.menus.on_close = self.resume
        self.sounds = Sounds(cfg["audio"]["volume"])
        self.audio = AudioDirector(self.sounds)
        self.clock = pygame.time.Clock()
        self.paused = False
        self.debug = False
        self.chase_view = False
        self.running = True
        self.frame_dt = 0.0
        self.acc = 0.0

        self.state = TITLE
        self.world = None
        self.player = None
        self.bots: list = []
        self.view_id = 0                 # ship the camera rides on
        self.net = None                  # HostSession or ClientSession in LAN games
        self._addresses: list[str] = []  # this computer's, for draw_host_address ...
        self._addresses_due = 0.0        # ... and when to look them up again
        self.setup: MatchSetup | None = None
        if start is not None:
            self.start_match(start)
        else:
            self.to_title()

    # ---- match lifecycle ------------------------------------------------
    @property
    def net_mode(self) -> str:
        from .net.client import ClientSession
        if self.net is None:
            return "local"
        return "client" if isinstance(self.net, ClientSession) else "host"

    def _close_net(self) -> None:
        if self.net is not None:
            self.net.close()
            self.net = None

    def _load_world(self, setup: MatchSetup, player_name: str | None) -> None:
        assist = AIM_ASSIST.get(self.cfg.get("aim_assist", "high"), 0.0)
        self.setup = setup
        tuning = Tuning.from_overrides(scenarios.merged_tuning(setup.scenario, self.cfg.get("tuning")))
        self.world, self.player, self.bots = build_match(
            setup, player_name, tuning, self.seed, aim_assist=assist)
        self._setup_view()

    @staticmethod
    def _settle_memory() -> None:
        """Keep Python's garbage collector from pausing the game.

        A full collection pass scans every object the game owns and froze the
        game for 30-50 ms every couple of seconds (felt as a jutter). After a
        match is built, everything that exists is "frozen" (never rescanned),
        and full passes are made much rarer. Called at each match start.
        """
        gc.unfreeze()
        gc.collect()
        gc.freeze()

    def _setup_view(self) -> None:
        """Renderers for the current world (also used when a LAN match starts)."""
        self.camera.view_range = self.world.view_range
        arena = self.world.arena
        self.wire = WireRenderer(self.camera, arena)
        self.effects = Effects(arena)
        self.sky = SkyStars()
        self.pending_events: list = []
        self._structures_of = None
        self.recorder = Recorder()
        self.finale: Finale | None = None
        self._over: MatchOver | None = None      # the result, until the menu shows it
        self.grid = GroundGrid(arena.size, walls=arena.walls)
        self.roof_grid = GroundGrid(arena.size, walls=arena.walls) if arena.roof else None
        self.wall_grid = WallGrid(arena) if arena.walls else None
        self.hud.feed.clear()
        self.hud.killed_by = ""
        self.hud.leaving = False
        self.acc = 0.0
        self.paused = False
        self._settle_memory()

    def to_title(self, message: str = "") -> None:
        """Back to the title screen, with a bots-only battle behind it."""
        self._close_net()
        self._show_title()
        if message:
            self.menus.notify(message, 5.0)

    def _show_title(self) -> None:
        self.menus.clear()
        self._load_world(DEMO_SETUP, None)
        self.state = TITLE
        self.view_id = self.bots[0].ship_id
        self.audio.master = 0.35
        self.input.mouse.capture(False)
        self.menus.push(TitleMenu(self))

    def open_lobby(self) -> bool:
        """Open a LAN game that others can join, before there's a match."""
        from .net.host import HostSession
        self._close_net()
        try:
            self.net = HostSession(self.cfg["player_name"], self.cfg["net"]["port"])
        except OSError as e:
            self.menus.notify(f"CAN'T HOST ON PORT {self.cfg['net']['port']}: {e.strerror or e}", 5.0)
            return False
        return True

    def close_lobby(self) -> None:
        """Leaving the scenario screen: nobody can join any more."""
        self._close_net()

    def change_scenario(self) -> None:
        """End the match and choose another one. LAN players stay connected."""
        hosting = self.net_mode == "host"
        if hosting:
            self.net.open_lobby()
        self._show_title()
        self.menus.push(HostMenu(self) if hosting else SingleMenu(self))      # what Back goes to
        self.menus.push(ScenarioMenu(self))

    def play_again(self) -> None:
        self.start_match(self.setup)

    def join(self, address: tuple) -> None:
        from .net.client import ClientSession
        self._close_net()
        net = self.cfg["net"]
        try:
            self.net = ClientSession(address, self.cfg["player_name"], self.cfg.get("aim_assist", "high"),
                                     station=net["station"], turret=net["turret"])
        except OSError as e:
            self.menus.notify(f"CAN'T REACH {address[0]}: {e.strerror or e}", 5.0)
            return
        self.menus.push(ConnectingMenu(self, self.net))

    def choose_team(self, team: int) -> None:
        """The player picked a side in the TeamMenu: carry on connecting."""
        self.net.choose_team(team)
        self.menus.pop()

    def _poll_net(self) -> None:
        net = self.net
        if net is None:
            return
        net.poll()
        for m in net.messages:
            self.hud.toast(m, 5.0)
        net.messages.clear()
        if self.net_mode != "client":
            return
        if net.status in ("rejected", "lost", "closed"):
            self.to_title(net.reason or "DISCONNECTED")
            return
        if net.status == "waiting" and self.state != TITLE:       # the host is choosing the next one
            self._show_title()
            self.menus.push(ConnectingMenu(self, net))
        choosing = self.menus.open and isinstance(self.menus.screens[-1], TeamMenu)
        if net.status == "choosing" and not choosing:
            self.menus.push(TeamMenu(self, lambda: net.teams))
        elif net.status == "waiting" and choosing:                # that match is over already
            self.menus.pop()
        if net.status == "connected" and net.new_match:
            net.new_match = False
            self._enter_client_match()

    def _enter_client_match(self) -> None:
        """A LAN match (re)started: show the client's mirror of the host's world."""
        c = self.net
        self.menus.clear()
        self.world, self.player, self.bots = c.world, c.own, []
        self._setup_view()
        self.state = PLAYING
        self.view_id = c.own_id
        self.audio.master = 1.0
        self.input.mouse.capture(True)
        self.hud.toast(f"JOINED {c.address[0]}", 4.0)

    def start_match(self, setup: MatchSetup) -> None:
        self.menus.clear()
        self._load_world(setup, self.cfg["player_name"])
        self.state = PLAYING
        self.view_id = self.player.id
        self.audio.master = 1.0
        self.input.mouse.capture(True)
        if self.net_mode == "host":
            host = self.net
            host.attach(self.world, self.bots, setup, self.player.id)
            self.hud.toast(f"HOSTING ON PORT {host.port}", 6.0)
            for m in host.messages:
                self.hud.toast(m, 6.0)
            host.messages.clear()

    def end_match(self, over: MatchOver) -> None:
        """The match has ended: show the result, after a replay if a carrier went down."""
        self._over = over
        if carrier_killed(self.pending_events, self.world) is not None:
            self.state = FINALE                      # render() starts it with this frame's events
            self.paused = False
            self.menus.close_all()
        else:
            self.show_result()

    def show_result(self) -> None:
        over = self._over
        self.state = OVER
        self.input.mouse.capture(False)
        p = self.player
        if over.winner == "DRAW":
            headline = "IT'S A DRAW"
        elif over.winner_ship == p.id or (over.winner_team and over.winner_team == p.team):
            headline = f"VICTORY - {over.winner} WINS"
        else:
            headline = f"DEFEAT - {over.winner} WINS"
        self.menus.push(MatchOverMenu(self, over, headline))

    # ---- hooks used by the menus ---------------------------------------
    def resume(self) -> None:
        if self.state == PLAYING:
            self.input.mouse.capture(True)

    def change_station(self, gunner: bool, gun_id: int = 0, craft: str = FLY) -> None:
        """Leave our ship or gun (it blows up) for another. PLAY AGAIN starts there too."""
        if self.net_mode == "client":
            self.net.change_station(gunner, gun_id, craft)
            return
        self.world.request_station(self.player.id, gunner, gun_id, craft)
        self.setup.station = GUN if gunner else craft
        self.setup.turret = gunnery.turret_number(self.world, self.world.ships.get(gun_id)) or self.setup.turret

    def quit(self) -> None:
        self.running = False

    def settings_changed(self) -> None:
        self.input.reconfigure(self.cfg)

    def open_pause_menu(self) -> None:
        if self.state == PLAYING and not self.menus.open:
            self.input.mouse.capture(False)
            self.menus.push(PauseMenu(self))

    # ---- window / events ----------------------------------------------
    def _make_screen(self):
        if self.fullscreen:
            return pygame.display.set_mode((0, 0), pygame.FULLSCREEN)
        return pygame.display.set_mode(self.windowed_size, pygame.RESIZABLE)

    def toggle_fullscreen(self):
        self.cfg["video"]["fullscreen"] = not self.fullscreen
        config.save(self.cfg)
        self.video_changed()

    def desktop_size(self) -> tuple[int, int]:
        sizes = pygame.display.get_desktop_sizes() if hasattr(pygame.display, "get_desktop_sizes") else []
        return tuple(sizes[0]) if sizes else self._desktop

    def video_changed(self) -> None:
        """Apply the video options (called by the Options menu)."""
        v = self.cfg["video"]
        vecfont.set_style(v["text"])
        self.glow.level = v["glow"]
        self.hud = make_hud(v["hud"], self.hud)
        self.gunner_hud = GunnerHud()
        self.camera.fov_deg = v["fov"]
        size = (v["width"], v["height"])
        if bool(v["fullscreen"]) != self.fullscreen or (not self.fullscreen and size != self.windowed_size):
            self.fullscreen = bool(v["fullscreen"])
            self.windowed_size = size
            self.screen = self._make_screen()
        self.camera.resize(*self.screen.get_size())

    def handle_events(self):
        for e in pygame.event.get():
            msg = self.input.handle_event(e)
            if msg:
                self.hud.toast(msg)
            if e.type == pygame.QUIT:
                self.running = False
            elif e.type == pygame.WINDOWFOCUSLOST:
                self.open_pause_menu()
            elif e.type == pygame.KEYDOWN and e.key == pygame.K_F11:
                self.toggle_fullscreen()
            elif self.menus.open:
                self.menus.handle_event(e)
            elif e.type == pygame.KEYDOWN:
                if e.key == pygame.K_ESCAPE:
                    if self.state == FINALE:
                        self.show_result()
                    else:
                        self.open_pause_menu()
                elif e.key == pygame.K_p and self.net is None and self.state == PLAYING:
                    self.paused = not self.paused
                elif e.key == pygame.K_F3:
                    self.debug = not self.debug
                elif e.key == pygame.K_v:
                    self.chase_view = not self.chase_view
            if e.type == pygame.VIDEORESIZE and not self.fullscreen:
                self.camera.resize(*self.screen.get_size())
                self.windowed_size = self.screen.get_size()
                self.cfg["video"]["width"], self.cfg["video"]["height"] = self.windowed_size
                config.save(self.cfg)

    def scoreboard_held(self) -> bool:
        return self.state == PLAYING and not self.menus.open and pygame.key.get_pressed()[pygame.K_F1]

    # ---- simulation -----------------------------------------------------
    def pilot_view(self) -> View:
        """The view the player has now, for picking targets that are on the screen."""
        cam = self.camera
        return View(cam.cx / cam.focal, cam.cy / cam.focal, *self.eye(self.player, self.chase_view))

    @staticmethod
    def eye(ship, chase: bool) -> tuple[float, float]:
        """How far behind and above a ship's position the camera is."""
        if chase:
            return CHASE_BACK, CHASE_UP
        return (0.0, gunnery.EYE) if ship is not None and ship.gunner else (0.0, 0.0)

    def step_sim(self):
        world = self.world
        mode = self.net_mode
        if mode == "client" and self.state != TITLE:
            self.net.view = self.pilot_view()
            self.net.tick(self.input.read(DT))      # the host runs the real game
            return []
        inputs = bot_inputs(world, self.bots, DT)
        if mode == "host" and self.state == TITLE:
            mode = "local"                          # that's the demo, not our LAN match
        if mode == "host":
            inputs.update(self.net.inputs())
        if self.player is not None:
            inputs[self.player.id] = self.input.read(DT)
            self.player.view = self.pilot_view()
        events = world.step(inputs, DT)
        if mode == "host":
            self.net.after_step(events)
        self.pending_events += events
        if self.state == TITLE:
            # Demo camera: when the ship we ride is destroyed, follow its killer.
            for e in events:
                if isinstance(e, Killed) and e.victim_id == self.view_id:
                    killer = world.ships.get(e.killer_id)
                    if killer is not None and killer.alive:
                        self.view_id = killer.id
        for e in events:
            if isinstance(e, MatchOver) and self.state == PLAYING:
                self.end_match(e)
        return events

    def sim_running(self) -> bool:
        if self.state == TITLE or self.net is not None:
            return True                              # LAN games never pause
        return self.state == PLAYING and not self.paused and not self.menus.open

    # ---- rendering --------------------------------------------------------
    def interp(self, ship, alpha: float):
        """Position/orientation between the last two sim ticks, wrap-aware."""
        if ship.is_gun and not ship.manned_by:
            return ship.pos, ship.R                          # guns stay put
        arena = self.world.arena
        pos = arena.wrap(ship.prev_pos + arena.delta(ship.prev_pos, ship.pos) * alpha)
        # (Turrets swing round to a new target at once.)
        return pos, lerp_rotation(ship.prev_R, ship.R, alpha) if ship.is_pilot or ship.manned_by else ship.R

    def render(self, alpha: float):
        surf = self.screen
        surf.fill((0, 0, 0))
        world = self.world
        if self.net_mode == "client" and self.state != TITLE:
            self.pending_events += self.net.update_render(self.frame_dt)
            for e in self.pending_events:
                if isinstance(e, MatchOver) and self.state == PLAYING:
                    self.end_match(e)
        if self.view_id not in world.ships:
            self.view_id = next(iter(world.ships))
        viewer = world.ships[self.view_id]
        events, self.pending_events = self.pending_events, []
        if world.rules.capitals and self.finale is None and self.state in (PLAYING, FINALE):
            poses = {sid: self.interp(ship, alpha) for sid, ship in world.ships.items()}
            self.recorder.add(min(self.frame_dt, DT * MAX_STEPS_PER_FRAME) if self.sim_running() or
                              self.state == FINALE else 0.0, world, poses, DT * (1.0 - alpha), events)
            if self.state == FINALE:
                self.finale = Finale(self.recorder.frames, carrier_killed(events, world), world)
        if self.finale is not None:
            self.render_finale(surf)
            return
        self.effects.handle(events, world.ships)
        self.hud.handle(events, world, self.player.id if self.player else 0)
        self.audio.handle(events, world, viewer)
        if self.state == PLAYING and (not self.menus.open or self.net is not None):
            self.audio.update(self.frame_dt, viewer,
                              pull_up=viewer is self.player and viewer.alive and not viewer.gunner
                              and pull_up(world, viewer))
        self.effects.update(self.frame_dt)
        self.hud.update(self.frame_dt)

        poses = {sid: self.interp(ship, alpha) for sid, ship in world.ships.items()}
        chase = self.chase_view or self.state == TITLE
        cam_pos, cam_R = pilot_camera(world.arena, *poses[viewer.id], *self.eye(viewer, chase))
        self.camera.set_view(cam_pos, cam_R)
        self.draw_surroundings(surf)
        self.wire.lines_drawn = 0
        self.draw_structures(surf)
        carriers = []
        for ship in world.ships.values():
            if not ship.alive or ship.gunner or (viewer.id in (ship.id, ship.manned_by) and not chase):
                continue
            if ship.invulnerable > 0 and int(world.time * 10) % 2:
                continue                                     # spawn shield blink
            pos, R = poses[ship.id]
            color = (255, 255, 255) if world.time - ship.last_hit_time < 0.06 else PALETTE[ship.color]
            if ship.is_gun or ship.is_turret:
                draw_gun(self.wire, surf, pos, R, color)
            elif ship.is_capital:
                carriers.append((pos, R, color))
            else:
                self.wire.draw_model(surf, CRAFT_MODELS[ship.craft], pos, R, color)
        self.draw_carriers(surf, carriers)
        self.draw_powerups(surf)
        self.draw_lasers(surf, alpha)
        self.draw_missiles(surf, alpha)
        self.effects.draw(surf, self.wire)

        if self.state == TITLE:
            self.hud.draw_feed(surf)
        else:
            mouse = self.input.mouse
            hud = self.gunner_hud.like(self.hud) if self.player.gunner else self.hud
            hud.draw(surf, world, self.player, self.camera, poses, self.clock.get_fps(), self.debug,
                          [f"LINES {self.wire.lines_drawn}", f"TICK {world.tick}",
                           f"LASERS {len(world.lasers)}"] + self.input.device_names(),
                          stick=(mouse.stick_x, mouse.stick_y) if mouse.active and not chase else None,
                          chase=chase)
            hud.draw_match_status(surf, world, self.player)
            if self.scoreboard_held():
                self.hud.draw_scoreboard(surf, scoreboard_lines(world, self.player.id))
        if self.paused and not self.menus.open:
            w, h = surf.get_size()
            self.hud.text(surf, "PAUSED", (w // 2, h // 3), big=True, center=True)
        self.present(surf)

    def draw_host_address(self, surf) -> None:
        """What a host tells friends who want to join: in the top right corner, on
        every screen for as long as the game is open."""
        now = time.monotonic()
        if now >= self._addresses_due:                   # (the network may come and go)
            from .net.discovery import local_addresses
            self._addresses = local_addresses()
            self._addresses_due = now + 5.0
        lines = [f"HOST {ip}" for ip in self._addresses] or ["NOT ON A NETWORK"]
        for i, line in enumerate(lines + [f"PORT {self.net.port}"]):
            self.hud.text(surf, line, (surf.get_width() - 20, 42 + 18 * i), HUD_DIM, right=True)

    def present(self, surf) -> None:
        self.menus.draw(surf)
        if self.net_mode == "host":
            self.draw_host_address(surf)
        self.glow.apply(surf)
        pygame.display.flip()

    def render_finale(self, surf) -> None:
        """The carrier's end in slow motion. It keeps playing behind the match-over menu."""
        fin = self.finale
        stage = fin.stage
        events = fin.update(min(self.frame_dt, 0.1))
        self.camera.set_view(*fin.view())
        # Heard from the camera; id -1 so nobody's hits sound like our own.
        ear = SimpleNamespace(id=-1, pos=self.camera.pos, R=self.camera.R, alive=False, target_id=0)
        self.audio.handle(events, self.world, ear)
        if fin.stage > stage:                        # (the first blast is the Killed event's sound)
            if fin.broken:
                self.audio.finale_blast()
            elif stage > 0:
                self.audio.explosion()
        self.draw_surroundings(surf)
        self.wire.lines_drawn = 0
        self.draw_structures(surf)
        fin.draw(surf, self.wire, self.draw_bolts, self.draw_carriers)
        if self.state == FINALE:
            w, h = surf.get_size()
            if fin.since_blast > CHAIN_TIME + 0.4:
                self.hud.text(surf, fin.title, (w // 2, int(h * 0.12)), DANGER, big=True, center=True)
                self.hud.text(surf, fin.credit, (w // 2, int(h * 0.12) + 34), center=True)
            self.hud.text(surf, "ESC: SKIP", (w - 20, h - 30), HUD_DIM, right=True)
            if fin.done:
                self.show_result()
        self.present(surf)

    def draw_surroundings(self, surf):
        """The ground, the sky or the roof, and any walls."""
        if self.roof_grid is None:
            self.sky.draw(surf, self.camera)
        self.grid.draw(surf, self.camera)
        if self.roof_grid is not None:
            self.roof_grid.draw(surf, self.camera, self.world.arena.ceiling, ROOF_COLOR)
        if self.wall_grid is not None:
            self.wall_grid.draw(surf, self.camera)

    def draw_structures(self, surf):
        terrain = self.world.terrain
        if self._structures_of is not terrain:              # a new match (or LAN layout)
            self._structures_of = terrain
            self.structures = StructureSet(terrain)
        self.wire.lines_drawn += self.structures.draw(surf, self.camera, self.world.arena, self.wire)

    def draw_carriers(self, surf, carriers: list) -> None:
        """The carriers, as (position, orientation, colour), and then the view through any ports."""
        def draw():
            for pos, R, color in carriers:
                self.wire.draw_carrier(surf, CAPITAL, pos, R, color)

        def beyond():
            self.grid.draw(surf, self.camera, horizon=False)
            if self.roof_grid is not None:
                self.roof_grid.draw(surf, self.camera, self.world.arena.ceiling, ROOF_COLOR)
            self.wall_grid.draw(surf, self.camera)
            self.draw_structures(surf)
            draw()
        draw()
        draw_through_ports(surf, self.camera, self.world.arena, beyond)

    def draw_powerups(self, surf):
        """Power-ups spin slowly in place, each kind its own shape and colour."""
        t = self.world.time
        for pu in self.world.powerups:
            a, b = t * 1.3 + pu.id, t * 0.7 + pu.id * 2
            ca, sa, cb, sb = math.cos(a), math.sin(a), math.cos(b), math.sin(b)
            spin = np.array([[ca, 0, -sa], [0, 1, 0], [sa, 0, ca]])
            tilt = np.array([[1, 0, 0], [0, cb, sb], [0, -sb, cb]])
            self.wire.draw_model(surf, POWERUP_MODELS[pu.kind], pu.pos, spin @ tilt,
                                 POWERUP_COLORS[pu.kind])

    def draw_lasers(self, surf, alpha: float):
        lz = self.world.lasers
        if len(lz) == 0:
            return
        # Bolts move ~45 units a tick, so draw them where they are between ticks.
        pos = self.world.arena.wrap(lz.pos - lz.vel * DT * (1.0 - alpha))
        self.draw_bolts(surf, pos, lz.vel, lz.owner.tolist())

    def draw_bolts(self, surf, pos, vel, owners: list) -> None:
        speed = np.linalg.norm(vel, axis=1, keepdims=True)
        half = vel / speed * (self.world.tuning.laser.length / 2)
        centers = self.world.arena.wrap(pos - half)
        colors = [tuple(min(255, c + 90) for c in PALETTE[self.world.ships[o].color])
                  if o in self.world.ships else (255, 255, 255) for o in owners]
        self.wire.draw_segments(surf, centers, half, colors)

    def draw_missiles(self, surf, alpha: float):
        arena = self.world.arena
        trails = getattr(self, "_trail_last", {})
        now = {}
        for m in self.world.missiles:
            pos = arena.wrap(m.pos - m.velocity * DT * (1.0 - alpha))
            owner = self.world.ships.get(m.owner)
            color = PALETTE[owner.color] if owner else (255, 255, 255)
            self.wire.draw_model(surf, missile_model(m.craft), pos, look_rotation(m.dir), color)
            tail = arena.wrap(pos - m.dir * 7)
            if m.id in trails and self.sim_running():
                self.effects.trail(tail, trails[m.id])
            now[m.id] = tail
        self._trail_last = now

    # ---- main loop --------------------------------------------------------
    def frame(self, dt: float) -> None:
        """One frame of the main loop (split out so tests can drive it)."""
        self.frame_dt = dt
        self.handle_events()
        self._poll_net()
        if self.menus.open:
            self.menus.update(dt)
        elif "start" in self.input.nav_events(dt):
            if self.state == FINALE:
                self.show_result()
            else:
                self.open_pause_menu()
        if self.sim_running():
            self.acc += min(dt, DT * MAX_STEPS_PER_FRAME)
            while self.acc >= DT and self.running:
                self.step_sim()
                self.acc -= DT
        if self.running:
            self.render(self.acc / DT)

    def summary(self) -> str:
        """One line describing the game state (used by automated LAN checks)."""
        w = self.world
        ships = " ".join(f"{s.name}:{s.kills}/{s.deaths}" for s in sorted(w.ships.values(), key=lambda s: s.id))
        status = getattr(self.net, "status", "") if self.net_mode == "client" else ""
        players = len(getattr(self.net, "players", {})) if self.net_mode == "host" else ""
        me = self.player.name if self.player else "-"
        return (f"mode={self.net_mode} state={self.state} status={status} players={players} "
                f"me={me} time={w.time:.1f} ships=[{ships}]")

    def run(self, exit_after: float = 0.0):
        elapsed = 0.0
        try:
            while self.running:
                dt = self.clock.tick(self.cfg["video"]["max_fps"]) / 1000.0
                self.frame(dt)
                elapsed += dt
                if exit_after and elapsed >= exit_after:
                    self.running = False
                    print("SUMMARY", self.summary(), flush=True)
        finally:
            self._close_net()
            pygame.quit()


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="spacecombat", description="Arcade wireframe combat over an enemy base")
    ap.add_argument("--quick", action="store_true",
                    help="skip the title screen and start a match with your last settings")
    ap.add_argument("--scenario", choices=list(scenarios.BY_ID), help="which scenario (default: the last one)")
    ap.add_argument("--bots", type=int, help="number of bots; in co-op, of enemies")
    ap.add_argument("--difficulty", choices=["drones", "easy", "normal", "ace"])
    ap.add_argument("--gunner", type=int, choices=[1, 2, 3], metavar="TURRET", nargs="?", const=1,
                    help="start in a gun turret (1 = nearest the bow; any ground gun if there's no carrier)")
    ap.add_argument("--fly", choices=[s for s in STATIONS if s != GUN], help="which ship to fly")
    ap.add_argument("--teams", action="store_true", help="same as --scenario team")
    ap.add_argument("--host", action="store_true", help="host a LAN game with your last settings")
    ap.add_argument("--join", metavar="ADDRESS", help="join a LAN game, e.g. 192.168.1.20 or host:port")
    ap.add_argument("--name", help="pilot name for this run")
    ap.add_argument("--port", type=int, help="UDP port to host on")
    ap.add_argument("--exit-after", type=float, default=0.0, help=argparse.SUPPRESS)
    ap.add_argument("--autopilot", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--fullscreen", action="store_true")
    args = ap.parse_args(argv)
    cfg = config.load()
    if args.fullscreen:
        cfg["video"]["fullscreen"] = True
    start = None
    if args.quick or args.host or args.scenario or args.bots or args.difficulty or args.teams or args.gunner or (
            args.fly and not args.join):
        start = scenarios.load_setup(cfg, args.scenario or ("team" if args.teams else None))
        if args.bots:
            setattr(start, "enemies" if start.is_coop else "bots", args.bots)
        if args.difficulty:
            start.difficulty = args.difficulty
        if args.fly:
            start.station = args.fly
        if args.gunner:
            start.station, start.turret = GUN, args.gunner
    if args.name:
        cfg["player_name"] = args.name.upper()[:12]
    if args.fly:
        cfg["net"]["station"] = args.fly
    if args.gunner:
        cfg["net"]["station"], cfg["net"]["turret"] = GUN, args.gunner
    if args.port:
        cfg["net"]["port"] = args.port
    game = Game(cfg, seed=args.seed, start=None if (args.host or args.join) else start)
    if args.host:
        if game.open_lobby():
            game.start_match(start)
    elif args.join:
        from .net.client import parse_address
        game.join(parse_address(args.join, cfg["net"]["port"]))
        if args.autopilot and game.net is not None:
            game.net.team = 0               # nobody there to choose one
    if args.autopilot:                  # testing aid: a bot flies "your" ship
        from .ai.bot import CombatBot
        pilots = {}

        def auto(dt):
            p = game.player
            if p is None or game.state == "title":
                return ControlState()
            if p.id not in pilots:
                pilots.clear()
                pilots[p.id] = CombatBot(p.id, game.world.rng, "normal")
            return pilots[p.id].think(game.world, dt)
        game.input.read = auto
    game.run(args.exit_after)


if __name__ == "__main__":
    main()
