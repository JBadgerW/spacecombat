"""The "eagle" heads-up display: the glass of a jet fighter's gunsight.

Speed on a moving tape to the left, your target's range on one to the right
(the thick part is inside gun range), and your heading along the top, where
your target and the carriers are marked. Shields and gun heat wrap the ring, a
horizon and climb lines show which way is up, and the glass stands on a
pedestal that holds the radar.
"""
from __future__ import annotations

import math

import pygame

from ..math3d import attitude, heading_climb
from .hud import DANGER, HUD_DIM, HUD_FAINT, HUD_GREEN, WARN, scale
from .models import PALETTE
from .visor import RING, Layout, VisorHud, band, level_color, polar, solid, stroke

GLASS = [(-125, 200), (-328, 148), (-345, -252), (-225, -302), (225, -302), (345, -252), (328, 148), (125, 200)]
TAPE_TOP, TAPE_END = -124, 124              # the speed and range tapes
SPEED_X, RANGE_X = -268, 268
SPEED_SCALE = 0.95                          # design units for each unit of speed
HEADING_Y, HEADING_W, HEADING_SCALE = -244, 150, 4.6
ARC = (135.0, 45.0)                         # where the shield and heat arcs start and end


class GlassLayout(Layout):
    radar_at, radar_r = (640, -80), 68

    def build(self) -> None:
        self.pedestal = [self.foot(500, 0), self.mid(-125, 200), self.mid(125, 200), self.foot(780, 0)]
        self.frame = (self._lines([self.mid(*p) for p in GLASS], HUD_FAINT, 1.6)
                      + self._lines(self.pedestal, HUD_DIM, 1.6))
        self.ring = self._ring(RING, HUD_DIM, 1.4, 2.0)
        D, G = HUD_DIM, HUD_GREEN
        arcs = []
        for side in (-1, 1):
            arcs.append(([polar(0, 0, RING + 15, side * a) for a in range(45, 136, 3)], HUD_FAINT, 1.3))
            arcs += [([polar(0, 0, RING + 7, side * a), polar(0, 0, RING + 15, side * a)], D, 1.3) for a in ARC]
        r = RING + 20
        self.arcs = self._tile("mid", (-r, -r, 2 * r, 2 * r), arcs)
        self.tapes = (self._lines([self.mid(SPEED_X, TAPE_TOP), self.mid(SPEED_X, TAPE_END)], G, 1.5)
                      + self._lines([self.mid(RANGE_X, TAPE_TOP), self.mid(RANGE_X, TAPE_END)], G, 1.5)
                      + self._lines([self.mid(-HEADING_W, HEADING_Y), self.mid(HEADING_W, HEADING_Y)], G, 1.5))


