"""A small vector-style menu system.

A MenuStack holds Screens. Each Screen is a list of Items. Menus can be driven
by keyboard (arrows / Enter / Esc / Backspace), mouse (hover, click; right-click
adjusts down) or joystick (stick or d-pad, button 0 / A select, 1 / B back).

Rebinding uses a Capture: the menu waits for the next key, mouse button,
joystick button or axis movement, then hands it to a callback.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import pygame

GREEN = (80, 255, 120)
DIM = (40, 130, 60)
FAINT = (25, 70, 35)
WARN = (255, 220, 70)


@dataclass
class Item:
    label: str
    value: Callable[[], str] | None = None
    on_select: Callable[[], None] | None = None
    on_adjust: Callable[[int], None] | None = None   # called with -1 / +1
    on_clear: Callable[[], None] | None = None       # Backspace / Delete
    hint: str = ""
    spacer: bool = False

    @property
    def selectable(self) -> bool:
        return not self.spacer


def spacer(label: str = "") -> Item:
    return Item(label, spacer=True)


class Screen:
    title = ""

    def __init__(self):
        self.stack: MenuStack | None = None
        self.items: list[Item] = []
        self.selected = 0
        self.rects: list[pygame.Rect] = []

    # Subclasses override build() to (re)create self.items.
    def build(self) -> None:
        pass

    def on_enter(self) -> None:
        self.build()
        self._fix_selection(1)

    def on_exit(self) -> None:
        pass

    def footer(self) -> str:
        return "ARROWS / STICK: MOVE   ENTER / A: SELECT   LEFT-RIGHT: ADJUST   ESC / B: BACK"

    def extra_lines(self) -> list[str]:
        """Live info drawn under the items (e.g. joystick axis readout)."""
        return []

    def update(self, dt: float) -> None:
        """Called every frame while this screen is on top."""

    def _fix_selection(self, direction: int) -> None:
        if not self.items or not any(i.selectable for i in self.items):
            return
        self.selected %= len(self.items)
        while not self.items[self.selected].selectable:
            self.selected = (self.selected + direction) % len(self.items)

    def move(self, d: int) -> None:
        self.selected = (self.selected + d) % len(self.items)
        self._fix_selection(d)

    def current(self) -> Item:
        return self.items[self.selected]

    def act(self, action: str) -> None:
        it = self.current()
        if action == "select":
            if it.on_select:
                it.on_select()
            elif it.on_adjust:
                it.on_adjust(+1)
        elif action in ("left", "right") and it.on_adjust:
            it.on_adjust(-1 if action == "left" else +1)
        elif action == "clear" and it.on_clear:
            it.on_clear()
        self.build()

    def back(self) -> None:
        self.stack.pop()


@dataclass
class Capture:
    """Waiting for the player to press/move something to bind."""
    prompt: str
    kind: str                       # "key", "mouse", "joy_button", "joy_axis", "text"
    callback: Callable[[object], None]
    device_kind: str = ""           # for joystick captures: "joystick" or "gamepad"
    baseline_buttons: set = field(default_factory=set)
    baseline_axes: dict = field(default_factory=dict)
    text: str = ""                  # for "text": what has been typed so far
    max_len: int = 12
    allowed: str = "-_ "            # extra characters allowed besides letters and digits


class MenuStack:
    def __init__(self, input_manager):
        self.input = input_manager
        self.screens: list[Screen] = []
        self.capture: Capture | None = None
        self.message = ""
        self.message_time = 0.0
        self.font = pygame.font.SysFont("dejavusansmono,monospace", 20)
        self.small = pygame.font.SysFont("dejavusansmono,monospace", 14)
        self.big = pygame.font.SysFont("dejavusansmono,monospace", 36, bold=True)
        self.on_close: Callable[[], None] | None = None

    @property
    def open(self) -> bool:
        return bool(self.screens)

    def push(self, screen: Screen) -> None:
        screen.stack = self
        self.screens.append(screen)
        screen.on_enter()

    def pop(self) -> None:
        if self.screens:
            self.screens.pop().on_exit()
        if self.screens:
            self.screens[-1].on_enter()
        elif self.on_close:
            self.on_close()

    def close_all(self) -> None:
        while self.screens:
            self.pop()

    def notify(self, msg: str, seconds: float = 3.0) -> None:
        self.message, self.message_time = msg, seconds

    # ---- capture --------------------------------------------------------
    def begin_capture(self, prompt: str, kind: str, callback, device_kind: str = "") -> None:
        cap = Capture(prompt, kind, callback, device_kind)
        if kind.startswith("joy"):
            devs = self._capture_devices(device_kind)
            if not devs:
                self.notify(f"NO {device_kind.upper()} CONNECTED", 3.0)
                return
            for d in devs:
                for k in d.button_keys():
                    if d.button(k):
                        cap.baseline_buttons.add((d.instance_id, k))
                for k in d.axis_keys():
                    cap.baseline_axes[(d.instance_id, k)] = d.axis(k)
        self.capture = cap

    def begin_text(self, prompt: str, initial: str, callback, max_len: int = 12,
                   allowed: str = "-_ ") -> None:
        """Let the player type a short text (letters, digits and `allowed`)."""
        self.capture = Capture(prompt, "text", callback, text=initial, max_len=max_len,
                               allowed=allowed)

    def _capture_devices(self, kind: str):
        return [d for d in self.input.devices.values() if d.kind == kind]

    def _finish_capture(self, value) -> None:
        cap, self.capture = self.capture, None
        cap.callback(value)
        if self.screens:
            self.screens[-1].build()

    def _poll_capture(self) -> None:
        cap = self.capture
        if not cap or not cap.kind.startswith("joy"):
            return
        for d in self._capture_devices(cap.device_kind):
            if cap.kind == "joy_button":
                for k in d.button_keys():
                    key = (d.instance_id, k)
                    if d.button(k):
                        if key not in cap.baseline_buttons:
                            return self._finish_capture(k)
                    else:
                        cap.baseline_buttons.discard(key)
            else:
                for k in d.axis_keys():
                    rest = cap.baseline_axes.setdefault((d.instance_id, k), d.axis(k))
                    if abs(d.axis(k) - rest) > 0.5:
                        return self._finish_capture(k)

    # ---- input ----------------------------------------------------------
    def handle_event(self, e) -> None:
        if not self.open:
            return
        if self.capture:
            if e.type == pygame.KEYDOWN and e.key == pygame.K_ESCAPE:
                self.capture = None
                self.notify("CANCELLED", 1.5)
            elif self.capture.kind == "text" and e.type == pygame.KEYDOWN:
                cap = self.capture
                if e.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                    if cap.text.strip():
                        self._finish_capture(cap.text.strip())
                elif e.key == pygame.K_BACKSPACE:
                    cap.text = cap.text[:-1]
                elif (e.unicode and (e.unicode.isalnum() or e.unicode in cap.allowed)
                      and len(cap.text) < cap.max_len):
                    cap.text += e.unicode.upper()
            elif self.capture.kind == "key" and e.type == pygame.KEYDOWN:
                self._finish_capture(e.key)
            elif self.capture.kind == "mouse" and e.type == pygame.MOUSEBUTTONDOWN:
                self._finish_capture(e.button)
            return
        scr = self.screens[-1]
        if e.type == pygame.KEYDOWN:
            k = e.key
            if k in (pygame.K_UP,):
                scr.move(-1)
            elif k in (pygame.K_DOWN, pygame.K_TAB):
                scr.move(+1)
            elif k == pygame.K_LEFT:
                scr.act("left")
            elif k == pygame.K_RIGHT:
                scr.act("right")
            elif k in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_SPACE):
                scr.act("select")
            elif k in (pygame.K_BACKSPACE, pygame.K_DELETE):
                scr.act("clear")
            elif k == pygame.K_ESCAPE:
                scr.back()
        elif e.type == pygame.MOUSEMOTION:
            for i, r in enumerate(scr.rects):
                if r and r.collidepoint(e.pos) and scr.items[i].selectable:
                    scr.selected = i
        elif e.type == pygame.MOUSEBUTTONDOWN and e.button in (1, 3):
            for i, r in enumerate(scr.rects):
                if r and r.collidepoint(e.pos) and scr.items[i].selectable:
                    scr.selected = i
                    it = scr.items[i]
                    if e.button == 3 and it.on_adjust:
                        scr.act("left")
                    else:
                        scr.act("select")
                    break

    def update(self, dt: float) -> None:
        if self.message_time > 0:
            self.message_time -= dt
        if not self.open:
            return
        self.screens[-1].update(dt)
        if not self.open:
            return
        if self.capture:
            self._poll_capture()
            self.input.nav_events(dt)      # keep nav edge state current, but ignore it
            return
        scr = self.screens[-1]
        for a in self.input.nav_events(dt):
            if a == "up":
                scr.move(-1)
            elif a == "down":
                scr.move(+1)
            elif a in ("left", "right", "select"):
                scr.act(a)
            elif a == "back":
                scr.back()
                if not self.open:
                    return
                scr = self.screens[-1]
            elif a == "start":
                self.close_all()
                return

    # ---- drawing --------------------------------------------------------
    def _blit(self, surf, font, text, color, pos, anchor="topleft"):
        img = font.render(text, True, color)
        r = img.get_rect(**{anchor: pos})
        surf.blit(img, r)
        return r

    def draw(self, surf: pygame.Surface) -> None:
        if not self.open:
            return
        w, h = surf.get_size()
        shade = pygame.Surface((w, h), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 190))
        surf.blit(shade, (0, 0))
        scr = self.screens[-1]
        self._blit(surf, self.big, scr.title, GREEN, (w // 2, 50), "midtop")
        if getattr(scr, "subtitle", ""):
            self._blit(surf, self.font, scr.subtitle, DIM, (w // 2, 96), "midtop")

        n = len(scr.items)
        row = 30 if n <= 16 else max(20, (h - 220) // n)
        y = max(140, (h - n * row) // 2 - 20)
        lx, vx = w // 2 - 320, w // 2 + 60
        scr.rects = []
        for i, it in enumerate(scr.items):
            sel = i == scr.selected and not it.spacer
            if it.spacer:
                if it.label:
                    self._blit(surf, self.small, it.label, DIM, (lx, y + row // 3))
                scr.rects.append(None)
                y += row
                continue
            col = GREEN if sel else DIM
            r = self._blit(surf, self.font, ("> " if sel else "  ") + it.label, col, (lx, y))
            if it.value:
                vr = self._blit(surf, self.font, it.value(), col, (vx, y))
                r = r.union(vr)
            scr.rects.append(r.inflate(20, 6).union(pygame.Rect(lx - 10, y - 3, vx - lx + 300, row)))
            y += row

        y += 10
        for line in scr.extra_lines():
            self._blit(surf, self.small, line, DIM, (lx, y))
            y += 18

        hint = scr.current().hint if scr.items else ""
        if self.capture:
            prompt = self.capture.prompt
            if self.capture.kind == "text":
                prompt += ": " + self.capture.text + "_"
            self._blit(surf, self.font, prompt, WARN, (w // 2, h - 110), "midtop")
            self._blit(surf, self.small, "ENTER: OK   ESC: CANCEL" if self.capture.kind == "text"
                       else "ESC: CANCEL", DIM, (w // 2, h - 80), "midtop")
        elif hint:
            self._blit(surf, self.small, hint, DIM, (w // 2, h - 90), "midtop")
        if self.message_time > 0:
            self._blit(surf, self.font, self.message, WARN, (w // 2, h - 140), "midtop")
        self._blit(surf, self.small, scr.footer(), FAINT, (w // 2, h - 30), "midtop")
