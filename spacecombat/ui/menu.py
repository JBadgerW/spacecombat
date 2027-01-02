"""A small vector-style menu system.

A MenuStack holds Screens. Each Screen is a list of Items. Menus can be driven
by keyboard (arrows / Enter / Esc / Backspace), mouse (hover, click; right-click
adjusts down) or joystick (stick or d-pad, button 0 / A select, 1 / B back).

A plain Screen draws its items as a list. A screen that arranges them some
other way (tiles) overrides layout() and draw(), and gets spatial movement by
setting `spatial`: a direction then goes to the nearest item that way.

Rebinding uses a Capture: the menu waits for the next key, mouse button,
joystick button or axis movement, then hands it to a callback.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

import pygame

from ..render.vecfont import Font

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
    hint: "str | Callable[[], str]" = ""
    spacer: bool = False

    @property
    def selectable(self) -> bool:
        return not self.spacer


def spacer(label: str = "") -> Item:
    return Item(label, spacer=True)


class Screen:
    title = ""
    subtitle = ""
    shade = 190             # how dark the game behind it gets, 0..255
    closable = False        # gamepad Start closes the menu (else it selects)
    spatial = False
    list_x: int | None = None       # left edge of the list (None: centred) ...
    value_x = 380                   # ... and how far right of it the values start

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

    def nav(self, direction: str) -> None:
        """up / down / left / right, from any device."""
        if self.spatial:
            self._move_towards(direction)
        elif direction in ("up", "down"):
            self.move(-1 if direction == "up" else +1)
        else:
            self.act(direction)

    def _move_towards(self, direction: str) -> None:
        self.rects = self.layout(*self.stack.size)
        here = self.rects[self.selected]
        axis, sign = {"left": (0, -1), "right": (0, 1), "up": (1, -1), "down": (1, 1)}[direction]
        best = None
        for i, r in enumerate(self.rects):
            if r is None or not self.items[i].selectable:
                continue
            d = (r.centerx - here.centerx, r.centery - here.centery)
            if d[axis] * sign > 5:
                cost = abs(d[axis]) + 3 * abs(d[1 - axis])
                if best is None or cost < best[0]:
                    best = cost, i
        if best is not None:
            self.selected = best[1]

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

    # ---- drawing --------------------------------------------------------
    def _list_place(self, w: int, h: int) -> tuple[int, int, int]:
        """The list's left edge, top and row height."""
        n = max(1, len(self.items))
        row = max(18, min(30, (h - 230) // n))
        return (w // 2 - 320 if self.list_x is None else self.list_x,
                max(130, (h - n * row) // 2 - 20), row)

    def layout(self, w: int, h: int) -> list[pygame.Rect | None]:
        """Where each item goes on a w x h screen (None: can't be pointed at)."""
        x, y, row = self._list_place(w, h)
        return [None if it.spacer else pygame.Rect(x - 10, y + i * row - 3, self.value_x + 300, row)
                for i, it in enumerate(self.items)]

    def draw(self, surf: pygame.Surface) -> None:
        st = self.stack
        w, h = surf.get_size()
        st.text(surf, st.big, self.title, GREEN, (w // 2, 50), "midtop")
        if self.subtitle:
            st.text(surf, st.font, self.subtitle, DIM, (w // 2, 96), "midtop")
        self.rects = self.layout(w, h)
        x, y, row = self._list_place(w, h)
        for i, it in enumerate(self.items):
            sel = i == self.selected and not it.spacer
            if it.spacer:
                if it.label:
                    st.text(surf, st.small, it.label, DIM, (x, y + row // 3))
            else:
                col = GREEN if sel else DIM
                st.text(surf, st.font, ("> " if sel else "  ") + it.label, col, (x, y))
                if it.value:
                    st.text(surf, st.font, it.value(), col, (x + self.value_x, y))
            y += row
        y += 10
        for line in self.extra_lines():
            st.text(surf, st.small, line, DIM, (x, y))
            y += 18
        hint = self.current().hint if self.items else ""
        hint = hint() if callable(hint) else hint
        if hint and not st.capture:
            st.text(surf, st.small, hint, DIM, (w // 2, h - 90), "midtop")


ARROWS = {pygame.K_UP: "up", pygame.K_DOWN: "down", pygame.K_LEFT: "left", pygame.K_RIGHT: "right"}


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
        self.font = Font(20)
        self.small = Font(14)
        self.tiny = Font(11)
        self.big = Font(40, bold=True)
        self.on_close: Callable[[], None] | None = None
        self.size = (1280, 720)          # of the window, as last drawn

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

    def clear(self) -> None:
        """Drop every screen, without on_close: the game is moving on."""
        while self.screens:
            self.screens.pop().on_exit()
        self.capture = None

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
            if k in ARROWS:
                scr.nav(ARROWS[k])
            elif k == pygame.K_TAB:
                scr.move(+1)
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
            if a in ("up", "down", "left", "right"):
                scr.nav(a)
            elif a == "select" or (a == "start" and not self.screens[0].closable):
                scr.act("select")
                if not self.open:
                    return
                scr = self.screens[-1]
            elif a == "back":
                scr.back()
                if not self.open:
                    return
                scr = self.screens[-1]
            elif a == "start":
                self.close_all()
                return

    # ---- drawing --------------------------------------------------------
    def text(self, surf, font, text, color, pos, anchor="topleft"):
        img = font.render(text, True, color)
        r = img.get_rect(**{anchor: pos})
        surf.blit(img, r)
        return r

    def draw(self, surf: pygame.Surface) -> None:
        if not self.open:
            return
        w, h = self.size = surf.get_size()
        scr = self.screens[-1]
        if scr.shade:
            shade = pygame.Surface((w, h), pygame.SRCALPHA)
            shade.fill((0, 0, 0, scr.shade))
            surf.blit(shade, (0, 0))
        scr.draw(surf)
        if self.capture:
            prompt = self.capture.prompt
            if self.capture.kind == "text":
                prompt += ": " + self.capture.text + "_"
            self._banner(surf, prompt, h - 110)
            self.text(surf, self.small, "ENTER: OK   ESC: CANCEL" if self.capture.kind == "text"
                      else "ESC: CANCEL", WARN, (w // 2, h - 78), "midtop")
        elif self.message_time > 0:
            self._banner(surf, self.message, h - 140)
        self.text(surf, self.small, scr.footer(), FAINT, (w // 2, h - 30), "midtop")

    def _banner(self, surf, text: str, y: int) -> None:
        """A line that may lie over other things: on black, in a frame."""
        img = self.font.render(text, True, WARN)
        r = img.get_rect(midtop=(surf.get_width() // 2, y))
        box = r.inflate(30, 10)
        pygame.draw.rect(surf, (0, 0, 0), box)
        pygame.draw.rect(surf, WARN, box, 1)
        surf.blit(img, r)
