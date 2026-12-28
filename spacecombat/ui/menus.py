"""Game menus: title, match setup, pause, match over, and the Controls screens."""
from __future__ import annotations

import pygame

from .. import config
from ..match import MAX_SHIPS, MatchSetup
from ..sim.rules import TEAM_NAMES, TEAMS, standings, team_scores
from .menu import Item, Screen, spacer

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
    def start_host(self, setup: MatchSetup) -> None: ...
    def join(self, address: tuple) -> None: ...
    def choose_team(self, team: int) -> None: ...
    def play_again(self) -> None: ...
    net_mode: str          # "local", "host" or "client"


DIFFICULTY_CHOICES = ["drones", "easy", "normal", "ace"]
DIFFICULTY_NAMES = {"drones": "TARGET DRONES", "easy": "EASY", "normal": "NORMAL", "ace": "ACE"}
SCORE_CHOICES = [5, 10, 15, 20, 25, 30, 40, 50, 0]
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
    lines.append(f"{'PILOT':<14}{'TEAM':<7}{'KILLS':>6}{'DEATHS':>8}")
    for s in standings(world):
        mark = " <" if s.id == player_id else ""
        team = TEAM_NAMES.get(s.team, "")
        lines.append(f"{s.name:<14}{team:<7}{s.kills:>6}{s.deaths:>8}{mark}")
    return lines


# --------------------------------------------------------------------------
class TitleMenu(Screen):
    title = "SPACE COMBAT"
    subtitle = "A WIREFRAME DOGFIGHT IN A WRAP-AROUND ARENA"

    def __init__(self, app: App):
        super().__init__()
        self.app = app

    def build(self):
        a = self.app
        self.items = [
            Item("SINGLE PLAYER", on_select=lambda: self.stack.push(SetupMenu(a))),
            Item("HOST LAN GAME", on_select=lambda: self.stack.push(HostMenu(a)),
                 hint="Start a match others on your network can join"),
            Item("JOIN LAN GAME", on_select=lambda: self.stack.push(JoinMenu(a))),
            Item("PILOT NAME", value=lambda: a.cfg["player_name"],
                 on_select=lambda: self.stack.begin_text("PILOT NAME", a.cfg["player_name"], self.set_name)),
            Item("AIM ASSIST", value=lambda: a.cfg.get("aim_assist", "high").upper(),
                 on_adjust=lambda d: self.set_assist(d),
                 hint="Lasers fired close to an enemy bend onto it. Takes effect next match"),
            Item("CONTROLS", on_select=lambda: self.stack.push(ControlsMenu(a))),
            Item("OPTIONS", on_select=lambda: self.stack.push(OptionsMenu(a)),
                 hint="Screen, glow, lettering and sound"),
            Item("QUIT", on_select=a.quit),
        ]

    def set_assist(self, d: int):
        self.app.cfg["aim_assist"] = cycle(["off", "low", "high"], self.app.cfg.get("aim_assist", "high"), d)
        config.save(self.app.cfg)

    def set_name(self, name: str):
        self.app.cfg["player_name"] = name
        config.save(self.app.cfg)

    def back(self):
        pass                      # the title screen is the bottom of the stack

    def footer(self):
        return "ARROWS / STICK: MOVE   ENTER / A: SELECT"


class SetupMenu(Screen):
    title = "SINGLE PLAYER"

    def __init__(self, app: App):
        super().__init__()
        self.app = app
        self.setup = MatchSetup.from_cfg(app.cfg["match"])

    def _set(self, **kw):
        for k, v in kw.items():
            setattr(self.setup, k, v)

    def build(self):
        st = self.setup
        team = st.mode == TEAMS
        self.items = [
            Item("MODE", value=lambda: "TEAMS" if st.mode == TEAMS else "FREE-FOR-ALL",
                 on_adjust=lambda d: self._set(mode="ffa" if st.mode == TEAMS else TEAMS)),
        ]
        if team:
            self.items.append(Item("YOUR TEAM", value=lambda: TEAM_NAMES[st.player_team],
                                   on_adjust=lambda d: self._set(player_team=3 - st.player_team)))
        self.items += [
            Item("OPPONENTS" if not team else "BOTS", value=lambda: str(st.bots),
                 on_adjust=lambda d: self._set(bots=(st.bots - 1 + d) % (MAX_SHIPS - 1) + 1),
                 hint="Bots in the match (up to 7, for 8 ships in all)"),
            Item("DIFFICULTY", value=lambda: DIFFICULTY_NAMES[st.difficulty],
                 on_adjust=lambda d: self._set(difficulty=cycle(DIFFICULTY_CHOICES, st.difficulty, d)),
                 hint="TARGET DRONES don't shoot back: good for practice"),
            Item("TEAM BASES", value=lambda: ("ON" if st.capitals else "OFF") if team else "TEAMS ONLY",
                 on_adjust=lambda d: self._set(capitals=not st.capitals),
                 hint="Each team defends a moving carrier with turrets; destroy theirs to win"),
            Item("POWER-UPS", value=lambda: "ON" if st.powerups else "OFF",
                 on_adjust=lambda d: self._set(powerups=not st.powerups),
                 hint="Pickups over the base: shield recharge, rapid fire, missile reload"),
            Item("SCORE LIMIT", value=lambda: str(st.score_limit) if st.score_limit else "NONE",
                 on_adjust=lambda d: self._set(score_limit=cycle(SCORE_CHOICES, st.score_limit, d)),
                 hint="Kills to win: pilots and ground guns" + (" (whole team)" if team else "")),
            Item("TIME LIMIT", value=lambda: f"{st.time_limit_min} MIN" if st.time_limit_min else "NONE",
                 on_adjust=lambda d: self._set(time_limit_min=cycle(TIME_CHOICES, st.time_limit_min, d))),
            spacer(),
            Item("START MATCH", on_select=self.start),
            Item("BACK", on_select=self.back),
        ]

    def start(self):
        self.app.cfg["match"] = self.setup.to_cfg()
        config.save(self.app.cfg)
        self.app.start_match(self.setup)


