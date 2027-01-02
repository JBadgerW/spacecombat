"""The "visor" heads-up display: a helmet-style HUD in the game's green.

A framed gunsight in the middle, your shields and speed on its left, gun heat
on its right, guns, radar and missiles on a console below it, and the score on
a rail along the top. Alarms are solid blocks with black lettering, so
they can't be mistaken for an enemy (enemies can be red too).

Everything is laid out for a 1280 x 720 window and scaled to the real one. The
parts that never change are drawn once per window size, smoothly, and kept; only
what moves is drawn each frame.

The other framed styles (eagle.py, halo.py, deck.py) build on this one: they give
their own Layout and override the methods that place things.
"""
from __future__ import annotations

import math

import numpy as np
import pygame

from ..math3d import heading_climb
from ..sim.aim import lead_point
from ..sim.rules import TEAMS, standings, team_scores
from .hud import DANGER, HUD_DIM, HUD_FAINT, HUD_GREEN, WALL_ON_SCOPE, WARN, Hud, pull_up, scale, scope_walls
from .models import PALETTE, POWERUP_COLORS
from .vecfont import Font

SHADE = 70                  # how much of the view shows behind the panels (255 = all of it)
SMOOTH = 3                  # the fixed parts are drawn this much bigger, then shrunk
RING = 90                   # the mouse stick's ring
FRAME_X, FRAME_Y = 248, 164 # half size of the gunsight's frame
SIDE = 274                  # shield bar and speed ladder: this far left of centre
BAR_H = 150                 # height of the shield bar and the speed ladder
ARC_X, ARC_R = 120, 180     # the gun heat arc: its centre (right of centre) and radius
RADAR_R, RADAR_Y = 74, -82  # its radius, and its centre from the bottom
SHIELD_CELLS = 16
REDLINE = 0.8               # gun heat above this is marked red
CRITICAL = 0.25             # shields at or below this turn the frame red


def polar(x: float, y: float, r: float, deg: float) -> tuple[float, float]:
    """A point r from (x, y), `deg` clockwise from straight up."""
    a = math.radians(deg)
    return x + r * math.sin(a), y - r * math.cos(a)


def heat_angle(heat: float) -> float:
    """Where a gun heat (0..1) sits on the heat arc."""
    return 118.0 - 56.0 * min(1.0, max(0.0, heat))


def stroke(surf, pts, color, width: float, closed: bool = False) -> None:
    """Joined smooth lines of any width."""
    pairs = list(zip(pts, pts[1:]))
    if closed:
        pairs.append((pts[-1], pts[0]))
    for (ax, ay), (bx, by) in pairs:
        n = math.hypot(bx - ax, by - ay)
        if width <= 1.3 or n < 1e-6:
            pygame.draw.aaline(surf, color, (ax, ay), (bx, by))
            continue
        k = (width - 1) / 2 / n                 # aalines() adds about a pixel around it
        nx, ny = -(by - ay) * k, (bx - ax) * k
        solid(surf, [(ax + nx, ay + ny), (bx + nx, by + ny), (bx - nx, by - ny), (ax - nx, ay - ny)], color)


def solid(surf, pts, color) -> None:
    pygame.draw.polygon(surf, color, pts)
    pygame.draw.aalines(surf, color, True, pts)


def band(x, y, r0, r1, a0, a1) -> list:
    """Outline of a piece of a ring."""
    n = max(2, int(abs(a1 - a0) / 4))
    angles = [a0 + (a1 - a0) * i / n for i in range(n + 1)]
    return [polar(x, y, r1, a) for a in angles] + [polar(x, y, r0, a) for a in reversed(angles)]


def level_color(frac: float) -> tuple:
    """For shields and hulls: green, then yellow, then red."""
    return HUD_GREEN if frac > 0.5 else WARN if frac > CRITICAL else DANGER