class ScoreStrip(VisorHud):
    """For the styles without a console: the score, the time and the carriers in one
    strip along the top, with your kills and the news in the corner."""

    def draw_match_status(self, surf, world, player):
        A, rules, u = self._art(surf), world.rules, self.art.u
        limit = f"FIRST TO {rules.score_limit}" if rules.score_limit else "NO SCORE LIMIT"
        if rules.time_limit > 0:
            left = max(0.0, rules.time_limit - world.time)
            urgent = left < 30 and int(self.clock * 2) % 2 == 0
            self._put(surf, f"{int(left) // 60}:{int(left) % 60:02d}", A.head(640, 24),
                      WARN if urgent else HUD_GREEN, 13, "c")
        self._put(surf, limit, A.head(640, 43), HUD_DIM, 8.5, "c")
        for side, score, color, name in self._sides(world, player):
            align = "r" if side < 0 else "l"
            self._put(surf, score, A.head(640 + side * 52, 24), color, 17, align)
            cap = world.capital_of(1 if side < 0 else 2) if rules.capitals else None
            x, y = A.head(640 + side * 84, 18)
            if cap is not None:                          # its hull, draining toward the middle
                name, wide = cap.name if cap.alive else f"{cap.name} LOST", 150 * u
                frac = max(0.0, cap.shields / cap.spec.max_shields) if cap.alive else 0.0
                pygame.draw.rect(surf, scale(color, 0.6), (x if side > 0 else x - wide, y, wide, 8 * u), 1)
                full = (wide - 4) * frac
                pygame.draw.rect(surf, color, (x + 2 if side > 0 else x - 2 - full, y + 2, full, max(1, 8 * u - 4)))
            if name:
                self._put(surf, name, A.head(640 + side * 84, 36 if cap is not None else 24), scale(color, 0.85),
                          8.5, align)

    def _kills(self, surf, player):
        self._put(surf, f"KILLS {player.kills}   DEATHS {player.deaths}", self.art.edge(-1, 20, 24), HUD_DIM, 9.5)

    def draw_feed(self, surf):
        A = self._art(surf)
        for i, (msg, t) in enumerate(self.feed):
            self._put(surf, msg, A.edge(-1, 20, 130 + 18 * i), scale(HUD_GREEN, min(1.0, t)), 9.5)

    def _shield_numbers(self, surf, player, x):
        """Left of the ring, ending at x: shields, and under them the hull if the ship has one."""
        A = self.art
        rows = [("SHLD", player.shields, player.spec.max_shields)]
        if player.max_hull:
            rows.append(("HULL", player.hull, player.max_hull))
        for (label, left, full), y in zip(rows, (0,) if len(rows) == 1 else (-22, 16)):
            color = level_color(left / full)
            self._put(surf, math.ceil(left), A.mid(x, y), color, 15, "r")
            self._put(surf, label, A.mid(x, y + 17), scale(color, 0.75), 8.5, "r")

    def _guns_locked(self, surf, world, player):
        self._alarm(surf, f"GUNS LOCKED {self._heat_state(world, player)[1]}", self.art.mid(0, self.PULL_Y + 34),
                    DANGER, 11)