class HostMenu(SetupMenu):
    title = "HOST LAN GAME"

    def build(self):
        super().build()
        for it in self.items:
            if it.label in ("OPPONENTS", "BOTS"):
                it.label = "BOTS"
                it.hint = "Bots fill the empty seats; each player who joins replaces one"
        net = self.app.cfg["net"]
        i = next(k for k, it in enumerate(self.items) if it.spacer)
        self.items.insert(i, Item("PORT", value=lambda: str(net["port"]),
                                  on_select=lambda: self.stack.begin_text(
                                      "UDP PORT", str(net["port"]), self.set_port, 5, allowed=""),
                                  hint=f"Players join on this port (default {47800})"))
        for it in self.items:
            if it.label == "START MATCH":
                it.label = "START HOSTING"

    def set_port(self, text: str):
        if text.isdigit() and 1024 <= int(text) <= 65535:
            self.app.cfg["net"]["port"] = int(text)
            config.save(self.app.cfg)
        else:
            self.stack.notify("PORT MUST BE 1024-65535")

    def start(self):
        self.app.cfg["match"] = self.setup.to_cfg()
        config.save(self.app.cfg)
        self.app.start_host(self.setup)


class JoinMenu(Screen):
    title = "JOIN LAN GAME"
    subtitle = "SEARCHING YOUR NETWORK..."

    def __init__(self, app: App):
        super().__init__()
        self.app = app
        self.scanner = None
        self.scan_timer = 0.0
        try:
            from ..net.discovery import LanScanner
            self.scanner = LanScanner()
        except OSError as e:
            self.subtitle = f"CAN'T SEARCH THE NETWORK ({e})"

    def build(self):
        self.items = []
        games = self.scanner.games() if self.scanner else []
        for (ip, port), info in games:
            label = f"{info.get('name', '?')[:12]:<12}  {info.get('mode', '')}"
            value = f"{info.get('humans', '?')} PILOTS  {info.get('ships', '?')}/{info.get('max', 8)}"
            self.items.append(Item(label, value=lambda v=value: v,
                                   on_select=lambda a=(ip, port): self.app.join(a),
                                   hint=f"{ip}:{port}"))
        if not games:
            self.items.append(spacer("NO GAMES FOUND YET"))
        last = self.app.cfg["net"].get("last_address", "")
        self.items += [
            spacer(),
            Item("ENTER ADDRESS", value=lambda: last,
                 on_select=lambda: self.stack.begin_text("HOST ADDRESS", last, self.join_typed, 40,
                                                          allowed=".:-"),
                 hint="An IP address, optionally with :port (e.g. 192.168.1.20:47800)"),
            Item("BACK", on_select=self.back),
        ]

    def join_typed(self, text: str):
        from ..net.client import parse_address
        try:
            addr = parse_address(text.lower(), self.app.cfg["net"]["port"])
        except ValueError:
            self.stack.notify("THAT DOESN'T LOOK LIKE AN ADDRESS")
            return
        self.app.cfg["net"]["last_address"] = text
        config.save(self.app.cfg)
        self.app.join(addr)

    def update(self, dt):
        if not self.scanner:
            return
        self.scan_timer -= dt
        if self.scan_timer <= 0:
            self.scan_timer = 1.0
            self.scanner.scan()
        if self.scanner.poll():
            label = self.current().label if self.items else ""
            self.build()
            for i, it in enumerate(self.items):
                if it.label == label:
                    self.selected = i
            self._fix_selection(1)

    def on_exit(self):
        if self.scanner:
            self.scanner.close()
            self.scanner = None


class ConnectingMenu(Screen):
    title = "CONNECTING"

    def __init__(self, app: App, address: tuple):
        super().__init__()
        self.app = app
        self.subtitle = f"{address[0]}:{address[1]}"

    def build(self):
        self.items = [Item("CANCEL", on_select=self.app.to_title)]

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
class PauseMenu(Screen):
    title = "PAUSED"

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

    def extra_lines(self):
        return [""] + scoreboard_lines(self.app.world, getattr(self.app.player, "id", 0))

    def back(self):
        self.stack.close_all()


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