class Layout:
    """Where things go in one window size, and the tools for drawing the parts that never change."""

    radar_at, radar_r = (640, RADAR_Y), RADAR_R     # foot() units

    def __init__(self, size: tuple[int, int]):
        self.size = size
        w, h = size
        self.u = min(w / 1280.0, h / 720.0)
        self.cx, self.cy = w / 2.0, h / 2.0
        self.build()
        self.radar = self.radar_place()
        self.scope = self._scope_tile()

    def build(self) -> None:
        """Draw the style's fixed parts."""

    def radar_place(self) -> tuple[float, float]:
        return self.foot(*self.radar_at)
    # ---- design units -> pixels, by what a thing is anchored to -------------
    def mid(self, x, y):
        """From the centre of the window."""
        return self.cx + x * self.u, self.cy + y * self.u

    def head(self, x, y):
        """x as in a 1280 wide window; y from the top."""
        return self.cx + (x - 640) * self.u, y * self.u

    def foot(self, x, y):
        """x as in a 1280 wide window; y (negative) from the bottom."""
        return self.cx + (x - 640) * self.u, self.size[1] + y * self.u

    def edge(self, side, x, y):
        """x in from the window's left (side -1) or right (1) edge; y from the top, or if negative the bottom."""
        return (x * self.u if side < 0 else self.size[0] - x * self.u), (y * self.u if y >= 0 else self.size[1] + y * self.u)

    @staticmethod
    def _around(pts, pad) -> tuple:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad

    def _tile(self, anchor, rect, strokes) -> tuple[pygame.Surface, tuple[int, int]]:
        """Draw strokes (points, color, width) big, shrink them, and return
        the picture (black = clear: it's added to the view) and its place."""
        at = anchor if callable(anchor) else {"mid": self.mid, "top": self.head, "bottom": self.foot}[anchor]
        x0, y0 = at(rect[0], rect[1])
        px, py = math.floor(x0), math.floor(y0)
        w, h = math.ceil(rect[2] * self.u) + 2, math.ceil(rect[3] * self.u) + 2
        big = pygame.Surface((w * SMOOTH, h * SMOOTH))
        for pts, color, width in strokes:
            pts = [((sx - px) * SMOOTH, (sy - py) * SMOOTH) for sx, sy in (at(*p) for p in pts)]
            stroke(big, pts, color, width * max(1.0, self.u) * SMOOTH)
        return pygame.transform.smoothscale(big, (w, h)), (px, py)

    @staticmethod
    def _shade(at, pts) -> tuple[pygame.Surface, tuple[int, int]]:
        pts = [at(*p) for p in pts]
        x, y = (math.floor(min(p[i] for p in pts)) for i in (0, 1))
        w, h = (math.ceil(max(p[i] for p in pts)) - (x, y)[i] + 1 for i in (0, 1))
        layer = pygame.Surface((w, h))
        layer.fill((255, 255, 255))
        pygame.draw.polygon(layer, (SHADE, SHADE, SHADE), [(px - x, py - y) for px, py in pts])
        return layer, (x, y)

    def _lines(self, pts, color, width: float, closed: bool = False) -> list:
        """A tile for each of some long joined lines (points in pixels), so that
        adding them to the view doesn't cost a tile the size of the whole shape."""
        tiles, wide = [], width * max(1.0, self.u)
        for a, b in zip(pts, pts[1:] + (pts[:1] if closed else [])):
            x0, y0 = (math.floor(min(a[i], b[i]) - wide - 1) for i in (0, 1))
            w, h = (math.ceil(max(a[i], b[i]) + wide + 1) - (x0, y0)[i] for i in (0, 1))
            big = pygame.Surface((w * SMOOTH, h * SMOOTH))
            stroke(big, [((x - x0) * SMOOTH, (y - y0) * SMOOTH) for x, y in (a, b)], color, wide * SMOOTH)
            tiles.append((pygame.transform.smoothscale(big, (w, h)), (x0, y0)))
        return tiles

    def _ring(self, r: float, color, width: float, dash: float = 0.0):
        """A circle around the crosshair, as a tile; `dash` is the length of its dashes in degrees."""
        if dash:
            n = round(180 / dash)
            arcs = [[polar(0, 0, r, 360 * i / n + dash * k / 2) for k in range(3)] for i in range(n)]
        else:
            arcs = [[polar(0, 0, r, a) for a in range(0, 361, 3)]]
        return self._tile("mid", (-r - 4, -r - 4, 2 * r + 8, 2 * r + 8), [(a, color, width) for a in arcs])

    def _scope_tile(self):
        """The radar's rings and ticks, and the edges of what you can see."""
        D, F, r, u = HUD_DIM, HUD_FAINT, self.radar_r, self.u
        half = 37.5                                              # half of a 75 degree view
        scope = [([polar(0, 0, r, a) for a in range(0, 361, 4)], D, 1.5),
                 ([polar(0, 0, r / 2, a) for a in range(0, 361, 6)], F, 1.1)]
        for a in range(0, 360, 30):
            scope.append(([polar(0, 0, r, a), polar(0, 0, r - (7 if a % 90 == 0 else 4), a)], D, 1.1))
        for a in (-half, half):
            scope.append(([polar(0, 0, 8, a), polar(0, 0, r - 1, a)], F, 1.1))
        x0, y0 = self.radar
        return self._tile(lambda x, y: (x0 + x * u, y0 + y * u), (-r - 3, -r - 3, 2 * r + 6, 2 * r + 6), scope)