class EagleHud(ScoreStrip):
    LAYOUT = GlassLayout
    MISSILE_Y, PULL_Y = -200, 138
    TOASTS = ("mid", -165, 20)

    def _layout(self, surf, world, player, camera, poses, stick, chase):
        A = self.art
        if player.alive:                         # the glass first: the pedestal covers what's behind it
            self._glass(surf, world, player, camera, poses, stick)
        pygame.draw.polygon(surf, (0, 0, 0), A.pedestal)
        for tile in A.frame:
            self._show(surf, tile)
        self._scope(surf, world, player, camera, poses)
        self._kills(surf, player)

    def _glass(self, surf, world, player, camera, poses, stick):
        A = self.art
        for tile in (*A.tapes, A.ring, A.arcs):
            self._show(surf, tile)
        self._horizon(surf, player, camera)
        self._heading(surf, world, player, poses)
        self._speed(surf, player)
        self._range(surf, world, player, camera)
        self._around(surf, world, player)
        self._sight(surf, stick)
        self._target(surf, world, player, camera, poses)
        self._stores(surf, world, player)

    def _horizon(self, surf, player, camera):
        """The horizon, and lines 10 and 20 degrees above and below it (dashed = below)."""
        A, u = self.art, self.art.u
        heading, _ = heading_climb(player.forward)

        def spot(side, elevation):
            c = camera.to_camera(attitude(heading + side, math.radians(elevation))[2][None, :])
            if c[0, 2] <= 0.05:
                return None
            x, y = (float(v) for v in camera.project(c)[0])
            return (x, y) if abs(y - A.cy) < 210 * u and abs(x - A.cx) < 330 * u else None

        for e in (-20, -10, 0, 10, 20):
            for side in (-1, 1):
                a, b = (spot(side * s, e) for s in ((0.17, 0.34) if e == 0 else (0.17, 0.24)))
                if a is None or b is None:
                    continue
                n = 4 if e < 0 else 1
                for i in range(n):
                    t0, t1 = i / n, (i + (0.6 if n > 1 else 1.0)) / n
                    pygame.draw.aaline(surf, HUD_DIM if e == 0 else HUD_FAINT,
                                       (a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                                       (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1))
                if e:
                    self._put(surf, abs(e), (b[0] + side * 12 * u, b[1]), HUD_FAINT, 8, "c")

    def _heading(self, surf, world, player, poses):
        A, w = self.art, self._w(1.4)
        heading = math.degrees(heading_climb(player.forward)[0]) % 360
        reach = HEADING_W / HEADING_SCALE
        for t in range(5 * math.ceil((heading - reach) / 5), int(heading + reach) + 1, 5):
            x, big = (t - heading) * HEADING_SCALE, t % 10 == 0
            stroke(surf, [A.mid(x, HEADING_Y), A.mid(x, HEADING_Y - (9 if big else 5))], HUD_GREEN, w)
            if big and abs(x) < HEADING_W - 8:
                self._put(surf, f"{t % 360 // 10:02d}", A.mid(x, HEADING_Y - 17), HUD_GREEN, 9, "c")
        stroke(surf, [A.mid(-6, HEADING_Y + 11), A.mid(0, HEADING_Y + 3), A.mid(6, HEADING_Y + 11)], HUD_GREEN, w)
        for ship in world.ships.values():
            is_target = ship.id == player.target_id
            if not ship.alive or not (is_target or ship.is_capital):
                continue
            a = self._bearing(player, world.arena.delta(poses[player.id][0], poses[ship.id][0]))
            x = max(-HEADING_W - 8, min(HEADING_W + 8, a * HEADING_SCALE))
            color = PALETTE[ship.color]
            if ship.is_capital:
                solid(surf, [A.mid(x + dx, HEADING_Y + dy) for dx, dy in ((-6, 14), (6, 14), (6, 18), (-6, 18))],
                      scale(color, 0.85))
            if is_target:
                stroke(surf, [A.mid(x + dx, HEADING_Y + 9 + dy) for dx, dy in ((0, -5), (5, 0), (0, 5), (-5, 0))],
                       color, w, True)

    def _speed(self, surf, player):
        A, w = self.art, self._w(1.3)
        x, speed = SPEED_X, player.speed
        for v in range(10 * math.ceil(player.spec.min_speed / 10), int(player.spec.max_speed) + 1, 10):
            y, big = (speed - v) * SPEED_SCALE, v % 50 == 0
            if not TAPE_TOP <= y <= TAPE_END:
                continue
            stroke(surf, [A.mid(x, y), A.mid(x - (11 if big else 6), y)], HUD_GREEN, w)
            if big and abs(y) > 23:
                self._put(surf, v, A.mid(x - 16, y), HUD_DIM, 10, "r")
        box = [A.mid(x + dx, dy) for dx, dy in ((-70, -12), (-20, -12), (-8, 0), (-20, 12), (-70, 12))]
        pygame.draw.polygon(surf, (0, 0, 0), box)
        stroke(surf, box, HUD_GREEN, self._w(1.6), True)
        self._put(surf, f"{speed:.0f}", A.mid(x - 25, 0), HUD_GREEN, 13, "r")
        self._put(surf, "SPD", A.mid(x - 4, TAPE_TOP - 14), HUD_DIM, 9, "r")

    def _range(self, surf, world, player, camera):
        """The scale only, in hundreds: _target_card puts the target on it."""
        A = self.art
        self.reach = camera.view_range
        step = max(300, 300 * round(self.reach / 1800))
        for r in range(0, int(self.reach) + 1, step):
            y, big = self._range_y(r), r % (2 * step) == 0
            stroke(surf, [A.mid(RANGE_X, y), A.mid(RANGE_X + (11 if big else 6), y)], HUD_GREEN, self._w(1.3))
            if big:
                self._put(surf, r // 100, A.mid(RANGE_X + 16, y), HUD_DIM, 10)
        laser = world.kit(player).laser
        guns = laser.speed * laser.life
        stroke(surf, [A.mid(RANGE_X - 4, TAPE_END), A.mid(RANGE_X - 4, self._range_y(guns))], HUD_DIM, self._w(3.0))
        self._put(surf, "RNG", A.mid(RANGE_X + 2, TAPE_TOP - 14), HUD_DIM, 9)

    def _range_y(self, r: float) -> float:
        return TAPE_END - (TAPE_END - TAPE_TOP) * min(1.0, r / self.reach)

    def _around(self, surf, world, player):
        """Shields up the left of the ring, with the hull in a thinner arc outside them; gun heat up the right."""
        A, u = self.art, self.art.u

        def arc(side, r0, r1, frac, color):
            if frac > 0.005:
                a0 = side * ARC[0]
                solid(surf, band(A.cx, A.cy, r0 * u, r1 * u, a0, a0 + side * (ARC[1] - ARC[0]) * min(1.0, frac)), color)

        frac = player.shields / player.spec.max_shields
        arc(-1, RING + 7, RING + 13, frac, level_color(frac))
        if player.max_hull:
            arc(-1, RING + 18, RING + 21, 1.0, HUD_FAINT)
            arc(-1, RING + 18, RING + 21, player.hull / player.max_hull, level_color(player.hull / player.max_hull))
        self._shield_numbers(surf, player, -RING - 28)
        color, value = self._heat_state(world, player)
        arc(1, RING + 7, RING + 13, player.heat, color)
        self._put(surf, value, A.mid(RING + 23, 0), color, 15)
        self._put(surf, "HEAT", A.mid(RING + 23, 17), scale(color, 0.75), 8.5)

    def _stores(self, surf, world, player):
        """Lower left of the glass: missiles, and the state of the guns."""
        A, kit = self.art, world.kit(player)
        label = "TORP" if kit.ordnance == "TORPEDO" else "MSL"
        line = f"{label} {player.missiles}" if kit.missile.carried else "NO MSL"
        self._put(surf, line, A.mid(-232, 92), HUD_GREEN if player.missiles else HUD_DIM, 12)
        state, color = self._gun_state(player)
        self._put(surf, state if player.rapid > 0 and not player.overheated else f"GUNS {state}", A.mid(-232, 112), color, 12)

    def _target_card(self, surf, ship, dist, player, rel, color):
        A, u = self.art, self.art.u
        closing = -float((ship.velocity - player.velocity) @ rel) / max(dist, 1e-6)
        y = self._range_y(dist)
        x = RANGE_X
        solid(surf, [A.mid(x - 8, y), A.mid(x - 20, y - 7), A.mid(x - 20, y + 7)], color)
        text = min(y, 62)                                # clear of the name below
        self._put(surf, f"{dist:.0f}", A.mid(x - 26, text), color, 13, "r")
        self._put(surf, f"{closing:+.0f}", A.mid(x - 26, text + 17), scale(color, 0.8), 9, "r")
        self._put(surf, ship.name, A.mid(232, 95), color, 12, "r")
        self._gauge(surf, *A.mid(152, 109), 80 * u, 8 * u, ship, color)

    def _no_target(self, surf):
        self._put(surf, "NO TARGET", self.art.mid(232, 95), HUD_DIM, 11, "r")

    def _pointer(self, surf, ship, bearing, color):
        """A line out of the ring toward your target, and how many degrees to turn."""
        A, u = self.art, self.art.u
        stroke(surf, [polar(A.cx, A.cy, (RING + 26) * u, bearing), polar(A.cx, A.cy, (RING + 62) * u, bearing)],
               color, self._w(2.4))
        self._put(surf, f"{abs(bearing):.0f}", polar(A.cx, A.cy, (RING + 78) * u, bearing), color, 11, "c")

    def _threat(self, surf, a):
        self._chevrons(surf, a, RING + 17)
