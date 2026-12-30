"""Game menus.

Title -> SingleMenu / HostMenu (who you are) -> ScenarioMenu -> BriefingMenu -> the match.
Title -> JoinMenu -> ConnectingMenu (-> TeamMenu) -> the host's match.
Also the pause, match over, Options and Controls screens."""
from __future__ import annotations

import math

import pygame

from .. import config
from ..match import DART, GUN, MAX_SHIPS, STATIONS, MatchSetup
from ..render import art
from ..scenarios import SCENARIOS, load_setup, remember
from ..sim import gunnery
from ..sim.hangar import CRAFT
from ..sim.rules import TEAM_NAMES, TEAMS, standings, team_scores
from .menu import DIM, FAINT, GREEN, WARN, Item, Screen, spacer

ACTION_LABELS = {
    "pitch_down": "DIVE", "pitch_up": "CLIMB",
    "yaw_left": "TURN LEFT", "yaw_right": "TURN RIGHT",
    "roll_left": "TURN LEFT (2ND)", "roll_right": "TURN RIGHT (2ND)",
    "throttle_up": "THROTTLE UP", "throttle_down": "THROTTLE DOWN",
    "fire": "FIRE LASERS", "missile": "FIRE MISSILE", "target_cycle": "NEXT TARGET",
}
MOUSE_BUTTON_NAMES = {1: "LEFT", 2: "MIDDLE", 3: "RIGHT", 4: "SIDE 1", 5: "SIDE 2"}
MAX_KEYS_PER_ACTION = 3


def on_off(v: bool) -> str:
    return "ON" if v else "OFF"


class App:
    """What the menus need from the game. The game passes itself in."""
    cfg: dict
    input: object

    world: object

    def resume(self) -> None: ...
    def quit(self) -> None: ...
    def settings_changed(self) -> None: ...
    def video_changed(self) -> None: ...
    def desktop_size(self) -> tuple[int, int]: ...
    sounds: object
    def start_match(self, setup: MatchSetup) -> None: ...
    def to_title(self) -> None: ...
    def open_lobby(self) -> bool: ...
    def close_lobby(self) -> None: ...
    def change_scenario(self) -> None: ...
    def change_station(self, gunner: bool, gun_id: int = 0, craft: str = DART) -> None: ...
    player: object
    def join(self, address: tuple) -> None: ...
    def choose_team(self, team: int) -> None: ...
    def play_again(self) -> None: ...
    net: object            # HostSession, ClientSession or None
    net_mode: str          # "local", "host" or "client"


DIFFICULTY_CHOICES = ["drones", "easy", "normal", "ace"]
DIFFICULTY_NAMES = {"drones": "TARGET DRONES", "easy": "EASY", "normal": "NORMAL", "ace": "ACE"}
SCORE_CHOICES = [5, 10, 15, 20, 25, 30, 40, 50, 0]
STATION_NAMES = {**{cid: c.name for cid, c in CRAFT.items()}, GUN: "GUN TURRET"}
TURRET_NAMES = {1: "FORE", 2: "MIDSHIPS", 3: "AFT"}
STATION_HINTS = {**{cid: c.hint for cid, c in CRAFT.items()},
                 GUN: "Shoot from a gun on your carrier, or on the ground if there isn't one"}
TURRET_HINT = "On your carrier, from the bow. If it's taken you get the next one"
TIME_CHOICES = [0, 3, 5, 10, 15, 20, 30]


def cycle(choices: list, current, d: int):
    i = choices.index(current) if current in choices else 0
    return choices[(i + d) % len(choices)]


def scoreboard_lines(world, player_id: int = 0) -> list[str]:
    lines = []
    if world.rules.mode == TEAMS:
        sc = team_scores(world)
        lines.append(f"RED {sc[1]}   -   BLUE {sc[2]}")
        lines.append("")
    hull = world.rules.capitals              # (damage each pilot did to the enemy carrier)
    lines.append(f"{'PILOT':<14}{'TEAM':<7}{'KILLS':>6}{'DEATHS':>8}" + (f"{'HULL':>7}" if hull else ""))
    for s in standings(world):
        mark = " <" if s.id == player_id else ""
        team = TEAM_NAMES.get(s.team, "")
        lines.append(f"{s.name:<14}{team:<7}{s.kills:>6}{s.deaths:>8}" +
                     (f"{s.hull_damage:>7.0f}" if hull else "") + mark)
    return lines


# --------------------------------------------------------------------------
def draw_tile(surf, rect: pygame.Rect, selected: bool) -> None:
    """A tile's frame, darkening what's behind it."""
    shade = pygame.Surface(rect.size, pygame.SRCALPHA)
    shade.fill((0, 0, 0, 150))
    surf.blit(shade, rect)
    pygame.draw.rect(surf, GREEN if selected else DIM, rect, 2 if selected else 1)