class Art(Layout):
    """The visor's fixed parts."""

    def build(self) -> None:
        G, D, F = HUD_GREEN, HUD_DIM, HUD_FAINT
        self.top = self._tile("top", (140, 0, 1000, 84), [
            ([(150, 30), (330, 30), (372, 64), (500, 64), (526, 44)], F, 1.4),
            ([(1130, 30), (950, 30), (908, 64), (780, 64), (754, 44)], F, 1.4),
            ([(470, 8), (520, 70), (760, 70), (810, 8)], D, 1.6),
            ([(512, 70), (518, 77), (762, 77), (768, 70)], F, 1.2)])
        q, m, x, y = 46, 10, FRAME_X, FRAME_Y
        corner = [[(sx * (x - q), sy * y), (sx * (x - m), sy * y), (sx * x, sy * (y - m)), (sx * x, sy * (y - q))]
                  for sx in (-1, 1) for sy in (-1, 1)]
        self.frame = {hurt: [self._tile("mid", self._around(c, 4), [(c, DANGER if hurt else G, 3.0)]) for c in corner]
                      for hurt in (False, True)}
        ticks = []
        for a in range(0, 360, 10):
            big = a % 90 == 0
            ticks.append(([polar(0, 0, RING, a), polar(0, 0, RING + (9 if big else 4), a)],
                          D if big else F, 1.6 if big else 1.3))
        for a in (45, 135, 225, 315):
            ticks.append(([polar(0, 0, RING + 14, a), polar(0, 0, RING + 34, a)], F, 1.3))
        self.ring = self._tile("mid", (-128, -128, 256, 256), ticks)
        ladder = [([(-SIDE + 11, FRAME_Y - BAR_H), (-SIDE + 11, FRAME_Y)], D, 1.4)]
        for i in range(11):
            yy = FRAME_Y - BAR_H * i / 10
            ladder.append(([(-SIDE + 11, yy), (-SIDE + (3 if i % 5 == 0 else 7), yy)], D, 1.3))
        self.ladder = self._tile("mid", (-SIDE - 2, FRAME_Y - BAR_H - 3, 18, BAR_H + 6), ladder)
        def curve(r, h0, h1):
            a0, a1 = heat_angle(h0), heat_angle(h1)
            return [polar(ARC_X, 0, r, a0 + (a1 - a0) * i / 24) for i in range(25)]
        arc = [(curve(ARC_R, 0, 1), D, 1.4), (curve(ARC_R - 6, 0, REDLINE), F, 5.0),
               (curve(ARC_R - 6, REDLINE + 0.015, 1), scale(DANGER, 0.4), 5.0)]
        for i in range(11):
            a = heat_angle(i / 10)
            arc.append(([polar(ARC_X, 0, ARC_R, a), polar(ARC_X, 0, ARC_R + (8 if i % 5 == 0 else 4), a)], D, 1.3))
        self.arc = self._tile("mid", (ARC_X + 145, -96, 48, 192), arc)
        self.rail = self._tile("bottom", (200, -168, 880, 54), [
            ([(395, -118), (428, -164), (852, -164), (885, -118)], D, 1.5),
            ([(210, -118), (395, -118)], F, 1.3), ([(885, -118), (1070, -118)], F, 1.3)])
        self.you = self._tile("bottom", (160, -102, 222, 90), [
            ([(374, -18), (374, -98), (184, -98), (168, -82), (168, -18)], F, 1.3)])
        self.card = self._tile("bottom", (898, -102, 222, 90), [
            ([(906, -18), (906, -98), (1096, -98), (1112, -82), (1112, -18)], F, 1.3)])
        # The view is darkened behind the panels, so bright towers don't hide the small lettering.
        self.shades = [self._shade(self.head, [(470, 0), (520, 70), (760, 70), (810, 0)]),
                       self._shade(self.foot, [(395, -118), (428, -164), (852, -164), (885, -118)]),
                       self._shade(self.foot, [(374, -18), (374, -98), (184, -98), (168, -82), (168, -18)]),
                       self._shade(self.foot, [(906, -18), (906, -98), (1096, -98), (1112, -82), (1112, -18)])]


