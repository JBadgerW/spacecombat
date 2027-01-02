"""The "halo" heads-up display: everything you need circles the crosshair.

Shields up the left, gun heat up the right, speed over the top and missiles
underneath. The outer ring is a radar for what you can't see: an arrowhead on
it is an enemy off the screen, up being ahead of you and down behind, and it
grows as they come closer. There's no console, so the whole view stays open.
"""
from __future__ import annotations

from .eagle import ScoreStrip
from .hud import DANGER, HUD_DIM, HUD_FAINT, HUD_GREEN, scale
from .visor import REDLINE, RING, Layout, band, level_color, polar, solid, stroke

CELLS, START, END = 10, 138.0, 42.0         # the shield and heat arcs: pieces, and where they start and end
R0, R1 = 100, 113                           # their inner and outer radius
RIM = 178                                   # the outer ring
SWEEP = 34.0                                # the speed arc runs this far either side of the top


def cell(side: int, i: int, part: float = 1.0) -> tuple[float, float]:
    """Where piece i of an arc starts and ends (side -1 = left, 1 = right)."""
    step = (END - START) / CELLS
    a = START + step * (i + 0.08)
    return side * a, side * (a + step * 0.84 * part)


class HaloLayout(Layout):
    radar_r = 58

    def radar_place(self):
        return self.edge(-1, 84, -96)

    def build(self) -> None:
        self.ring = self._ring(RING, HUD_FAINT, 1.3)
        self.rim = self._ring(RIM, HUD_FAINT, 1.2, 2.0)
        marks = [([polar(0, 0, 104, a) for a in range(-34, 35, 2)], HUD_DIM, 1.3)]
        for i in range(7):
            a = -SWEEP + 2 * SWEEP * i / 6
            marks.append(([polar(0, 0, 104, a), polar(0, 0, 113 if i % 3 == 0 else 109, a)], HUD_DIM, 1.3))
        self.speed = self._tile("mid", (-72, -118, 144, 36), marks)
        red = START + (END - START) * REDLINE
        self.redline = self._tile("mid", (60, -110, 50, 70), [
            ([polar(0, 0, 118, red + (END - red) * i / 8) for i in range(9)], scale(DANGER, 0.8), 2.2)])
        self.notches = [self._tile("mid", (x - 7, y - 7, 14, 14), [([polar(0, 0, RIM - 5, a), polar(0, 0, RIM + 5, a)], HUD_DIM, 1.5)])
                        for a in (0, 90, 180, 270) for x, y in [polar(0, 0, RIM, a)]]


