"""The "deck" heads-up display: a whole cockpit.

A dashboard runs the width of the window: your own ship inside its shield ring
(the ship itself is the hull), guns and missiles, the radar, your target's wireframe as
it's really pointing, and the score. A row of caution lights above the radar
stays dark until something needs you. The glass keeps only what aiming needs.
"""
from __future__ import annotations

import math

import pygame

from ..math3d import attitude, heading_climb
from .hud import DANGER, HUD_DIM, HUD_FAINT, HUD_GREEN, WARN, pull_up, scale
from .models import CAPITAL, CRAFT_MODELS, GUN
from .visor import CRITICAL, REDLINE, RING, Layout, VisorHud, band, level_color, polar, solid, stroke

DASH = [(0, -80), (120, -120), (330, -120), (420, -164), (860, -164), (950, -120), (1160, -120), (1280, -80)]
SHIP_X, SHIP_Y = 330, -55                   # your ship, and its shield ring
LAMP_W, LAMP_Y = 62, -152
HEAT_CELLS = 14
ARC = (135.0, 45.0)                         # the shield and heat arcs on the glass


class DeckLayout(Layout):
    radar_at, radar_r = (640, -66), 60

    def build(self) -> None:
        w, h = self.size
        lip = [(0.0, self.foot(0, -80)[1]), *(self.foot(*p) for p in DASH), (float(w), self.foot(0, -80)[1])]
        self.dash = [(0, h), *lip, (w, h)]
        self.edges = self._lines(lip, HUD_DIM, 1.8) + self._lines([(x, y + 6 * self.u) for x, y in lip], HUD_FAINT, 1.2)
        self.struts = []
        for side in (-1, 1):
            for dx in (0, 12):
                self.struts += self._lines([self.foot(640 + side * (520 + dx * 0.8), -120), self.mid(side * (600 + dx), -60),
                                            self.head(640 + side * (560 + dx), 0)], HUD_FAINT, 1.4)
        self.plates = [self._tile("bottom", (x - 2, -104, 230, 98), [
            ([(x, -102), (x + 226, -102), (x + 226, -8), (x, -8), (x, -102)], HUD_FAINT, 1.3)]) for x in (238, 816)]
        self.ring = self._ring(RING, HUD_DIM, 1.4, 2.0)