class TitleMenu(Screen):
    """Three big tiles (what to play), and a row of small items under them."""
    title = "SPACE COMBAT"
    shade = 90
    spatial = True
    TILES = 3

    def __init__(self, app: App):
        super().__init__()
        self.app = app
        self.clock = 0.0

    def build(self):
        a = self.app
        self.items = [
            Item("SINGLE PLAYER", on_select=lambda: self.stack.push(SingleMenu(a)),
                 hint="FLY WITH AND AGAINST BOTS"),
            Item("HOST LAN GAME", on_select=lambda: self.stack.push(HostMenu(a)),
                 hint="OTHERS JOIN YOUR GAME"),
            Item("JOIN LAN GAME", on_select=lambda: self.stack.push(JoinMenu(a)),
                 hint="FIND A GAME ON YOUR NETWORK"),
            Item("CONTROLS", on_select=lambda: self.stack.push(ControlsMenu(a))),
            Item("OPTIONS", on_select=lambda: self.stack.push(OptionsMenu(a))),
            Item("QUIT", on_select=a.quit),
        ]

    def update(self, dt):
        self.clock += dt

    def layout(self, w, h):
        gap = w // 40
        tile_w = min((w - 2 * w // 16 - 2 * gap) // 3, int(h * 0.55))
        top, bottom = int(h * 0.36), h - 95
        left = (w - 3 * tile_w - 2 * gap) // 2
        tiles = [pygame.Rect(left + i * (tile_w + gap), top, tile_w, bottom - top) for i in range(3)]
        return tiles + [pygame.Rect(w // 2 - 270 + i * 180, h - 78, 180, 30) for i in range(3)]

    def draw(self, surf):
        st = self.stack
        w, h = surf.get_size()
        art.draw_title(surf, self.title, pygame.Rect(w // 16, int(h * 0.08), w - w // 8, int(h * 0.21)), GREEN)
        self.rects = self.layout(w, h)
        for i, (it, r) in enumerate(zip(self.items, self.rects)):
            sel = i == self.selected
            col = GREEN if sel else DIM
            if i >= self.TILES:
                st.text(surf, st.font, it.label, col, r.center, "center")
                if sel:
                    pygame.draw.rect(surf, col, r, 1)
                continue
            draw_tile(surf, r, sel)
            art.draw(surf, ("single", "host", "join")[i], pygame.Rect(r.x + 20, r.y + 15, r.w - 40, r.h - 95),
                     0.6 + (self.clock * 0.8 if sel else 0.0), 1.0 if sel else 0.55)
            st.text(surf, st.font, it.label, col, (r.centerx, r.bottom - 66), "midtop")
            st.text(surf, st.small, it.hint, col, (r.centerx, r.bottom - 34), "midtop")

    def back(self):
        pass                      # the title screen is the bottom of the stack

    def footer(self):
        return "ARROWS / STICK / MOUSE: CHOOSE   ENTER / A / CLICK: SELECT"


class PanelMenu(Screen):
    """A list on the left and a turning picture on the right."""
    picture = "ship"
    caption = ""

    def __init__(self, app: App):
        super().__init__()
        self.app = app
        self.clock = 0.0

    def update(self, dt):
        self.clock += dt

    def panel(self, w: int, h: int) -> pygame.Rect:
        size = min(int(w * 0.3), h - 280)
        return pygame.Rect(w - w // 16 - size, 140, size, size)

    def layout(self, w, h):
        self.list_x = w // 16
        return super().layout(w, h)

    def draw(self, surf):
        self.list_x = surf.get_width() // 16
        super().draw(surf)
        r = self.panel(*surf.get_size())
        draw_tile(surf, r, False)
        art.draw(surf, self.picture, r.inflate(-30, -50), 0.6 + self.clock * 0.5)
        if self.caption:
            self.stack.text(surf, self.stack.small, self.caption, GREEN, (r.centerx, r.bottom - 26), "midtop")


class PilotMenu(PanelMenu):
    """Getting ready to play: who you are."""

    def pilot_items(self) -> list[Item]:
        cfg = self.app.cfg
        return [
            Item("PILOT NAME", value=lambda: cfg["player_name"],
                 on_select=lambda: self.stack.begin_text("PILOT NAME", cfg["player_name"], self.set_name)),
            Item("AIM ASSIST", value=lambda: cfg.get("aim_assist", "high").upper(), on_adjust=self.set_assist,
                 hint="Lasers fired close to an enemy bend onto it"),
        ]

    def set_assist(self, d: int):
        self.app.cfg["aim_assist"] = cycle(["off", "low", "high"], self.app.cfg.get("aim_assist", "high"), d)
        config.save(self.app.cfg)

    def set_name(self, name: str):
        self.app.cfg["player_name"] = name
        config.save(self.app.cfg)

    def port_item(self, key: str, hint: str) -> Item:
        net = self.app.cfg["net"]

        def typed(text: str):
            if text.isdigit() and 1024 <= int(text) <= 65535:
                net[key] = int(text)
                config.save(self.app.cfg)
            else:
                self.stack.notify("PORT MUST BE 1024-65535")
        return Item("PORT", value=lambda: str(net[key]), hint=hint,
                    on_select=lambda: self.stack.begin_text("UDP PORT", str(net[key]), typed, 5, allowed=""))


class SingleMenu(PilotMenu):
    title = "SINGLE PLAYER"

    def on_enter(self):
        super().on_enter()
        self.selected = next(i for i, it in enumerate(self.items) if it.label == "CHOOSE SCENARIO")

    def build(self):
        self.items = [*self.pilot_items(), spacer(),
                      Item("CHOOSE SCENARIO", on_select=self.go_on),
                      Item("BACK", on_select=self.back)]

    def go_on(self):
        self.stack.push(ScenarioMenu(self.app))


class HostMenu(SingleMenu):
    title = "HOST LAN GAME"

    def __init__(self, app: App):
        super().__init__(app)
        from ..net.discovery import local_addresses
        self.addresses = local_addresses()

    def build(self):
        super().build()
        lines = self.addresses or ["NOT CONNECTED TO A NETWORK"]
        self.items[2:2] = [
            self.port_item("port", "Friends join on this port (default 47800)"),
            spacer(),
            spacer("FRIENDS WHO DON'T SEE YOUR GAME LISTED CAN TYPE THIS ADDRESS:"),
            *(spacer(f"      {ip}") for ip in lines)]
        for it in self.items:
            if it.label == "CHOOSE SCENARIO":
                it.hint = "Opens your game: from here on, friends can join and wait"

    def go_on(self):
        if self.app.open_lobby():
            super().go_on()


class JoinMenu(PilotMenu):
    title = "JOIN LAN GAME"
    subtitle = "SEARCHING YOUR NETWORK..."
    value_x = 410

    def __init__(self, app: App):
        super().__init__(app)
        self.scanner = None
        self.scan_timer = 0.0
        self.moved = False              # until the player picks something, pick the first game

    def on_enter(self):
        if self.scanner is None:
            try:
                from ..net.discovery import LanScanner
                self.scanner = LanScanner()
            except OSError as e:
                self.subtitle = f"CAN'T SEARCH THE NETWORK ({e})"
        super().on_enter()

    def build(self):
        net = self.app.cfg["net"]
        self.caption = f"YOU FLY: {STATION_NAMES.get(net['station'], 'DART')}"
        self.picture = net["station"] if net["station"] in STATIONS else DART
        self.items = [*self.pilot_items(), *self.station_items(), spacer("GAMES ON YOUR NETWORK")]
        games = self.scanner.games() if self.scanner else []
        for (ip, port), info in games:
            humans = info.get("humans", "?")
            value = f"{humans} PILOT{'' if humans == 1 else 'S'}"
            self.items.append(Item(f"{str(info.get('name', '?'))[:12]:<12} {str(info.get('scenario', ''))[:15]}",
                                   value=lambda v=value: v,
                                   on_select=lambda a=(ip, port): self.app.join(a),
                                   hint=f"{ip}:{port}"))
        if not games:
            self.items.append(spacer("      NONE FOUND YET"))
        self.items += [
            spacer("OR TYPE THE HOST'S ADDRESS"),
            Item("ADDRESS", value=lambda: net["last_address"] or "NONE",
                 on_select=lambda: self.stack.begin_text("HOST ADDRESS", net["last_address"], self.set_address,
                                                         40, allowed=".:-"),
                 hint="The address on the host's screen, such as 192.168.1.20"),
            self.port_item("join_port", "The port on the host's screen (default 47800)"),
            Item("CONNECT", on_select=self.connect),
            Item("BACK", on_select=self.back),
        ]

    def station_items(self) -> list[Item]:
        """What to man in the game you join, whichever it turns out to be."""
        net = self.app.cfg["net"]

        def choice(label, key, names, hint):
            def adjust(d):
                net[key] = cycle(list(names), net[key], d)
                config.save(self.app.cfg)
            return Item(label, value=lambda: names.get(net[key], "-"), on_adjust=adjust, hint=hint)
        items = [choice("YOU FLY", "station", STATION_NAMES, STATION_HINTS.get(net["station"], ""))]
        if net["station"] == GUN:
            items.append(choice("TURRET", "turret", TURRET_NAMES,
                                "If there are carriers: which one, from the bow. Otherwise you get a ground gun"))
        return items

    def set_address(self, text: str):
        """Also takes address:port."""
        from ..net.client import parse_address
        net = self.app.cfg["net"]
        try:
            host, port = parse_address(text.lower(), net["join_port"])
        except ValueError:
            self.stack.notify("THAT DOESN'T LOOK LIKE AN ADDRESS")
            return
        net["last_address"], net["join_port"] = host, port
        config.save(self.app.cfg)

    def connect(self):
        from ..net.client import parse_address
        net = self.app.cfg["net"]
        if not net["last_address"]:
            self.stack.notify("TYPE THE HOST'S ADDRESS FIRST")
            return
        try:                                       # (older settings may hold address:port)
            address = parse_address(net["last_address"].lower(), net["join_port"])
        except ValueError:
            self.stack.notify("THAT DOESN'T LOOK LIKE AN ADDRESS")
            return
        self.app.join(address)

    def nav(self, direction):
        self.moved = True
        super().nav(direction)

    def update(self, dt):
        super().update(dt)
        if not self.scanner:
            return
        self.scan_timer -= dt
        if self.scan_timer <= 0:
            self.scan_timer = 1.0
            self.scanner.scan()
        if self.scanner.poll():
            old = self.current()
            self.build()
            same = [i for i, it in enumerate(self.items) if not it.spacer and
                    (it.label, it.hint) == (old.label, old.hint)]
            games = [i for i, it in enumerate(self.items) if it.on_select and it.hint and ":" in it.hint]
            if games and not self.moved:
                self.selected = games[0]
            elif same:
                self.selected = same[0]
            self._fix_selection(1)

    def on_exit(self):
        if self.scanner:
            self.scanner.close()
            self.scanner = None


class ScenarioMenu(Screen):
    """The grid of scenarios. Slots with nothing in them yet are faint frames."""
    title = "CHOOSE A SCENARIO"
    spatial = True
    COLS, ROWS = 5, 3

    def __init__(self, app: App):
        super().__init__()
        self.app = app
        self.clock = 0.0
        last = app.cfg.get("scenario")
        self.selected = next((i for i, s in enumerate(SCENARIOS) if s.id == last), 0)

    def build(self):
        self.items = [Item(s.name, on_select=lambda s=s: self.stack.push(BriefingMenu(self.app, s)), hint=s.goal)
                      for s in SCENARIOS] + [Item("BACK", on_select=self.back)]

    def update(self, dt):
        self.clock += dt

    def slots(self, w: int, h: int) -> list[pygame.Rect]:
        gap = 14
        left, top, bottom = w // 16, 128, h - 135
        tw = (w - 2 * left - (self.COLS - 1) * gap) // self.COLS
        th = (bottom - top - (self.ROWS - 1) * gap) // self.ROWS
        return [pygame.Rect(left + c * (tw + gap), top + r * (th + gap), tw, th)
                for r in range(self.ROWS) for c in range(self.COLS)]

    def layout(self, w, h):
        return self.slots(w, h)[:len(SCENARIOS)] + [pygame.Rect(w // 2 - 70, h - 78, 140, 30)]

    def draw(self, surf):
        st = self.stack
        w, h = surf.get_size()
        st.text(surf, st.big, self.title, GREEN, (w // 2, 40), "midtop")
        host = self.app.net if self.app.net_mode == "host" else None
        if host is not None:
            names = host.waiting()
            st.text(surf, st.small, f"YOUR GAME IS OPEN ON PORT {host.port}.  " +
                    (f"WAITING: {', '.join(names)}" if names else "NOBODY HAS JOINED YET"),
                    WARN if names else DIM, (w // 2, 94), "midtop")
        self.rects = self.layout(w, h)
        for r in self.slots(w, h)[len(SCENARIOS):]:
            pygame.draw.rect(surf, FAINT, r, 1)
        for i, (sc, r) in enumerate(zip(SCENARIOS, self.rects)):
            sel = i == self.selected
            col = GREEN if sel else DIM
            draw_tile(surf, r, sel)
            art.draw(surf, sc.art, pygame.Rect(r.x + 10, r.y + 6, r.w - 20, r.h - 50),
                     0.6 + (self.clock * 0.8 if sel else 0.0), 1.0 if sel else 0.55)
            st.text(surf, st.small, sc.name, col, (r.centerx, r.bottom - 42), "midtop")
            st.text(surf, st.tiny, sc.tag, WARN if sc.tag == "CO-OP" else col, (r.centerx, r.bottom - 21), "midtop")
        back = self.rects[-1]
        sel = self.selected == len(self.items) - 1
        st.text(surf, st.font, "BACK", GREEN if sel else DIM, back.center, "center")
        if sel:
            pygame.draw.rect(surf, GREEN, back, 1)
        else:
            st.text(surf, st.small, self.current().hint, GREEN, (w // 2, h - 118), "midtop")

    def back(self):
        self.app.close_lobby()
        super().back()

    def footer(self):
        return "ARROWS / STICK / MOUSE: CHOOSE   ENTER / A / CLICK: SELECT   ESC / B: BACK"


class BriefingMenu(PanelMenu):
    """One scenario: its goal, its options, and LAUNCH."""

    def __init__(self, app: App, scenario):
        super().__init__(app)
        self.scenario = scenario
        self.title, self.picture, self.caption = scenario.name, scenario.art, scenario.tag
        self.setup = load_setup(app.cfg, scenario.id)

    def on_enter(self):
        super().on_enter()
        self.selected = len(self.items) - 2         # LAUNCH

    def _choice(self, label, name, choices, show=str, hint="") -> Item:
        def adjust(d):
            setattr(self.setup, name, cycle(choices, getattr(self.setup, name), d))
        return Item(label, value=lambda: show(getattr(self.setup, name)), on_adjust=adjust, hint=hint)

    def option(self, name: str) -> Item:
        coop = self.setup.is_coop
        hosting = self.app.net_mode == "host"
        if name == "player_team":
            return self._choice("YOUR TEAM", name, [1, 2], TEAM_NAMES.get)
        if name == "station":
            return self._choice("YOU FLY", name, STATIONS, STATION_NAMES.get,
                                STATION_HINTS.get(self.setup.station, ""))
        if name == "turret":
            return self._choice("TURRET", name, [1, 2, 3], TURRET_NAMES.get, TURRET_HINT)
        if name == "bots":
            return self._choice("BOTS", name, list(range(0 if hosting else 1, MAX_SHIPS)),
                                hint="Up to 7, for 8 ships in all" +
                                (". Friends take their places when it's full" if hosting else ""))
        if name == "wingmen":
            return self._choice("WINGMEN", name, list(range(MAX_SHIPS)),
                                hint="Bots on your side" + (". Each friend who joins replaces one" if hosting else ""))
        if name == "enemies":
            return self._choice("ENEMIES", name, list(range(1, MAX_SHIPS + 1)), hint="Enemy pilots")
        if name == "difficulty":
            return self._choice("ENEMY LEVEL" if coop else "BOT LEVEL", name, DIFFICULTY_CHOICES,
                                DIFFICULTY_NAMES.get, "TARGET DRONES don't shoot back: good for practice")
        if name == "score_limit":
            return self._choice("SCORE LIMIT", name, SCORE_CHOICES, lambda v: str(v) if v else "NONE",
                                "Kills to win: pilots and ground guns" +
                                (" (whole team)" if self.setup.mode == TEAMS else ""))
        if name == "time_limit_min":
            return self._choice("TIME LIMIT", name, TIME_CHOICES, lambda v: f"{v} MIN" if v else "NONE",
                                "When time runs out, the most kills wins")
        if name == "powerups":
            return self._choice("POWER-UPS", name, [False, True], on_off,
                                "Pickups over the base: shield recharge, rapid fire, missile reload")
        raise ValueError(f"no menu item for the option {name!r}")

    def build(self):
        shown = [name for name in self.scenario.options
                 if name != "turret" or (self.setup.station == GUN and self.scenario.capitals)]
        self.items = [self.option(name) for name in shown]
        self.items += [spacer(), Item("LAUNCH", on_select=self.launch), Item("BACK", on_select=self.back)]

    def draw(self, surf):
        # While you're choosing what to fly, that's what the picture shows.
        choosing = self.current().label == "YOU FLY"
        self.picture = self.setup.station if choosing else self.scenario.art
        self.caption = STATION_NAMES[self.setup.station] if choosing else self.scenario.tag
        super().draw(surf)
        st = self.stack
        st.text(surf, st.small, self.scenario.goal, GREEN, (surf.get_width() // 2, 100), "midtop")

    def _remember(self):
        remember(self.app.cfg, self.setup)
        config.save(self.app.cfg)

    def launch(self):
        self._remember()
        self.app.start_match(self.setup)

    def back(self):
        self._remember()
        super().back()


class ConnectingMenu(Screen):
    """Joining: looking for the host, then perhaps waiting for it to start a match."""

    def __init__(self, app: App, session):
        super().__init__()
        self.app = app
        self.session = session

    def build(self):
        s = self.session
        if s.status == "waiting":
            self.title = "WAITING FOR THE HOST"
            self.subtitle = f"{s.host} IS CHOOSING A SCENARIO"
        else:
            self.title = "CONNECTING"
            self.subtitle = f"{s.address[0]}:{s.address[1]}"
        self.items = [Item("LEAVE" if s.status == "waiting" else "CANCEL", on_select=self.app.to_title)]

    def update(self, dt):
        self.build()

    def extra_lines(self):
        if self.session.status != "waiting":
            return []
        return ["", "PILOTS HERE", ""] + [f"      {n}" for n in self.session.pilots]

    def back(self):
        self.app.to_title()


class TeamMenu(Screen):
    """Joining a team game: which side? `teams` is the live ClientSession.teams getter."""
    title = "CHOOSE YOUR TEAM"

    def __init__(self, app: App, teams):
        super().__init__()
        self.app = app
        self.teams = teams

    def lineup(self, team: int) -> str:
        humans, bots = self.teams()[str(team)]
        return f"{humans} PILOT{'' if humans == 1 else 'S'}  {bots} BOT{'' if bots == 1 else 'S'}"

    def build(self):
        self.items = [
            Item(f"{TEAM_NAMES[t]} TEAM", value=lambda t=t: self.lineup(t),
                 on_select=lambda t=t: self.app.choose_team(t),
                 hint="Bots change sides to keep the teams even") for t in (1, 2)]
        self.items += [
            Item("EITHER", on_select=lambda: self.app.choose_team(0),
                 hint="Join whichever team has fewer ships"),
            spacer(),
            Item("CANCEL", on_select=self.app.to_title),
        ]

    def back(self):
        self.app.to_title()


# --------------------------------------------------------------------------
def change_scenario_item(app: App) -> Item:
    return Item("CHANGE SCENARIO", on_select=app.change_scenario,
                hint="Ends this match. Everyone connected waits while you choose" if app.net_mode == "host"
                else "Ends this match")


class PauseMenu(Screen):
    title = "PAUSED"
    closable = True

    def __init__(self, app: App):
        super().__init__()
        self.app = app

    def build(self):
        mode = getattr(self.app, "net_mode", "local")
        self.title = "PAUSED" if mode == "local" else "MENU  (THE GAME KEEPS RUNNING)"
        end = {"local": "END MATCH", "host": "END GAME FOR EVERYONE", "client": "LEAVE GAME"}[mode]
        self.items = [
            Item("RESUME", on_select=self.stack.close_all),
            Item("CONTROLS", on_select=lambda: self.stack.push(ControlsMenu(self.app))),
            Item("OPTIONS", on_select=lambda: self.stack.push(OptionsMenu(self.app))),
            Item(end, on_select=self.app.to_title),
            Item("QUIT GAME", on_select=self.app.quit),
        ]
        if mode != "client":
            self.items.insert(3, change_scenario_item(self.app))
        self.items.insert(3, Item("CHANGE STATION", on_select=lambda: self.stack.push(StationMenu(self.app)),
                                  hint="Leave your ship or gun for another: it blows up behind you"))

    def extra_lines(self):
        return [""] + scoreboard_lines(self.app.world, getattr(self.app.player, "id", 0))

    def back(self):
        self.stack.close_all()


class StationMenu(Screen):
    """In a match: one of the ships, or one of the guns."""
    title = "CHANGE STATION"
    subtitle = "WHAT YOU LEAVE IS DESTROYED"

    def __init__(self, app: App):
        super().__init__()
        self.app = app

    def update(self, dt: float):
        """In a LAN game the guns come and go while you choose."""
        name = self.current().label
        self.build()
        same = [i for i, it in enumerate(self.items) if it.selectable and it.label == name]
        self.selected = same[0] if same else min(self.selected, len(self.items) - 1)
        self._fix_selection(1)

    def go(self, gunner: bool, gun_id: int = 0, craft: str = DART):
        self.app.change_station(gunner, gun_id, craft)
        self.stack.close_all()

    def build(self):
        w, me = self.app.world, self.app.player
        self.items = [spacer(f"{c.name}:  YOU ARE HERE") if not me.gunner and me.craft == cid else
                      Item(c.name, value=lambda: "READY", on_select=lambda cid=cid: self.go(False, craft=cid),
                           hint=c.hint)
                      for cid, c in CRAFT.items()]
        for gun in gunnery.battery(w, me.team) if me.team else []:
            name = gunnery.station_name(w, gun)
            if gun.id == me.post:
                self.items.append(spacer(f"{name}:  YOU ARE HERE"))
            elif not gun.alive:
                self.items.append(spacer(f"{name}:  DESTROYED, BACK IN {math.ceil(gun.respawn_timer)}"))
            elif gun.manned_by:
                self.items.append(spacer(f"{name}:  OCCUPIED BY {w.ships[gun.manned_by].name}"))
            else:
                state = f"{100 * gun.shields / gun.spec.max_shields:.0f}%  {gun.missiles} MISSILES"
                self.items.append(Item(name, value=lambda s=state: s, on_select=lambda g=gun.id: self.go(True, g)))
        ground = next((g for g in gunnery.free_guns(w, me) if g.is_gun), None)
        if ground is not None:
            far = float(w.arena.distance(me.pos, ground.pos))
            self.items.append(Item("NEAREST GROUND GUN", value=lambda: f"{far:.0f} AWAY",
                                   on_select=lambda: self.go(True, ground.id), hint="Lasers only, and lightly built"))
        self.items += [spacer(), Item("BACK", on_select=self.back)]


class MatchOverMenu(Screen):
    title = "MATCH OVER"

    def __init__(self, app: App, over, headline: str):
        super().__init__()
        self.app = app
        self.over = over
        self.subtitle = headline

    def build(self):
        mode = getattr(self.app, "net_mode", "local")
        if mode == "client":
            self.items = [spacer("WAITING FOR THE HOST TO START THE NEXT MATCH"),
                          Item("LEAVE GAME", on_select=self.app.to_title),
                          Item("QUIT", on_select=self.app.quit)]
            return
        self.items = [
            Item("PLAY AGAIN", on_select=self.app.play_again,
                 hint="Everyone connected plays the next match" if mode == "host" else ""),
            change_scenario_item(self.app),
            Item("END GAME" if mode == "host" else "MAIN MENU", on_select=self.app.to_title),
            Item("QUIT", on_select=self.app.quit),
        ]

    def extra_lines(self):
        return [""] + scoreboard_lines(self.app.world, getattr(self.app.player, "id", 0))

    def back(self):
        self.app.to_title()


# --------------------------------------------------------------------------
RESOLUTIONS = [(1024, 576), (1280, 720), (1366, 768), (1600, 900), (1920, 1080),
               (2560, 1440), (3840, 2160)]
FPS_CHOICES = [30, 60, 75, 120, 144, 165, 240, 0]


class OptionsMenu(Screen):
    title = "OPTIONS"

    def __init__(self, app: App):
        super().__init__()
        self.app = app

    def resolutions(self) -> list[tuple[int, int]]:
        desk = self.app.desktop_size()
        out = [r for r in RESOLUTIONS if r[0] <= desk[0] and r[1] <= desk[1]] or [RESOLUTIONS[0]]
        cur = (self.v["width"], self.v["height"])
        for extra in (desk, cur):
            if extra not in out:
                out.append(extra)
        return sorted(out)

    @property
    def v(self) -> dict:
        return self.app.cfg["video"]

    def build(self):
        v, au = self.v, self.app.cfg["audio"]
        self.items = [
            Item("WINDOW SIZE", value=lambda: f"{v['width']} x {v['height']}",
                 on_adjust=self.set_resolution,
                 hint="Fullscreen always uses your screen's own resolution"),
            Item("FULLSCREEN", value=lambda: "ON" if v["fullscreen"] else "OFF",
                 on_adjust=lambda d: self.toggle("fullscreen"), hint="F11 also switches"),
            Item("PHOSPHOR GLOW", value=lambda: v["glow"].upper(),
                 on_adjust=lambda d: self.choose("glow", ["off", "low", "high"], d),
                 hint="A soft halo around the lines, like a vector monitor (costs a few ms a frame)"),
            Item("HUD STYLE", value=lambda: v["hud"].upper(),
                 on_adjust=lambda d: self.choose("hud", ["visor", "classic"], d),
                 hint="Visor: a framed gunsight with everything around it. Classic: bars and a console"),
            Item("LETTERING", value=lambda: v["text"].upper(),
                 on_adjust=lambda d: self.choose("text", ["vector", "classic"], d),
                 hint="Vector: drawn with lines like the old cabinets. Classic: an ordinary font"),
            Item("FIELD OF VIEW", value=lambda: f"{v['fov']} DEG",
                 on_adjust=lambda d: self.step("fov", d * 5, 55, 110)),
            Item("FRAME LIMIT", value=lambda: f"{v['max_fps']} FPS" if v["max_fps"] else "NONE",
                 on_adjust=lambda d: self.choose("max_fps", FPS_CHOICES, d)),
            Item("VOLUME", value=lambda: f"{round(au['volume'] * 100)}%",
                 on_adjust=self.set_volume),
            spacer(),
            Item("RESET OPTIONS", on_select=self.reset),
            Item("BACK", on_select=self.back),
        ]

    def changed(self):
        config.save(self.app.cfg)
        self.app.video_changed()

    def set_resolution(self, d: int):
        res = self.resolutions()
        cur = (self.v["width"], self.v["height"])
        i = res.index(cur) if cur in res else 0
        self.v["width"], self.v["height"] = res[(i + d) % len(res)]
        self.changed()

    def toggle(self, key: str):
        self.v[key] = not self.v[key]
        self.changed()

    def choose(self, key: str, choices: list, d: int):
        self.v[key] = cycle(choices, self.v[key], d)
        self.changed()

    def step(self, key: str, delta, lo, hi):
        self.v[key] = max(lo, min(hi, self.v[key] + delta))
        self.changed()

    def set_volume(self, d: int):
        au = self.app.cfg["audio"]
        au["volume"] = round(max(0.0, min(1.0, au["volume"] + d * 0.1)), 2)
        config.save(self.app.cfg)
        self.app.sounds.volume = au["volume"]
        self.app.sounds.play("blip")

    def reset(self):
        config.reset_section(self.app.cfg, "video")
        config.reset_section(self.app.cfg, "audio")
        self.app.sounds.volume = self.app.cfg["audio"]["volume"]
        self.changed()
        self.stack.notify("OPTIONS RESET")


class ControlsMenu(Screen):
    title = "CONTROLS"

    def __init__(self, app: App):
        super().__init__()
        self.app = app

    def build(self):
        a = self.app
        self.items = [
            Item("KEYBOARD", on_select=lambda: self.stack.push(KeyboardMenu(a))),
            Item("MOUSE", on_select=lambda: self.stack.push(MouseMenu(a))),
            Item("JOYSTICK / FLIGHT STICK", on_select=lambda: self.stack.push(JoystickMenu(a))),
            Item("GAMEPAD", on_select=lambda: self.stack.push(GamepadMenu(a))),
            spacer(),
            Item("RESET ALL CONTROLS", on_select=self.reset, hint="Restores every control setting to its default"),
            Item("BACK", on_select=self.back),
        ]

    def extra_lines(self):
        names = self.app.input.device_names()
        return ["CONNECTED: " + (", ".join(names) if names else "no joysticks or gamepads")]

    def reset(self):
        for k in ("keyboard", "mouse", "joystick", "gamepad", "invert_pitch"):
            config.reset_section(self.app.cfg, k)
        self.app.settings_changed()
        self.stack.notify("ALL CONTROLS RESET")

    def on_exit(self):
        path = config.save(self.app.cfg)
        self.stack.notify(f"SAVED TO {path}", 2.5)


# --------------------------------------------------------------------------
class KeyboardMenu(Screen):
    title = "KEYBOARD"

    def __init__(self, app: App):
        super().__init__()
        self.app = app

    @property
    def keys(self) -> dict:
        return self.app.cfg["keyboard"]

    def build(self):
        self.items = []
        for action, label in ACTION_LABELS.items():
            self.items.append(Item(
                label,
                value=lambda a=action: ", ".join(k.upper() for k in self.keys[a]) or "-",
                on_select=lambda a=action, lb=label: self.stack.begin_capture(
                    f"PRESS A KEY FOR {lb}", "key", lambda code, a=a: self.bind(a, code)),
                on_clear=lambda a=action: self.clear(a),
                hint="ENTER: ADD A KEY   BACKSPACE: CLEAR"))
        self.items += [
            spacer(),
            Item("INVERT PITCH", value=lambda: on_off(self.app.cfg["invert_pitch"]),
                 on_adjust=lambda d: self.toggle_invert(),
                 hint="OFF: W pushes the nose down, like a flight stick"),
            Item("BACK", on_select=self.back),
        ]

    def bind(self, action: str, code: int):
        name = pygame.key.name(code)
        if not name or code == pygame.K_ESCAPE:
            return
        for other, names in self.keys.items():
            if other != action and name in names:
                names.remove(name)
                self.stack.notify(f"{name.upper()} REMOVED FROM {ACTION_LABELS.get(other, other)}")
        lst = self.keys[action]
        if name not in lst:
            lst.append(name)
            del lst[:-MAX_KEYS_PER_ACTION]
        self.app.settings_changed()

    def clear(self, action: str):
        self.keys[action] = []
        self.app.settings_changed()

    def toggle_invert(self):
        self.app.cfg["invert_pitch"] = not self.app.cfg["invert_pitch"]
        self.app.settings_changed()


# --------------------------------------------------------------------------
class MouseMenu(Screen):
    title = "MOUSE"

    def __init__(self, app: App):
        super().__init__()
        self.app = app

    @property
    def m(self) -> dict:
        return self.app.cfg["mouse"]

    def _num(self, key, step, lo, hi, d):
        self.m[key] = round(min(hi, max(lo, self.m[key] + step * d)), 3)
        self.app.settings_changed()

    def _toggle(self, key):
        self.m[key] = not self.m[key]
        self.app.settings_changed()

    def build(self):
        m = self.m
        self.items = [
            Item("MOUSE FLYING", value=lambda: on_off(m["enabled"]), on_adjust=lambda d: self._toggle("enabled")),
            Item("SENSITIVITY", value=lambda: f"{m['sensitivity']:.1f}",
                 on_adjust=lambda d: self._num("sensitivity", 0.1, 0.1, 5.0, d)),
            Item("RECENTER SPEED", value=lambda: "OFF (HOLD)" if m["recenter"] == 0 else f"{m['recenter']:.2f}",
                 on_adjust=lambda d: self._num("recenter", 0.25, 0.0, 6.0, d),
                 hint="How fast the virtual stick drifts back to center. OFF: it stays put"),
            Item("DEAD ZONE", value=lambda: f"{m['deadzone']:.2f}",
                 on_adjust=lambda d: self._num("deadzone", 0.01, 0.0, 0.4, d)),
            Item("INVERT Y", value=lambda: on_off(m["invert_y"]), on_adjust=lambda d: self._toggle("invert_y"),
                 hint="OFF: moving the mouse forward raises the nose"),
            Item("LEFT-RIGHT CONTROLS", value=lambda: m["x_axis"].upper(), on_adjust=lambda d: self.swap_x()),
            Item("WHEEL = THROTTLE", value=lambda: on_off(m["wheel_throttle"]),
                 on_adjust=lambda d: self._toggle("wheel_throttle")),
            spacer(),
        ]
        for action in ("fire", "missile", "target_cycle"):
            label = ACTION_LABELS[action]
            self.items.append(Item(
                label,
                value=lambda a=action: ", ".join(MOUSE_BUTTON_NAMES.get(b, str(b)) for b in m["buttons"][a]) or "-",
                on_select=lambda a=action, lb=label: self.stack.begin_capture(
                    f"CLICK A MOUSE BUTTON FOR {lb}", "mouse", lambda b, a=a: self.bind(a, b)),
                on_clear=lambda a=action: self.clear(a),
                hint="ENTER: ADD A BUTTON   BACKSPACE: CLEAR"))
        self.items += [spacer(), Item("BACK", on_select=self.back)]

    def swap_x(self):
        self.m["x_axis"] = "roll" if self.m["x_axis"] == "yaw" else "yaw"
        self.app.settings_changed()

    def bind(self, action: str, button: int):
        if button in (4, 5):
            self.stack.notify("THE WHEEL CAN'T BE BOUND THERE")
            return
        if button in (6, 7):      # event numbering for side buttons -> get_pressed numbering
            button -= 2
        for other, lst in self.m["buttons"].items():
            if other != action and button in lst:
                lst.remove(button)
        if button not in self.m["buttons"][action]:
            self.m["buttons"][action].append(button)
        self.app.settings_changed()

    def clear(self, action: str):
        self.m["buttons"][action] = []
        self.app.settings_changed()


# --------------------------------------------------------------------------
class _StickMenu(Screen):
    """Shared code for the joystick and gamepad screens."""
    section = ""        # "joystick" or "gamepad"
    device_kind = ""
    axis_actions: tuple = ()
    button_actions: tuple = ()

    def __init__(self, app: App):
        super().__init__()
        self.app = app

    @property
    def c(self) -> dict:
        return self.app.cfg[self.section]

    def fmt_axis(self, v) -> str:
        return str(v).upper() if v not in (-1, None, "") else "NONE"

    def fmt_buttons(self, lst) -> str:
        return ", ".join(str(b).upper() for b in lst) or "-"

    def build(self):
        js = self.app.cfg["joystick"]
        self.items = [
            Item("JOYSTICKS & GAMEPADS", value=lambda: on_off(js["enabled"]),
                 on_adjust=lambda d: self.toggle_enabled()),
            Item("DEAD ZONE", value=lambda: f"{js['deadzone']:.2f}",
                 on_adjust=lambda d: self.deadzone(d), hint="Shared by joysticks and gamepads"),
            spacer("AXES  (ENTER, THEN MOVE THE STICK / LEVER)"),
        ]
        for action in self.axis_actions:
            label = action.upper() + " AXIS"
            self.items.append(Item(
                label, value=lambda a=action: self.fmt_axis(self.c["axes"].get(a, -1)),
                on_select=lambda a=action, lb=label: self.stack.begin_capture(
                    f"MOVE THE AXIS FOR {lb}", "joy_axis", lambda k, a=a: self.bind_axis(a, k), self.device_kind),
                on_clear=lambda a=action: self.bind_axis(a, -1),
                hint="ENTER: BIND   BACKSPACE: NONE"))
            self.items.append(Item(
                "  INVERT " + action.upper(), value=lambda a=action: on_off(self.c["invert"].get(a, False)),
                on_adjust=lambda d, a=action: self.toggle_invert(a)))
        self.items.append(spacer("BUTTONS  (ENTER, THEN PRESS)"))
        for action in self.button_actions:
            label = ACTION_LABELS[action]
            self.items.append(Item(
                label, value=lambda a=action: self.fmt_buttons(self.c["buttons"].get(a, [])),
                on_select=lambda a=action, lb=label: self.stack.begin_capture(
                    f"PRESS A BUTTON FOR {lb}", "joy_button", lambda k, a=a: self.bind_button(a, k),
                    self.device_kind),
                on_clear=lambda a=action: self.clear_buttons(a),
                hint="ENTER: ADD A BUTTON   BACKSPACE: CLEAR"))
        self.items += [spacer(), Item("RESET THIS PAGE", on_select=self.reset),
                       Item("BACK", on_select=self.back)]

    def toggle_enabled(self):
        js = self.app.cfg["joystick"]
        js["enabled"] = not js["enabled"]
        self.app.settings_changed()

    def deadzone(self, d):
        js = self.app.cfg["joystick"]
        js["deadzone"] = round(min(0.5, max(0.0, js["deadzone"] + 0.01 * d)), 3)
        self.app.settings_changed()

    def toggle_invert(self, action):
        self.c["invert"][action] = not self.c["invert"].get(action, False)
        self.app.settings_changed()

    def bind_axis(self, action, key):
        if key not in (-1, None):
            for other, k in self.c["axes"].items():
                if other != action and k == key:
                    self.c["axes"][other] = -1
                    self.stack.notify(f"AXIS {str(key).upper()} REMOVED FROM {other.upper()}")
        self.c["axes"][action] = key
        self.app.settings_changed()

    def bind_button(self, action, key):
        for other, lst in self.c["buttons"].items():
            if other != action and key in lst:
                lst.remove(key)
        lst = self.c["buttons"].setdefault(action, [])
        if key not in lst:
            lst.append(key)
        self.app.settings_changed()

    def clear_buttons(self, action):
        self.c["buttons"][action] = []
        self.app.settings_changed()

    def reset(self):
        config.reset_section(self.app.cfg, self.section)
        self.app.settings_changed()
        self.stack.notify("RESET TO DEFAULTS")

    def extra_lines(self):
        devs = [d for d in self.app.input.devices.values() if d.kind == self.device_kind]
        if not devs:
            return [f"NO {self.device_kind.upper()} CONNECTED"]
        lines = []
        for d in devs[:2]:
            axes = "  ".join(f"{str(k).upper()}:{d.axis(k):+.2f}" for k in d.axis_keys()[:8])
            down = [str(k).upper() for k in d.button_keys() if d.button(k)]
            lines += [f"{d.name}", f"  AXES  {axes}", f"  BUTTONS DOWN  {' '.join(down) or '-'}"]
        return lines


class JoystickMenu(_StickMenu):
    title = "JOYSTICK / FLIGHT STICK"
    section = "joystick"
    device_kind = "joystick"
    axis_actions = ("pitch", "roll", "yaw", "throttle")
    button_actions = ("fire", "missile", "target_cycle", "throttle_up", "throttle_down")

    def build(self):
        super().build()
        for it in self.items:
            if it.label == "THROTTLE AXIS":
                it.hint = "A throttle LEVER (absolute). It wakes up the first time you move it"


class GamepadMenu(_StickMenu):
    title = "GAMEPAD"
    section = "gamepad"
    device_kind = "gamepad"
    axis_actions = ("pitch", "yaw", "roll", "throttle")
    button_actions = ("fire", "missile", "target_cycle")

    def build(self):
        super().build()
        for it in self.items:
            if it.label == "THROTTLE AXIS":
                it.hint = "Push forward to speed up, back to slow down"