class HaloHud(ScoreStrip):
    LAYOUT = HaloLayout
    MISSILE_Y, PULL_Y = -RIM - 26, 218
    TOASTS = ("foot", -50, -20)

    def _layout(self, surf, world, player, camera, poses, stick, chase):
        if player.alive:
            self._rings(surf, world, player, camera, poses, stick)
        self._scope(surf, world, player, camera, poses)
        self._kills(surf, player)

    def _rings(self, surf, world, player, camera, poses, stick):
        A = self.art
        for tile in (A.ring, A.rim, A.speed, A.redline, *A.notches):
            self._show(surf, tile)
        self._arcs(surf, world, player)
        self._speed(surf, player)
        self._missiles(surf, world, player)
        self._sight(surf, stick)
        self._target(surf, world, player, camera, poses)

    def _arcs(self, surf, world, player):
        A, u = self.art, self.art.u
        frac = player.shields / player.spec.max_shields
        color, value = self._heat_state(world, player)
        for side, full, col in ((-1, frac, level_color(frac)), (1, player.heat, color)):
            for i in range(CELLS):
                part = min(1.0, max(0.0, full * CELLS - i))
                if part < 1.0:
                    solid(surf, band(A.cx, A.cy, R0 * u, R1 * u, *cell(side, i)), scale(HUD_FAINT, 0.7))
                if part > 0.02:
                    solid(surf, band(A.cx, A.cy, R0 * u, R1 * u, *cell(side, i, part)), col)
        if player.max_hull:                      # a thin arc outside the shields
            left = player.hull / player.max_hull
            for part, col in ((1.0, HUD_FAINT), (left, level_color(left))):
                if part > 0.005:
                    solid(surf, band(A.cx, A.cy, (R1 + 4) * u, (R1 + 7) * u, -START, -START - (END - START) * part), col)
        self._shield_numbers(surf, player, -R1 - 14)
        self._put(surf, value, A.mid(R1 + 12, 0), color, 15)
        self._put(surf, "LOCKED" if player.overheated else "HEAT", A.mid(R1 + 12, 17), scale(color, 0.75), 8.5)

    def _speed(self, surf, player):
        A, u = self.art, self.art.u
        a = -SWEEP + 2 * SWEEP * player.throttle
        solid(surf, [polar(A.cx, A.cy, 102 * u, a), polar(A.cx, A.cy, 91 * u, a - 4), polar(A.cx, A.cy, 91 * u, a + 4)],
              HUD_GREEN)
        self._put(surf, f"{player.speed:.0f}", A.mid(0, -127), HUD_GREEN, 13, "c")

    def _missiles(self, surf, world, player):
        A, u = self.art, self.art.u
        carried = world.kit(player).missile.carried
        pitch = min(15.0, 60.0 / max(1, carried))
        for i in range(carried):
            at = polar(A.cx, A.cy, 112 * u, 180 + ((carried - 1) / 2 - i) * pitch)
            self._missile_icon(surf, at, pitch / 15.0, i < player.missiles)
        if player.rapid > 0 and not player.overheated:
            state, color = self._gun_state(player)
            self._put(surf, state, A.mid(0, 142), color, 11, "c")

    def _unseen(self, surf, ship, dist, bearing, color, is_target, reach):
        if not is_target and (dist > reach or not ship.is_fighter):
            return
        A, u = self.art, self.art.u
        near = max(0.0, 1.0 - dist / reach)
        h, half = 6 + 14 * near, 3 + 2 * near

        def head(r0, r1, a):
            return [polar(A.cx, A.cy, r0 * u, bearing), polar(A.cx, A.cy, r1 * u, bearing - a),
                    polar(A.cx, A.cy, r1 * u, bearing + a)]

        solid(surf, head(RIM - 2, RIM + h, half), color if is_target else scale(color, 0.6))
        if is_target:
            stroke(surf, head(RIM - 7, RIM + h + 5, half + 2), (235, 245, 240), self._w(1.3), True)
            x, y = polar(A.cx, A.cy, (RIM + h + 18) * u, bearing)
            align = "l" if bearing >= 0 else "r"
            self._put(surf, ship.name, (x, y), color, 11, align)
            self._put(surf, f"{dist:.0f}", (x, y + 16 * u), color, 11, align)

    def _threat(self, surf, a):
        A, u = self.art, self.art.u
        for i in range(3):
            r, w = RIM - 18 - i * 13, 16 - i * 3
            solid(surf, band(A.cx, A.cy, r * u, (r + 8) * u, a - w, a + w), scale(DANGER, 1 - 0.2 * i))

    def _target_card(self, surf, ship, dist, player, rel, color):
        A, u = self.art, self.art.u
        closing = -float((ship.velocity - player.velocity) @ rel) / max(dist, 1e-6)
        self._put(surf, ship.name, A.edge(1, 22, -80), color, 14, "r")
        self._put(surf, f"{dist:.0f}   {closing:+.0f}", A.edge(1, 22, -59), scale(color, 0.8), 10, "r")
        self._gauge(surf, *A.edge(1, 152, -46), 130 * u, 9 * u, ship, color)

    def _no_target(self, surf):
        self._put(surf, "NO TARGET", self.art.edge(1, 22, -80), HUD_DIM, 11, "r")