class DeckHud(VisorHud):
    LAYOUT = DeckLayout
    TOASTS = ("mid", -210, 20)

    def _layout(self, surf, world, player, camera, poses, stick, chase):
        A = self.art
        self.view_R = attitude(*heading_climb(player.forward))
        if player.alive:                         # the glass first: the dash covers what's behind it
            self._show(surf, A.ring)
            self._arcs(surf, world, player)
            self._sight(surf, stick)
            self._chip(surf, -1, f"{player.speed:.0f}", "SPD", HUD_GREEN)
            self.card = None
            self._target(surf, world, player, camera, poses)
        pygame.draw.polygon(surf, (0, 0, 0), A.dash)
        for tile in (*A.edges, *A.plates, *(() if chase else A.struts)):
            self._show(surf, tile)
        self._lamps(surf, world, player)
        self._scope(surf, world, player, camera, poses)
        self._own_ship(surf, world, player)
        self._put(surf, "THR", A.foot(40, -48), HUD_DIM, 8)
        self._bar_h(surf, 76, -56, 130, 14, player.throttle if player.alive else 0.0, HUD_GREEN)
        self._put(surf, f"KILLS {player.kills}", A.foot(40, -22), HUD_DIM, 9.5)
        self._put(surf, f"DEATHS {player.deaths}", A.foot(206, -22), HUD_DIM, 9.5, "r")
        if player.alive and self.card is not None:
            self._target_plate(surf, poses, *self.card)
        elif player.alive:
            self._put(surf, "NO TARGET", A.foot(929, -55), HUD_DIM, 11, "c")

    def draw_feed(self, surf):
        A = self._art(surf)
        for i, (msg, t) in enumerate(self.feed):
            self._put(surf, msg, A.head(640, 24 + 18 * i), scale(HUD_GREEN, min(1.0, t)), 10, "c")

    def _guns_locked(self, surf, world, player):
        """A caution light says so."""

    def _bar_h(self, surf, x, y, wide, high, frac, color):
        u = self.art.u
        bx, by = self.art.foot(x, y)
        pygame.draw.rect(surf, scale(color, 0.45), (bx, by, wide * u, high * u), 1)
        pygame.draw.rect(surf, color, (bx + 2, by + 2, (wide * u - 4) * min(1.0, max(0.0, frac)), high * u - 4))

    # ---- the glass ------------------------------------------------------------
    def _arcs(self, surf, world, player):
        A, u = self.art, self.art.u
        frac = player.shields / player.spec.max_shields
        arcs = [(-1, RING + 7, RING + 11, frac, level_color(frac)),
                (1, RING + 7, RING + 11, player.heat, self._heat_state(world, player)[0])]
        if player.max_hull:
            left = player.hull / player.max_hull
            arcs.append((-1, RING + 15, RING + 17, left, level_color(left)))
        for side, r0, r1, part, color in arcs:
            if part > 0.005:
                a0 = side * ARC[0]
                solid(surf, band(A.cx, A.cy, r0 * u, r1 * u, a0, a0 + side * (ARC[1] - ARC[0]) * min(1.0, part)), color)

    def _chip(self, surf, side, value, label, color):
        """A boxed number below and beside the ring."""
        A, u = self.art, self.art.u
        x, y = A.mid(side * 166, 74)
        box = pygame.Rect(0, 0, 68 * u, 28 * u)
        box.center = (x, y)
        pygame.draw.rect(surf, color, box, max(1, round(1.5 * u)))
        self._put(surf, value, (x, y), color, 15 if len(value) < 4 else 13, "c")
        self._put(surf, label, (x, y + 24 * u), scale(color, 0.8), 8.5, "c")

    def _pointer(self, surf, ship, bearing, color):
        """An arrow out of the ring toward your target."""
        A, u = self.art, self.art.u

        def at(r, a):
            return polar(A.cx, A.cy, (RING + r) * u, bearing + a)
        stroke(surf, [at(22, 0), at(58, 0)], color, self._w(2.4))
        stroke(surf, [at(48, -5), at(60, 0), at(48, 5)], color, self._w(2.4))

    def _threat(self, surf, a):
        self._chevrons(surf, a, RING + 20)

    # ---- the dash -------------------------------------------------------------
    def _lamps(self, surf, world, player):
        """Caution lights: an outline until it matters, then a solid block."""
        up, warn = player.alive, pull_up(world, player) if player.alive else ""
        lamps = [("MISSILE", up and player.incoming > 0, DANGER),
                 (warn or "PULL UP", bool(warn), WARN),
                 ("GUN HOT", up and (player.overheated or player.heat >= REDLINE), DANGER),
                 ("SHIELDS", up and player.shields <= CRITICAL * player.spec.max_shields, DANGER)]
        if player.max_hull:
            left = player.hull / player.max_hull
            lamps.append(("HULL", up and left <= 0.5, level_color(left)))
        lamps += [("LOCK", up and player.lock_progress > 0, WARN), ("RAPID", up and player.rapid > 0, WARN)]
        A, u = self.art, self.art.u
        for i, (label, lit, color) in enumerate(lamps):
            x, y = A.foot(640 + (i - (len(lamps) - 1) / 2) * LAMP_W, LAMP_Y + 8)
            box = pygame.Rect(0, 0, (LAMP_W - 5) * u, 16 * u)
            box.center = (x, y)
            pygame.draw.rect(surf, color if lit else HUD_FAINT, box, 0 if lit else 1)
            self._put(surf, label, (x, y), (0, 0, 0) if lit else HUD_FAINT, 7.4, "c")

    def _own_ship(self, surf, world, player):
        """Your ship from above inside its shields, the guns' heat and the missiles."""
        A, u = self.art, self.art.u
        frac = player.shields / player.spec.max_shields if player.alive else 0.0
        color = level_color(frac)
        x, y = A.foot(SHIP_X, SHIP_Y)
        for i in range(24):
            solid(surf, band(x, y, 39 * u, 42.5 * u, i * 15 + 2, i * 15 + 13),
                  color if (i + 0.5) / 24 < frac else HUD_FAINT)
        self._put(surf, "SHLD", A.foot(250, -90), HUD_DIM, 8)
        self._put(surf, math.ceil(player.shields), A.foot(250, -73), color, 13)
        outline = HUD_DIM
        if player.max_hull:                      # the wireframe shows the state of the hull
            left = player.hull / player.max_hull
            outline = scale(level_color(left), 0.7)
            self._put(surf, "HULL", A.foot(250, -40), HUD_DIM, 8)
            self._put(surf, math.ceil(player.hull), A.foot(250, -23), level_color(left), 13)
        if player.alive:
            model = CRAFT_MODELS[player.craft]
            k = 32 * u / max(1.0, float((model.verts[:, 0] ** 2 + model.verts[:, 2] ** 2).max()) ** 0.5)
            self._wire(surf, model, [(x + vx * k, y - vz * k) for vx, _, vz in model.verts.tolist()], outline)
        heat_color, value = self._heat_state(world, player)
        self._put(surf, "GUNS", A.foot(384, -90), HUD_DIM, 8)
        self._put(surf, value, A.foot(454, -90), heat_color, 11, "r")
        for i in range(HEAT_CELLS):
            on = (i + 0.5) / HEAT_CELLS < player.heat
            bx, by = A.foot(384 + i * 5, -78)
            pygame.draw.rect(surf, heat_color if on else scale(DANGER, 0.35) if i >= REDLINE * HEAT_CELLS else HUD_FAINT,
                             (bx, by, max(1, 3.6 * u), 12 * u))
        kit = world.kit(player)
        carried = kit.missile.carried
        self._put(surf, kit.ordnance if carried else "NO MISSILES", A.foot(384, -51), HUD_DIM, 8)
        pitch = min(19.0, 76.0 / max(1, carried))
        for i in range(carried):
            self._missile_icon(surf, A.foot(391 + i * pitch, -28), min(1.0, pitch / 17.0), i < player.missiles)

    @staticmethod
    def _wire(surf, model, pts, color):
        for a, b in model.edges.tolist():
            pygame.draw.aaline(surf, color, pts[a], pts[b])

    def _target_card(self, surf, ship, dist, player, rel, color):
        """Its range goes on the glass; the rest waits for the dash to be drawn."""
        self._chip(surf, 1, f"{dist:.0f}", "TGT RNG", color)
        self.card = (ship, dist, -float((ship.velocity - player.velocity) @ rel) / max(dist, 1e-6), color)

    def _target_plate(self, surf, poses, ship, dist, closing, color):
        """Your target, turned as it is seen from where you are heading."""
        A, u = self.art, self.art.u
        model = (CAPITAL if ship.is_capital else GUN if ship.is_gun or ship.is_turret else CRAFT_MODELS[ship.craft])
        v = model.verts @ poses[ship.id][1] @ self.view_R.T
        k = 40 * u / max(1.0, float((model.verts ** 2).sum(axis=1).max()) ** 0.5)
        x, y = A.foot(862, -48)
        self._wire(surf, model, [(x + vx * k, y - vy * k) for vx, vy, _ in v.tolist()], color)
        self._put(surf, ship.name, A.foot(1032, -88), color, 13 if len(ship.name) < 9 else 10, "r")
        self._put(surf, f"RNG {dist:.0f}", A.foot(1032, -66), HUD_DIM, 10, "r")
        self._put(surf, f"{'CLOSE' if closing >= 0 else 'OPEN'} {abs(closing):.0f}", A.foot(1032, -48), HUD_DIM, 10, "r")
        self._gauge(surf, *A.foot(924, -32), 108 * u, 10 * u, ship, color)

    def _no_target(self, surf):
        """The dash says so."""

    def draw_match_status(self, surf, world, player):
        A, rules = self._art(surf), world.rules
        if rules.time_limit > 0:
            left = max(0.0, rules.time_limit - world.time)
            urgent = left < 30 and int(self.clock * 2) % 2 == 0
            self._put(surf, f"{int(left) // 60}:{int(left) % 60:02d}", A.foot(1072, -76), WARN if urgent else HUD_GREEN, 11)
        limit = f"FIRST TO {rules.score_limit}" if rules.score_limit else "NO SCORE LIMIT"
        self._put(surf, limit, A.foot(1246, -74), HUD_DIM, 8, "r")
        for side, score, color, name in self._sides(world, player):
            y = -48 if side < 0 else -22
            self._put(surf, name or ("RED" if side < 0 else "BLUE"), A.foot(1072, y), color, 9.5)
            cap = world.capital_of(1 if side < 0 else 2) if rules.capitals else None
            self._put(surf, score, A.foot(1246 if cap is None else 1142, y), color, 13, "r")
            if cap is not None:
                self._bar_h(surf, 1150, y - 5, 96, 10, cap.shields / cap.spec.max_shields if cap.alive else 0.0, color)