class VisorHud(Hud):
    """Drop-in for Hud: the same information and messages, laid out as a visor."""

    LAYOUT = Art
    MISSILE_Y, PULL_Y = -138, 136            # where the alarms go, from the middle
    TOASTS = ("foot", -180, -20)             # measured from, the first one's height, and the step to the next

    def __init__(self):
        super().__init__()
        self.art: Layout | None = None
        self.fonts: dict = {}

    # ---- helpers ----------------------------------------------------------
    def _art(self, surf) -> Art:
        if self.art is None or self.art.size != surf.get_size():
            self.art = self.LAYOUT(surf.get_size())
            self.fonts = {}
        return self.art

    def _font(self, cap: float) -> Font:
        """The font whose capitals are `cap` design units high."""
        if cap not in self.fonts:
            u = self.art.u
            self.fonts[cap] = Font(max(9, round(cap * u / 0.66)), bold=cap >= 13 or u >= 1.4)
        return self.fonts[cap]

    def _put(self, surf, s, pos, color, cap=9.0, align="l"):
        """Text whose left end ("l"), middle ("c") or right end ("r") is at pos."""
        img = self._font(cap).render(str(s), True, color)
        r = img.get_rect()
        x, y = int(pos[0]), int(pos[1])
        if align == "c":
            r.center = (x, y)
        elif align == "r":
            r.midright = (x, y)
        else:
            r.midleft = (x, y)
        surf.blit(img, r)
        return r

    def _alarm(self, surf, s, pos, color, cap=14.0, lit=True):
        """A solid block with black lettering; between flashes, an outlined one."""
        img = self._font(cap).render(s, True, (0, 0, 0) if lit else color)
        r = img.get_rect(center=(int(pos[0]), int(pos[1])))
        box = r.inflate(int(10 * self.art.u), int(4 * self.art.u))
        pygame.draw.rect(surf, color if lit else (0, 0, 0), box)
        pygame.draw.rect(surf, color, box, max(1, round(1.4 * self.art.u)))
        surf.blit(img, r)

    @staticmethod
    def _show(surf, tile):
        surf.blit(tile[0], tile[1], special_flags=pygame.BLEND_RGB_ADD)

    def _w(self, width: float) -> float:
        return width * max(1.0, self.art.u)

    # ---- main draw ----------------------------------------------------------
    def draw(self, surf, world, player, camera, poses, fps, debug, extra=(), stick=None, chase=False):
        self._art(surf)
        self.panel_top = None
        self._layout(surf, world, player, camera, poses, stick, chase)
        self._messages(surf, world, player)
        if self.damage_flash > 0:
            k = self.damage_flash / 0.35
            pygame.draw.rect(surf, scale(DANGER, k), (0, 0, *surf.get_size()), max(1, int(10 * k)))
        if debug:
            lines = [f"FPS {fps:5.1f}",
                     f"POS {player.pos[0]:6.0f} {player.pos[1]:6.0f} {player.pos[2]:6.0f}"] + list(extra)
            for i, s in enumerate(lines):
                self.text(surf, s, (20, 60 + 18 * i), HUD_DIM)

    def _layout(self, surf, world, player, camera, poses, stick, chase):
        """Everything but the messages and alarms."""
        A = self.art
        frac = max(0.0, player.shields / player.spec.max_shields)
        for layer, place in A.shades:
            surf.blit(layer, place, special_flags=pygame.BLEND_RGB_MULT)
        self._show(surf, A.top)
        self._show(surf, A.rail)
        self._show(surf, A.you)
        self._show(surf, A.card)
        if player.alive:
            self._show(surf, A.ring)
            for corner in A.frame[frac <= CRITICAL]:
                self._show(surf, corner)
            self._sight(surf, stick)
            self._status(surf, player, frac)
            self._heat(surf, world, player)
            self._target(surf, world, player, camera, poses)
        self._weapons(surf, world, player)
        self._scope(surf, world, player, camera, poses)
        self._put(surf, "YOU", A.foot(186, -82), HUD_GREEN, 13)
        self._put(surf, f"KILLS {player.kills}", A.foot(186, -58), HUD_DIM)
        self._put(surf, f"DEATHS {player.deaths}", A.foot(186, -40), HUD_DIM)

    def _messages(self, surf, world, player):
        A = self.art
        self.draw_feed(surf)
        anchor, y0, step = self.TOASTS
        for i, (msg, _) in enumerate(self.toasts):
            x, y = getattr(A, anchor)(0 if anchor == "mid" else 640, y0 + step * i)
            self._put(surf, msg, (x, y), HUD_GREEN, 11, "c")
        if not player.alive:
            self._alarm(surf, "CHANGING STATION" if self.leaving else "DESTROYED", A.mid(0, -36), DANGER, 20)
            if self.killed_by:
                self._put(surf, f"BY {self.killed_by}", A.mid(0, -4), DANGER, 11, "c")
            self._put(surf, f"RESPAWN IN {max(0.0, player.respawn_timer):.0f}", A.mid(0, 20), HUD_GREEN, 11, "c")
            return
        if player.invulnerable > 0:
            self._put(surf, "SPAWN SHIELD", A.mid(0, 60), WARN, 11, "c")
        if player.incoming:
            self._missile_alarm(surf, world, player)
        if pull_up(world, player):
            self._alarm(surf, pull_up(world, player), A.mid(0, self.PULL_Y), WARN, 18, (self.clock % 0.4) < 0.25)
        if player.overheated:
            self._guns_locked(surf, world, player)

    def _guns_locked(self, surf, world, player):
        self._put(surf, "GUNS LOCKED", self.art.mid(0, 162), DANGER, 10, "c")

    def draw_feed(self, surf):
        A = self._art(surf)
        for i, (msg, t) in enumerate(self.feed):
            self._put(surf, msg, A.head(640, 96 + 18 * i), scale(HUD_GREEN, min(1.0, t)), 10, "c")

    # ---- the top rail ---------------------------------------------------------
    def draw_match_status(self, surf, world, player):
        A, rules = self._art(surf), world.rules
        limit = f"FIRST TO {rules.score_limit}" if rules.score_limit else "NO SCORE LIMIT"
        if rules.time_limit > 0:
            left = max(0.0, rules.time_limit - world.time)
            urgent = left < 30 and int(self.clock * 2) % 2 == 0
            self._put(surf, f"{int(left) // 60}:{int(left) % 60:02d}", A.head(640, 28),
                      WARN if urgent else HUD_GREEN, 15, "c")
            self._put(surf, limit, A.head(640, 52), HUD_DIM, 8.5, "c")
        else:
            self._put(surf, limit, A.head(640, 54), HUD_DIM, 8.5, "c")
        for side, score, color, name in self._sides(world, player):
            self._put(surf, score, A.head(640 + side * 66, 28), color, 20, "c")
            if name:
                self._put(surf, name, A.head(640 + side * 160, 47), scale(color, 0.85), 9, "r" if side < 0 else "l")
        if rules.capitals:
            for side, team in ((-1, 1), (1, 2)):
                cap = world.capital_of(team)
                if cap is not None:
                    self._hull(surf, cap, side)

    @staticmethod
    def _sides(world, player) -> list[tuple]:
        """The score race: (-1 = left or 1 = right, score, colour, name, which is "" for a team)."""
        if world.rules.mode == TEAMS:
            scores = team_scores(world)
            return [(-1, scores[1], PALETTE[1], ""), (1, scores[2], PALETTE[2], "")]
        rival = next((s for s in standings(world) if s is not player), None)
        sides = [(-1, player.kills, HUD_GREEN, "YOU")]       # you, and the best of the others
        if rival is not None:
            sides.append((1, rival.kills, PALETTE[rival.color], rival.name))
        return sides

    def _hull(self, surf, cap, side):
        """A carrier's hull, draining toward the middle of the screen."""
        A, u = self.art, self.art.u
        frac = max(0.0, cap.shields / cap.spec.max_shields) if cap.alive else 0.0
        color, width = PALETTE[cap.color], 170 * u
        x, y = A.head(640 + side * 160, 40)
        for length, thick, col in ((width, 3, scale(color, 0.3)), (width * frac, 6, color)):
            pygame.draw.rect(surf, col, (x if side > 0 else x - length, y, length, max(2, thick * u)))
        name = cap.name if cap.alive else f"{cap.name} LOST"
        self._put(surf, name, (x, y + 14 * u), scale(color, 0.85), 8.5, "l" if side > 0 else "r")

    # ---- the gunsight -----------------------------------------------------------
    def _sight(self, surf, stick):
        A = self.art
        color = WARN if self.hit_confirm > 0 else HUD_GREEN
        for a in (0, 90, 180, 270):
            stroke(surf, [polar(A.cx, A.cy, 8 * A.u, a), polar(A.cx, A.cy, 24 * A.u, a)], color, self._w(1.6))
        if self.hit_confirm > 0:                 # little "X" when your shots land
            for a in (45, 135, 225, 315):
                stroke(surf, [polar(A.cx, A.cy, 6 * A.u, a), polar(A.cx, A.cy, 13 * A.u, a)], WARN, self._w(1.6))
        pygame.draw.circle(surf, color, (A.cx, A.cy), max(1, 1.6 * A.u))
        if stick is not None and (abs(stick[0]) > 0.01 or abs(stick[1]) > 0.01):
            p = A.mid(stick[0] * RING, -stick[1] * RING)
            pygame.draw.aaline(surf, HUD_DIM, (A.cx, A.cy), p)
            pygame.draw.circle(surf, HUD_GREEN, p, 4 * A.u)

    def _status(self, surf, player, frac):
        """Left of the frame: shields above (and the hull, in a ship that has one), speed below."""
        A, u = self.art, self.art.u
        x = -SIDE - 18
        color = level_color(frac)
        self._put(surf, "SHIELD", A.mid(x, -155), HUD_DIM, 8.5, "r")
        self._put(surf, f"{math.ceil(frac * player.spec.max_shields)}", A.mid(x, -134), color, 20, "r")
        wait = player.spec.regen_delay - player.since_hit
        if frac < 1.0:
            self._put(surf, f"REGEN {math.ceil(wait)}" if wait > 0 else "CHARGING", A.mid(x, -112), HUD_DIM, 8.5, "r")
        cell = BAR_H / SHIELD_CELLS
        for i in range(SHIELD_CELLS):
            bx, by = A.mid(-SIDE, -FRAME_Y + BAR_H - (i + 1) * cell + 1.2)
            on = frac * SHIELD_CELLS > i
            pygame.draw.rect(surf, color if on else HUD_FAINT, (bx, by, 12 * u, max(1, (cell - 2.4) * u)))
        if player.max_hull:
            left = player.hull / player.max_hull
            color = level_color(left)
            self._put(surf, "HULL", A.mid(x, -84), HUD_DIM, 8.5, "r")
            self._put(surf, f"{math.ceil(player.hull)}", A.mid(x, -63), color, 20, "r")
            for part, col in ((1.0, HUD_FAINT), (left, color)):      # a thin bar beside the shields' cells
                bx, by = A.mid(-SIDE - 9, -FRAME_Y + BAR_H * (1 - part))
                pygame.draw.rect(surf, col, (bx, by, 5 * u, BAR_H * part * u))
        self._put(surf, "SPEED", A.mid(x, 25), HUD_DIM, 8.5, "r")
        self._put(surf, f"{player.speed:.0f}", A.mid(x, 46), HUD_GREEN, 20, "r")
        self._show(surf, A.ladder)
        y = FRAME_Y - BAR_H * player.throttle
        solid(surf, [A.mid(-SIDE + 9, y), A.mid(-SIDE - 4, y - 6), A.mid(-SIDE - 4, y + 6)], HUD_GREEN)

    @staticmethod
    def _heat_state(world, player) -> tuple:
        """Colour and number for the gun heat: in percent, or while the guns are
        locked the seconds until they fire again."""
        heat = min(1.0, max(0.0, player.heat))
        if player.overheated:
            return DANGER, f"{math.ceil(heat * player.cool_time(world.kit(player).laser))}S"
        return DANGER if heat >= REDLINE else WARN if heat >= 0.5 else HUD_GREEN, f"{heat * 100:.0f}"

    def _heat(self, surf, world, player):
        """Right of the frame: gun heat, climbing an arc toward the red end where
        the guns lock. While they're locked, the seconds until they fire again."""
        A, u = self.art, self.art.u
        heat, hot = min(1.0, max(0.0, player.heat)), player.overheated
        color, value = self._heat_state(world, player)
        self._show(surf, A.arc)
        x, y = A.mid(ARC_X, 0)
        a = heat_angle(heat)
        if heat > 0.005:
            solid(surf, band(x, y, (ARC_R - 8) * u, (ARC_R - 4) * u, heat_angle(0), a), color)
        solid(surf, [polar(x, y, (ARC_R - 12) * u, a), polar(x, y, (ARC_R - 28) * u, a - 2.6),
                     polar(x, y, (ARC_R - 28) * u, a + 2.6)], color)
        for mark in (0, 50, 100):
            self._put(surf, mark, A.mid(*polar(ARC_X, 0, ARC_R + 14, heat_angle(mark / 100))), HUD_DIM, 8.5)
        self._put(surf, "LOCKED" if hot else "GUN HEAT", A.mid(SIDE + 6, 110), color if hot else HUD_DIM, 8.5)
        self._put(surf, value, A.mid(SIDE + 6, 131), color, 20)

    def _missile_alarm(self, surf, world, player):
        """Range of the nearest missile, and a mark around the ring for each one
        (_threat), showing where it's coming from: up = ahead, down = behind you."""
        nearest = None
        for m in world.missiles:
            if m.target_id != player.id:
                continue
            rel = world.arena.delta(player.pos, m.pos)
            dist = float(np.linalg.norm(rel))
            nearest = dist if nearest is None else min(nearest, dist)
            self._threat(surf, self._bearing(player, rel))
        if nearest is not None:                  # flashes faster as it gets closer
            rate = 3 + 12 * max(0.0, 1 - nearest / 2000)
            self._alarm(surf, f"MISSILE {nearest:.0f}", self.art.mid(0, self.MISSILE_Y), DANGER, 14,
                        int(world.time * rate) % 2 == 0)

    def _threat(self, surf, a):
        """A missile is coming from `a` degrees to the right of straight ahead."""
        A, u = self.art, self.art.u
        solid(surf, band(A.cx, A.cy, (RING + 12) * u, (RING + 22) * u, a - 24, a + 24), DANGER)
        solid(surf, band(A.cx, A.cy, (RING + 26) * u, (RING + 32) * u, a - 16, a + 16), scale(DANGER, 0.7))

    def _chevrons(self, surf, a, r):
        """Arrowheads coming in along `a`, as _threat draws in the other styles."""
        A, u = self.art, self.art.u
        for i in range(3):
            stroke(surf, [polar(A.cx, A.cy, (r + 7 + i * 11) * u, a - 7), polar(A.cx, A.cy, (r + i * 11) * u, a),
                          polar(A.cx, A.cy, (r + 7 + i * 11) * u, a + 7)], DANGER, self._w(2.6))

    @staticmethod
    def _bearing(player, rel) -> float:
        """Degrees to turn (right = positive) to face an offset."""
        heading, _ = heading_climb(player.forward)
        a = math.degrees(math.atan2(float(rel[0]), float(rel[2])) - heading)
        return (a + 180.0) % 360.0 - 180.0

    # ---- enemies ------------------------------------------------------------------
    def _target(self, surf, world, player, camera, poses):
        """Brackets on enemies in view, and everything about your target."""
        A, u, arena = self.art, self.art.u, world.arena
        w, h = surf.get_size()
        ppos = poses[player.id][0]
        cam_off = arena.delta(camera.pos, ppos)          # non-zero in chase view
        target = world.ships.get(player.target_id)
        shown = False
        for ship in world.enemies_of(player):
            is_target = ship is target
            if ship.is_capital and not is_target:
                continue                                 # you can't miss it
            rel = arena.delta(ppos, poses[ship.id][0])
            dist = float(np.linalg.norm(rel))
            c = camera.to_camera((rel + cam_off)[None, :])[0]
            color = PALETTE[ship.color]
            if is_target:
                shown = True
                self._target_card(surf, ship, dist, player, rel, color)
            seen = dist <= camera.view_range and c[2] > camera.near
            if seen:
                x, y = (float(v) for v in camera.project(c[None, :])[0])
                seen = 0 <= x < w and 0 <= y < h
            if not seen:
                self._unseen(surf, ship, dist, self._bearing(player, rel), color, is_target, camera.view_range)
                continue
            if ship.is_capital:
                size = max(14 * u, min(220 * u, camera.focal * world.tuning.capital.length * 0.4 / c[2]))
            else:
                size = max(10 * u, min(80 * u, camera.focal * ship.spec.radius / c[2] * 1.3))
            if not is_target:
                self._corners(surf, x, y, min(size, 24 * u), scale(color, 0.6), 0.35, 1.0)
                continue
            self._corners(surf, x, y, size, color, 0.5, self._w(1.6))
            half = max(size, 26 * u)
            self._gauge(surf, x - half, y - size - 15 * u, 2 * half, 6 * u, ship, color)
            self._put(surf, ship.name, (x, y - size - 26 * u), color, 10, "c")
            self._put(surf, f"{dist:.0f}", (x, y + size + 13 * u), color, 11, "c")
            self._lock(surf, x, y, half, player.lock_progress)
            lead = lead_point(rel, ship.velocity, world.kit(player).laser.speed + player.speed)
            lc = camera.to_camera((lead + cam_off)[None, :])[0]
            if lc[2] > camera.near:
                lx, ly = (float(v) for v in camera.project(lc[None, :])[0])
                r = 7 * u
                stroke(surf, [(lx, ly - r), (lx + r, ly), (lx, ly + r), (lx - r, ly)], color, self._w(1.5), True)
                pygame.draw.circle(surf, color, (lx, ly), max(1, 1.5 * u))
        if not shown:
            self._no_target(surf)

    def _no_target(self, surf):
        self._put(surf, "NO TARGET", self.art.foot(918, -82), HUD_DIM, 11)

    def _unseen(self, surf, ship, dist, bearing, color, is_target, reach):
        """An enemy that isn't on the screen (or is beyond visual range, `reach`)."""
        if is_target:
            self._pointer(surf, ship, bearing, color)

    @staticmethod
    def _corners(surf, x, y, r, color, part, width):
        q = r * part
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            px, py = x + sx * r, y + sy * r
            stroke(surf, [(px - sx * q, py), (px, py), (px, py - sy * q)], color, width)

    @staticmethod
    def _gauge(surf, x, y, w, h, ship, color):
        """A ship's shields (or a carrier's hull), with a thin line under them for a fighter's hull."""
        frac = max(0.0, min(1.0, ship.shields / ship.spec.max_shields))
        r = pygame.Rect(int(x), int(y), int(w), max(5, int(h)))
        pygame.draw.rect(surf, scale(color, 0.55), r, 1)
        pygame.draw.rect(surf, color, (r.x + 2, r.y + 2, int((r.w - 4) * frac), r.h - 4))
        if ship.max_hull:
            for part, col in ((1.0, scale(color, 0.3)), (ship.hull / ship.max_hull, color)):
                pygame.draw.rect(surf, col, (r.x, r.bottom + 2, int(r.w * part), max(2, r.h // 3)))

    def _lock(self, surf, x, y, size, progress):
        """The points of a diamond, closing in on the target while locking; red
        when locked. Only its points, so it never strikes through the name."""
        if progress <= 0:
            return
        u = self.art.u
        locked = progress >= 1.0
        color = DANGER if locked else WARN
        q = (size + 36 * u) / 0.8 + (1.0 - progress) * 2.0 * size      # its points stop short of the text
        pts = [(x, y - q), (x + q, y), (x, y + q), (x - q, y)]
        for i, (px, py) in enumerate(pts):
            ends = [(px + (ex - px) * 0.2, py + (ey - py) * 0.2) for ex, ey in (pts[i - 1], pts[(i + 1) % 4])]
            stroke(surf, [ends[0], (px, py), ends[1]], color, self._w(2.6 if locked else 1.8))
        if locked:
            self._put(surf, "LOCK", (x, y + q + 12 * u), DANGER, 11, "c")

    def _pointer(self, surf, ship, bearing, color):
        """Beside the frame, when your target is out of view: which way to turn, and how far."""
        A, side = self.art, 1 if bearing >= 0 else -1
        x = side * (FRAME_X + (18 if side > 0 else 60))
        y = -112 if side > 0 else -24                    # clear of the heat arc / shields and speed
        for i in (0, 10):
            stroke(surf, [A.mid(x + side * i, y - 12), A.mid(x + side * (i + 10), y), A.mid(x + side * i, y + 12)],
                   color, self._w(2.4))
        self._put(surf, f"{ship.name} {abs(bearing):.0f}", A.mid(x + side * 28, y), color, 10, "l" if side > 0 else "r")

    def _target_card(self, surf, ship, dist, player, rel, color):
        A, u = self.art, self.art.u
        closing = -float((ship.velocity - player.velocity) @ rel) / max(dist, 1e-6)
        self._put(surf, ship.name, A.foot(918, -82), color, 12)
        self._put(surf, f"RANGE {dist:.0f}", A.foot(918, -61), HUD_DIM)
        self._put(surf, f"{'CLOSING' if closing >= 0 else 'OPENING'} {abs(closing):.0f}", A.foot(918, -45), HUD_DIM)
        self._gauge(surf, *A.foot(920, -34), 180 * u, 8 * u, ship, color)

    # ---- the bottom rail ------------------------------------------------------------
    def _weapons(self, surf, world, player):
        """Either side of the radar: the state of the guns, and the missiles."""
        A = self.art
        self._put(surf, "GUNS", A.foot(424, -122), HUD_DIM, 8.5)
        state, col = self._gun_state(player)
        self._put(surf, state, A.foot(466, -122), col, 9.5)
        kit = world.kit(player)
        carried = kit.missile.carried
        pitch = min(17.0, 68.0 / max(1, carried))
        self._put(surf, kit.ordnance, A.foot(788, -122), HUD_DIM, 8.5, "r")
        if not carried:
            self._put(surf, "NONE", A.foot(798, -122), HUD_DIM, 9.5)
        for i in range(carried):
            self._missile_icon(surf, A.foot(804 + i * pitch, -122), pitch / 17.0, i < player.missiles)

    def _gun_state(self, player) -> tuple:
        if player.overheated:
            return "LOCKED", DANGER
        if player.rapid > 0:                     # blinks when it's about to run out
            col = POWERUP_COLORS["rapid"]
            return f"RAPID {player.rapid:.0f}", col if player.rapid > 3 or int(self.clock * 6) % 2 else scale(col, 0.4)
        return "READY", HUD_GREEN

    def _missile_icon(self, surf, at, k, loaded):
        """k = how wide, 1 being the usual."""
        u = self.art.u
        pts = [(at[0] + dx * k * u, at[1] + dy * u) for dx, dy in
               ((0, -9), (2.6, -4), (2.6, 3), (6, 9), (-6, 9), (-2.6, 3), (-2.6, -4))]
        if loaded:
            solid(surf, pts, HUD_GREEN)
        else:
            pygame.draw.aalines(surf, HUD_DIM, True, pts)

    def _scope(self, surf, world, player, camera, poses):
        """Top-down radar, heading up. The rim is visual range; anything farther
        sits dim on the rim. Enemies are triangles, friends are dots."""
        A, u = self.art, self.art.u
        x0, y0 = A.radar
        r = A.radar_r * u
        pygame.draw.circle(surf, (0, 0, 0), (x0, y0), r)
        self._show(surf, A.scope)
        s = max(1.0, u)
        stroke(surf, [(x0, y0 - 5 * s), (x0 + 4 * s, y0 + 4 * s), (x0 - 4 * s, y0 + 4 * s)], HUD_GREEN, 1.0, True)
        if not player.alive:
            return
        ppos = poses[player.id][0]
        heading, _ = heading_climb(player.forward)
        ch, sh = math.cos(heading), math.sin(heading)
        rng = camera.view_range

        def spot(pos):
            rel = world.arena.delta(ppos, pos)
            right, ahead = rel[0] * ch - rel[2] * sh, rel[0] * sh + rel[2] * ch
            d = math.hypot(right, ahead)
            k = (r - 5 * u) / max(d, rng)
            return float(x0 + right * k), float(y0 - ahead * k), d <= rng

        for a, b in scope_walls(world.arena, ppos, heading, rng):
            k = (r - 5 * u) / rng
            pygame.draw.aaline(surf, WALL_ON_SCOPE, (x0 + a[0] * k, y0 - a[1] * k), (x0 + b[0] * k, y0 - b[1] * k))
        for pu in world.powerups:
            x, y, near = spot(pu.pos)
            if near:
                col = scale(POWERUP_COLORS[pu.kind], 0.8)
                pygame.draw.line(surf, col, (x - 2 * s, y), (x + 2 * s, y))
                pygame.draw.line(surf, col, (x, y - 2 * s), (x, y + 2 * s))
        for ship in world.ships.values():
            is_target = ship.id == player.target_id
            if ship is player or not ship.alive or ship.gunner or (ship.is_turret and not is_target):
                continue
            x, y, near = spot(poses[ship.id][0])
            if ship.is_gun and not near:
                continue                                 # guns: only the ones close by
            col = PALETTE[ship.color] if near else scale(PALETTE[ship.color], 0.5)
            if ship.is_capital:
                pygame.draw.rect(surf, col, (x - 6 * s, y - 2 * s, 12 * s, 4 * s))
            elif ship.is_gun or ship.is_turret:
                pygame.draw.rect(surf, scale(col, 0.8), (x - 1, y - 1, 3 * s, 3 * s))
            elif world.is_enemy(player, ship):
                pygame.draw.polygon(surf, col, [(x, y - 3.5 * s), (x + 3.2 * s, y + 2.6 * s), (x - 3.2 * s, y + 2.6 * s)])
            else:
                pygame.draw.circle(surf, col, (x, y), 2 * s)
            if is_target:
                pygame.draw.circle(surf, (235, 245, 240), (x, y), 7 * s, 1)
        for m in world.missiles:
            x, y, near = spot(m.pos)
            if not near:
                continue
            if m.target_id == player.id:
                pygame.draw.aaline(surf, DANGER, (x0, y0), (x, y))
                pygame.draw.circle(surf, DANGER, (x, y), 3 * s)
            else:
                pygame.draw.circle(surf, (230, 230, 230), (x, y), 1)
