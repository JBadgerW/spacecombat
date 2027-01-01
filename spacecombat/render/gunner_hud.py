"""The gunner's display: what a player in a turret or ground gun sees.

A gun-laying instrument rather than a pilot's visor: a bearing tape along the
top, an elevation scale with its stops on the left, a range scale on the right
marking what each weapon reaches, and the target's full firing solution. Below
it is the gun itself: the armour shield, the breech and grips, and the barrel
running out toward the sight, recoiling as it fires.

It's used with either HUD style, and shares the messages of the one it stands
in for. Laid out for 1280 x 720 and scaled, like the visor.
"""
from __future__ import annotations

import math

import numpy as np
import pygame

from ..math3d import heading_climb
from ..sim import gunnery
from ..sim.aim import intercept_time
from .hud import DANGER, HUD_DIM, HUD_FAINT, HUD_GREEN, WALL_ON_SCOPE, WARN, scale, scope_walls
from .models import PALETTE
from .visor import VisorHud, polar, solid, stroke

SHARED = ("clock", "toasts", "feed", "damage_flash", "hit_confirm", "killed_by", "leaving")
TAPE_W, TAPE_Y, TAPE_SPAN = 460, 112, 90.0      # bearing tape: width, height on screen, degrees shown
SCALE_X, SCALE_H = 300, 250                     # elevation and range scales: off centre, and tall
RANGE_TOP = 1800.0                              # the top of the range scale
EL_LOW, EL_HIGH = -90.0, 90.0
EL_SPAN = 50.0                                  # degrees of elevation shown at once
SCOPE_X, SCOPE_Y, SCOPE_R = 436, -84, 70
MOUNT_X, WEAPON_X, BATTERY_X = 40, 776, 1030    # left edges of the console's plates
RECOIL = 0.28                                   # seconds
THREATS = 5


def degrees_to(player, rel) -> float:
    """Compass bearing of an offset, 0..360."""
    return math.degrees(math.atan2(float(rel[0]), float(rel[2]))) % 360.0


def off_by(a: float, b: float) -> float:
    """The turn from b to a in degrees, -180..180."""
    return (a - b + 180.0) % 360.0 - 180.0


class Solution:
    """Everything the display says about one target."""

    def __init__(self, world, player, gun, stats, ship, pos, target_pos):
        rel = world.arena.delta(pos, target_pos)
        self.ship, self.rel = ship, rel
        self.range = max(1e-6, float(np.linalg.norm(rel)))
        self.closing = -float((ship.velocity - player.velocity) @ rel) / self.range
        self.bearing = degrees_to(player, rel)
        self.elevation = math.degrees(math.asin(max(-1.0, min(1.0, float(rel[1]) / self.range))))
        self.flight = intercept_time(rel, ship.velocity, stats.bolt_speed)
        self.lead = rel if self.flight is None else rel + ship.velocity * self.flight
        n = max(1e-6, float(np.linalg.norm(self.lead)))
        self.lead_angle = math.degrees(math.acos(max(-1.0, min(1.0, float(self.lead @ rel) / (n * self.range)))))
        low, high = (math.degrees(a) for a in gunnery.limits(world.tuning, gun))
        lead_el = math.degrees(math.asin(max(-1.0, min(1.0, float(self.lead[1]) / n))))
        reach = n <= stats.range + world.tuning.laser.hit_radius
        if not low <= lead_el <= high:
            self.state, self.good = "BEYOND STOPS", False
        elif ship.id == player.target_id and not world.line_clear(gunnery.muzzle(world, gun), target_pos):
            self.state, self.good = "MASKED", False
        elif not reach:
            self.state, self.good = "OUT OF RANGE", False
        else:
            self.state, self.good = "IN RANGE", True
        miss = math.acos(max(-1.0, min(1.0, float(self.lead @ player.forward) / n))) * n
        self.on = self.good and miss <= world.tuning.laser.hit_radius


class GunnerHud(VisorHud):
    def __init__(self):
        super().__init__()
        self.console = None
        self.console_size = None
        self.shades: list = []                   # behind the data blocks

    def like(self, hud) -> "GunnerHud":
        """Carry on with another HUD's messages."""
        for name in SHARED:
            setattr(self, name, getattr(hud, name))
        return self

    # ---- main draw ----------------------------------------------------------
    def draw(self, surf, world, player, camera, poses, fps, debug, extra=(), stick=None, chase=False):
        A, u = self._art(surf), self.art.u
        w, h = surf.get_size()
        gun = world.ships.get(player.post) if player.alive else None
        s = gunnery.stats(world.tuning, gun) if gun is not None else None
        if not chase:
            self._mount(surf, gun, s)
        self._plates(surf)
        for layer, place in (A.shades[0], *(self.shades if gun is not None else ())):
            surf.blit(layer, place, special_flags=pygame.BLEND_RGB_MULT)
        self._show(surf, A.top)
        if gun is not None:
            pos = poses[player.id][0]
            sol = {e.id: Solution(world, player, gun, s, e, pos, poses[e.id][0])
                   for e in world.enemies_of(player) if e.is_fighter or e.id == player.target_id}
            aim = sol.get(player.target_id)
            self._tape(surf, world, player, gun, aim, sol)
            self._elevation(surf, world, player, gun, aim)
            self._range(surf, s, aim)
            self._reticle(surf, world, player, s, camera, aim, stick)
            self._enemies(surf, world, player, camera, poses, pos, sol)
            self._solution(surf, aim)
            self._threats(surf, world, player, sol)
            self._gun_plate(surf, world, player, gun)
            self._weapons_plate(surf, world, player, gun, s)
        self._ppi(surf, world, player, camera, poses, gun, s)
        self._battery_plate(surf, world, player)

        self.draw_feed(surf)
        for i, (msg, _) in enumerate(self.toasts):
            x, y = A.foot(640, -212)
            self._put(surf, msg, (x, y - 20 * u * i), HUD_GREEN, 11, "c")
        if gun is None:
            self._waiting(surf, world, player)
        elif player.incoming:
            self._missile_alarm(surf, world, gun)
        if self.damage_flash > 0:
            k = self.damage_flash / 0.35
            pygame.draw.rect(surf, scale(DANGER, k), (0, 0, w, h), max(1, int(10 * k)))
        if debug:
            lines = [f"FPS {fps:5.1f}", f"POS {player.pos[0]:6.0f} {player.pos[1]:6.0f} {player.pos[2]:6.0f}"]
            for i, line in enumerate(lines + list(extra)):
                self.text(surf, line, (20, 60 + 18 * i), HUD_DIM)

    def draw_feed(self, surf):
        A = self._art(surf)
        for i, (msg, t) in enumerate(self.feed):
            self._put(surf, msg, A.head(640, 158 + 17 * i), scale(HUD_GREEN, min(1.0, t)), 9.5, "c")

    def _waiting(self, surf, world, player):
        A = self.art
        self._alarm(surf, "CHANGING STATION" if self.leaving else "GUN DESTROYED", A.mid(0, -36), DANGER, 20)
        if self.killed_by:
            self._put(surf, f"BY {self.killed_by}", A.mid(0, -4), DANGER, 11, "c")
        if (player.respawn_timer > 0 or gunnery.free_guns(world, player)
                or gunnery.spare_gun(world, player) is not None):
            line = f"NEXT GUN IN {math.ceil(player.respawn_timer)}"
        else:
            line = f"NO GUN IS FREE. NEXT REBUILT IN {math.ceil(gunnery.next_rebuild(world, player))}"
        self._put(surf, line, A.mid(0, 20), HUD_GREEN, 11, "c")

    # ---- the gun ------------------------------------------------------------
    def _mount(self, surf, gun, s):
        """The armour shield, and the barrel with its recoil."""
        A, u = self.art, self.art.u
        w, h = A.size
        if gun is not None:
            since = s.cooldown - gun.fire_cooldown
            kick = 26.0 * (1.0 - since / RECOIL) if gun.fire_cooldown > 0 and since < RECOIL else 0.0
            tip = 96 + kick                                    # below the sight's centre
            foot = lambda x, y: A.foot(640 + x, y)             # noqa: E731
            mid = lambda x, y: A.mid(x, y)                     # noqa: E731
            solid(surf, [mid(-9, tip), mid(9, tip), foot(27, -166), foot(-27, -166)], (0, 0, 0))
            for x0, x1, c in ((-9, -27, HUD_DIM), (-3, -9, HUD_FAINT), (3, 9, HUD_FAINT), (9, 27, HUD_DIM)):
                stroke(surf, [mid(x0, tip), foot(x1, -166)], c, self._w(1.5))
            brake = [mid(-13, tip), mid(13, tip), mid(14.5, tip + 13), mid(-14.5, tip + 13)]     # muzzle brake
            solid(surf, brake, (0, 0, 0))
            stroke(surf, brake, HUD_GREEN, self._w(1.5), True)
            stroke(surf, [mid(-13.5, tip + 6), mid(13.5, tip + 6)], HUD_DIM, self._w(1.2))
            if kick > 13:
                for a in (-50, -18, 18, 50):
                    x, y = mid(0, tip)
                    stroke(surf, [polar(x, y, 10 * u, a), polar(x, y, 30 * u, a)], WARN, self._w(1.6))
            for k in (0.35, 0.62, 0.86):                       # jacket bands
                yy = mid(0, tip)[1] + (foot(0, -166)[1] - mid(0, tip)[1]) * k
                half = (9 + 18 * k + 3) * u
                stroke(surf, [(A.cx - half, yy), (A.cx + half, yy)], HUD_DIM, self._w(1.3))
        # The shield's side plates, closing in the view.
        for sx in (-1, 1):
            inner = [(sx * 640, -470), (sx * 596, -440), (sx * 582, -262), (sx * 540, -186)]
            pts = [A.foot(640 + x, y) for x, y in inner]
            edge = 0 if sx < 0 else w
            solid(surf, [(edge, pts[0][1]), *pts, (edge, pts[-1][1])], (0, 0, 0))
            stroke(surf, pts, HUD_DIM, self._w(1.8))
            stroke(surf, [A.foot(640 + sx * x, y) for x, y in ((622, -440), (606, -258), (566, -186))],
                   HUD_FAINT, self._w(1.2))
            for x, y in ((612, -420), (606, -350), (600, -280)):
                pygame.draw.circle(surf, HUD_DIM, A.foot(640 + sx * x, y), 3 * u, 1)

    def _plates(self, surf):
        """The console: everything on it that never changes, drawn once per size."""
        A, G, D, F = self.art, HUD_GREEN, HUD_DIM, HUD_FAINT
        top = [(0, -186), (330, -186), (352, -166), (928, -166), (950, -186), (1280, -186)]
        if self.console_size != A.size:
            self.console_size = A.size
            lines = [(top, D, 1.8), ([(x, y + 6) for x, y in top], F, 1.2)]
            for x, wide in ((MOUNT_X - 14, 296), (WEAPON_X - 14, 232), (BATTERY_X - 14, 236)):     # plates
                y0, y1, c = -156, -12, 10
                lines.append(([(x + c, y0), (x + wide - c, y0), (x + wide, y0 + c), (x + wide, y1 - c),
                               (x + wide - c, y1), (x + c, y1), (x, y1 - c), (x, y0 + c), (x + c, y0)], F, 1.3))
                for bx, by in ((x + 9, y0 + 9), (x + wide - 9, y0 + 9), (x + 9, y1 - 9), (x + wide - 9, y1 - 9)):
                    lines.append(([(bx - 2.5, by), (bx + 2.5, by)], D, 1.2))
            # Breech: a stepped block under the barrel, with the feed and the two grips.
            lines += [([(598, 0), (598, -112), (610, -134), (670, -134), (682, -112), (682, 0)], D, 1.8),
                      ([(610, -134), (613, -166)], D, 1.6), ([(670, -134), (667, -166)], D, 1.6),
                      ([(598, -112), (682, -112)], F, 1.3), ([(612, -96), (668, -96), (668, -58), (612, -58), (612, -96)], F, 1.3),
                      ([(598, -40), (682, -40)], F, 1.3)]
            for sx in (-1, 1):
                at = lambda x, y, sx=sx: (640 + sx * x, y)       # noqa: E731
                lines += [([at(42, -30), at(66, -30), at(76, -44)], D, 1.6),
                          ([at(70, -44), at(66, -108), at(74, -118), at(90, -118), at(97, -108), at(93, -44),
                            at(70, -44)], G, 1.7),
                          ([at(72, -104), at(91, -104)], D, 1.3)]
                lines += [([at(71, -96 + 9 * i), at(93, -96 + 9 * i)], F, 1.2) for i in range(6)]
            scope = [([polar(SCOPE_X, SCOPE_Y, SCOPE_R, a) for a in range(0, 361, 4)], D, 1.6)]
            for a in range(0, 360, 30):
                scope.append(([polar(SCOPE_X, SCOPE_Y, SCOPE_R, a),
                               polar(SCOPE_X, SCOPE_Y, SCOPE_R - (7 if a % 90 == 0 else 4), a)], D, 1.1))
            box = lambda x0, y0, x1, y1: [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]      # noqa: E731
            self.shades = [A._shade(A.mid, box(-580, -162, -394, -34)), A._shade(A.mid, box(396, -162, 572, 74))]
            self.console = A._tile("bottom", (0, -190, 1280, 190), lines + scope)
        solid(surf, [A.foot(x, y) for x, y in top] + [(A.size[0], A.foot(0, -186)[1]), (A.size[0], A.size[1]),
                                                      (0, A.size[1]), (0, A.foot(0, -186)[1])], (0, 0, 0))
        self._show(surf, self.console)

    # ---- the scales ---------------------------------------------------------
    def _tape(self, surf, world, player, gun, aim, sol):
        """Bearings in degrees, with every pilot in range of the radar marked."""
        A, u = self.art, self.art.u
        heading = math.degrees(heading_climb(player.forward)[0]) % 360.0
        per = TAPE_W / TAPE_SPAN
        x0, y0 = A.head(640 - TAPE_W / 2, TAPE_Y)
        stroke(surf, [(x0, y0), (x0 + TAPE_W * u, y0)], HUD_DIM, self._w(1.3))
        first = math.ceil((heading - TAPE_SPAN / 2) / 5) * 5
        for d in range(first, int(heading + TAPE_SPAN / 2) + 1, 5):
            x = A.head(640 + (d - heading) * per, 0)[0]
            tall = 9 if d % 15 == 0 else 5
            pygame.draw.line(surf, HUD_DIM, (x, y0), (x, y0 - tall * u))
            if d % 15 == 0 and abs(d - heading) > 5:
                self._put(surf, f"{d % 360:03d}", (x, y0 - 17 * u), HUD_DIM, 7.5, "c")
        for one in sol.values():
            off = off_by(one.bearing, heading)
            if abs(off) <= TAPE_SPAN / 2 and (one is aim or one.range <= world.view_range):
                x, c = A.head(640 + off * per, 0)[0], PALETTE[one.ship.color]
                k = 5 if one is aim else 3
                (solid if one is aim else lambda s, p, c: pygame.draw.aalines(s, c, True, p))(
                    surf, [(x, y0 + 2 * u), (x + k * u, y0 + (2 + 1.8 * k) * u), (x - k * u, y0 + (2 + 1.8 * k) * u)], c)
        if aim is not None and abs(off_by(aim.bearing, heading)) > TAPE_SPAN / 2:
            off = off_by(aim.bearing, heading)
            side = 1 if off > 0 else -1
            x, y = A.head(640 + side * (TAPE_W / 2 + 12), TAPE_Y - 5)
            for i in (0, 8):
                stroke(surf, [(x + side * i * u, y - 7 * u), (x + side * (i + 7) * u, y), (x + side * i * u, y + 7 * u)],
                       PALETTE[aim.ship.color], self._w(2))
            self._put(surf, f"{abs(off):.0f}", (x + side * 24 * u, y), PALETTE[aim.ship.color], 9.5,
                      "l" if side > 0 else "r")
        box = pygame.Rect(0, 0, int(50 * u), int(17 * u))
        box.midbottom = (int(A.cx), int(y0 - 8 * u))
        pygame.draw.rect(surf, (0, 0, 0), box)
        pygame.draw.rect(surf, HUD_GREEN, box, 1)
        self._put(surf, f"{heading:05.1f}", box.center, HUD_GREEN, 9, "c")
        stroke(surf, [(A.cx, y0 - 8 * u), (A.cx, y0 + 4 * u)], HUD_GREEN, self._w(1.6))

    def _elevation(self, surf, world, player, gun, aim):
        """The barrel's elevation, and the stops it can't go past (hatched)."""
        A, u = self.art, self.art.u
        now = math.degrees(heading_climb(player.forward)[1])
        low, high = (math.degrees(a) for a in gunnery.limits(world.tuning, gun))
        per = SCALE_H / EL_SPAN
        y_of = lambda d: -(d - now) * per                        # noqa: E731
        x, half = -SCALE_X, SCALE_H / 2
        self._put(surf, "ELEV", A.mid(x - 6, -half - 14), HUD_DIM, 8.5, "r")
        stroke(surf, [A.mid(x, -half), A.mid(x, half)], HUD_DIM, self._w(1.3))
        for d in range(int(max(EL_LOW, math.ceil(now - EL_SPAN / 2))), int(min(EL_HIGH, now + EL_SPAN / 2)) + 1):
            y = y_of(d)
            if d % 5 == 0:
                big = d % 10 == 0
                stroke(surf, [A.mid(x, y), A.mid(x - (10 if big else 6), y)], HUD_DIM, self._w(1.2))
                if big and abs(d - now) > 2.5:
                    self._put(surf, f"{d:+d}" if d else "0", A.mid(x - 15, y), HUD_DIM, 7.5, "r")
            if d < low or d > high:
                stroke(surf, [A.mid(x + 2, y + 2), A.mid(x + 9, y - 3)], scale(DANGER, 0.7), self._w(1.2))
        for stop in (low, high):
            if abs(y_of(stop)) <= half:
                stroke(surf, [A.mid(x - 12, y_of(stop)), A.mid(x + 12, y_of(stop))], DANGER, self._w(1.8))
        if aim is not None:
            y = max(-half, min(half, y_of(aim.elevation)))
            solid(surf, [A.mid(x + 3, y), A.mid(x + 13, y - 5), A.mid(x + 13, y + 5)], PALETTE[aim.ship.color])
        self._value(surf, A.mid(x - 34, 0), f"{now:+.1f}", DANGER if now <= low + 0.05 or now >= high - 0.05 else HUD_GREEN)

    def _value(self, surf, at, text, color):
        u = self.art.u
        box = pygame.Rect(0, 0, int(46 * u), int(17 * u))
        box.center = (int(at[0]), int(at[1]))
        pygame.draw.rect(surf, (0, 0, 0), box)
        pygame.draw.rect(surf, color, box, 1)
        self._put(surf, text, box.center, color, 9, "c")

    def _range(self, surf, s, aim):
        """Range, with a band for what each weapon reaches."""
        A = self.art
        x, half = SCALE_X, SCALE_H / 2
        y_of = lambda r: half - SCALE_H * min(1.0, r / RANGE_TOP)      # noqa: E731
        self._put(surf, "RANGE", A.mid(x + 6, -half - 14), HUD_DIM, 8.5)
        stroke(surf, [A.mid(x, -half), A.mid(x, half)], HUD_DIM, self._w(1.3))
        for r in range(0, int(RANGE_TOP) + 1, 100):
            big = r % 500 == 0
            stroke(surf, [A.mid(x, y_of(r)), A.mid(x + (10 if big else 5), y_of(r))], HUD_DIM, self._w(1.2))
            if big and (aim is None or abs(y_of(r) - y_of(aim.range)) > 12):
                self._put(surf, r, A.mid(x + 15, y_of(r)), HUD_DIM, 7.5)
        bands = [(-8, 0.0, s.range, HUD_GREEN, "LAS")]
        if s.missiles:
            bands.append((-20, s.missile_min, s.missile_range, WARN, "MSL"))
        for off, r0, r1, color, name in bands:
            lit = aim is not None and r0 <= aim.range <= r1
            c = color if lit else scale(color, 0.45)
            stroke(surf, [A.mid(x + off + 4, y_of(r0)), A.mid(x + off, y_of(r0)), A.mid(x + off, y_of(r1)),
                          A.mid(x + off + 4, y_of(r1))], c, self._w(2.0 if lit else 1.4))
            self._put(surf, name, A.mid(x + off + 2, max(y_of(r0) + 9, half + 9 if not r0 else 0)), c, 7, "r")
        if aim is not None:
            c = PALETTE[aim.ship.color]
            y = y_of(aim.range)
            solid(surf, [A.mid(x + 2, y), A.mid(x + 11, y - 5), A.mid(x + 11, y + 5)], c)
            self._value(surf, A.mid(x + 36, y), f"{aim.range:.0f}", c)

    # ---- the sight ------------------------------------------------------------
    def _reticle(self, surf, world, player, s, camera, aim, stick):
        """A cross ruled in degrees. The brackets in the middle are the width of a
        Dart at the laser's longest range: one that fills them can be hit. The
        dashed ring is where a missile locks."""
        A, u = self.art, self.art.u
        cx, cy = A.cx, A.cy
        deg = camera.focal * math.tan(math.radians(1.0))
        on = aim is not None and aim.on
        color = WARN if self.hit_confirm > 0 or on else HUD_GREEN
        for sx, sy, n in ((-1, 0, 6), (1, 0, 6), (0, -1, 5), (0, 1, 5)):
            stroke(surf, [(cx + sx * 0.6 * deg, cy + sy * 0.6 * deg), (cx + sx * n * deg, cy + sy * n * deg)],
                   color, self._w(1.4))
            for i in range(1, n + 1):
                t = (7 if i == 5 else 3.5) * u
                x, y = cx + sx * i * deg, cy + sy * i * deg
                pygame.draw.aaline(surf, color, (x - t * abs(sy), y - t * abs(sx)), (x + t * abs(sy), y + t * abs(sx)))
        self._put(surf, "5", (cx - 5 * deg, cy + 15 * u), HUD_DIM, 7, "c")
        self._put(surf, "5", (cx + 5 * deg, cy + 15 * u), HUD_DIM, 7, "c")
        pygame.draw.circle(surf, color, (cx, cy), max(1, 1.6 * u))
        half = camera.focal * 22.0 / s.range
        for side in (-1, 1):
            x = cx + side * half
            stroke(surf, [(x - side * 4 * u, cy - 9 * u), (x, cy - 9 * u), (x, cy + 9 * u), (x - side * 4 * u, cy + 9 * u)],
                   color, self._w(1.4))
        if s.missiles:
            r = camera.focal * math.tan(world.tuning.missile.lock_cone)
            c = DANGER if player.lock_progress >= 1.0 else WARN if player.lock_progress > 0 else HUD_FAINT
            for a in range(0, 360, 15):
                pygame.draw.aaline(surf, c, polar(cx, cy, r, a - 3.5), polar(cx, cy, r, a + 3.5))
        if self.hit_confirm > 0:
            for a in (45, 135, 225, 315):
                stroke(surf, [polar(cx, cy, 6 * u, a), polar(cx, cy, 14 * u, a)], WARN, self._w(1.8))
        if on:
            self._put(surf, "SOLUTION", A.mid(0, -96), WARN, 10, "c")
        if stick is not None and (abs(stick[0]) > 0.01 or abs(stick[1]) > 0.01):
            p = A.mid(stick[0] * 90, -stick[1] * 90)
            pygame.draw.aaline(surf, HUD_DIM, (cx, cy), p)
            pygame.draw.circle(surf, HUD_GREEN, p, 3.5 * u)

    def _enemies(self, surf, world, player, camera, poses, pos, sol):
        """Brackets on enemies in view; the target's lead pip, tied to it by a line."""
        u = self.art.u
        w, h = surf.get_size()
        cam_off = world.arena.delta(camera.pos, pos)

        def place(rel):
            c = camera.to_camera((rel + cam_off)[None, :])[0]
            if c[2] <= camera.near:
                return None
            x, y = (float(v) for v in camera.project(c[None, :])[0])
            return (x, y, float(c[2])) if 0 <= x < w and 0 <= y < h else None
        for one in sol.values():
            at = place(one.rel) if one.range <= camera.view_range else None
            if at is None:
                continue
            x, y, z = at
            ship, color = one.ship, PALETTE[one.ship.color]
            size = max(9 * u, min(80 * u, camera.focal * ship.spec.radius / z * 1.3))
            if ship.id != player.target_id:
                self._corners(surf, x, y, size, scale(color, 0.6), 0.35, 1.0)
                self._put(surf, f"{one.range:.0f}", (x, y + size + 9 * u), scale(color, 0.6), 7.5, "c")
                continue
            self._corners(surf, x, y, size, color, 0.5, self._w(1.6))
            self._put(surf, ship.name, (x, y - size - 12 * u), color, 9.5, "c")
            self._lock(surf, x, y, max(size, 26 * u), player.lock_progress)
            pip = place(one.lead)
            if pip is not None:
                lx, ly, r = pip[0], pip[1], 8 * u
                c = color if one.good else scale(color, 0.5)
                pygame.draw.aaline(surf, scale(c, 0.6), (x, y), (lx, ly))
                pygame.draw.circle(surf, c, (lx, ly), r, max(1, round(1.4 * u)))
                for a in (0, 90, 180, 270):
                    pygame.draw.aaline(surf, c, polar(lx, ly, r, a), polar(lx, ly, r + 5 * u, a))
                pygame.draw.circle(surf, c, (lx, ly), max(1, 1.5 * u))

    # ---- the data blocks --------------------------------------------------------
    def _rows(self, surf, at, x, y, rows, wide):
        for i, (label, value, color) in enumerate(rows):
            self._put(surf, label, at(x, y + 17 * i), HUD_DIM, 8.5)
            self._put(surf, value, at(x + wide, y + 17 * i), color, 9, "r")

    def _solution(self, surf, aim):
        """The firing solution for the target, right of the range scale."""
        A, u = self.art, self.art.u
        x, y, wide = 404, -150, 160
        self._put(surf, "FIRE CONTROL", A.mid(x, y), HUD_DIM, 8.5)
        stroke(surf, [A.mid(x, y + 9), A.mid(x + wide, y + 9)], HUD_FAINT, self._w(1.2))
        if aim is None:
            self._put(surf, "NO TARGET", A.mid(x, y + 26), HUD_DIM, 11)
            return
        ship, color, G = aim.ship, PALETTE[aim.ship.color], HUD_GREEN
        self._put(surf, ship.name, A.mid(x, y + 26), color, 11)
        self._gauge(surf, *A.mid(x, y + 38), wide * u, 7 * u, ship, color)
        flight = f"{aim.flight:.2f} S" if aim.flight is not None else "---"
        self._rows(surf, A.mid, x, y + 60, [
            ("RANGE", f"{aim.range:.0f}", G),
            ("CLOSING" if aim.closing >= 0 else "OPENING", f"{abs(aim.closing):.0f}", G),
            ("BEARING", f"{aim.bearing:05.1f}", G),
            ("ELEVATION", f"{aim.elevation:+.1f}", G),
            ("HEIGHT", f"{self._height(ship):.0f}", G),
            ("SPEED", f"{float(np.linalg.norm(ship.velocity)):.0f}", G),
            ("SHOT FLIGHT", flight, G),
            ("LEAD ANGLE", f"{aim.lead_angle:.1f}", G)], wide)
        self._alarm(surf, aim.state, A.mid(x + wide / 2, y + 208), HUD_GREEN if aim.good else WARN, 10, aim.good)

    @staticmethod
    def _height(ship) -> float:
        return float(ship.pos[1])

    def _threats(self, surf, world, player, sol):
        """The nearest enemy pilots: bearing from the barrel, range, and whether they're closing."""
        A = self.art
        x, y = -564, -150
        self._put(surf, "THREATS", A.mid(x, y), HUD_DIM, 8.5)
        for label, dx in (("OFF", 104), ("RNG", 144)):
            self._put(surf, label, A.mid(x + dx, y), HUD_DIM, 7.5, "r")
        stroke(surf, [A.mid(x, y + 9), A.mid(x + 164, y + 9)], HUD_FAINT, self._w(1.2))
        heading = math.degrees(heading_climb(player.forward)[0])
        near = sorted((o for o in sol.values() if o.ship.is_fighter), key=lambda o: o.range)[:THREATS]
        for i, one in enumerate(near):
            yy = y + 24 + 18 * i
            color = PALETTE[one.ship.color]
            if one.range > world.view_range:
                color = scale(color, 0.5)
            if one.ship.id == player.target_id:
                solid(surf, [A.mid(x - 10, yy - 4), A.mid(x - 4, yy), A.mid(x - 10, yy + 4)], color)
            off = off_by(one.bearing, heading)
            self._put(surf, one.ship.name[:8], A.mid(x, yy), color, 8.5)
            self._put(surf, f"{'L' if off < 0 else 'R'}{abs(off):03.0f}", A.mid(x + 104, yy), color, 8.5, "r")
            self._put(surf, f"{one.range:.0f}", A.mid(x + 144, yy), color, 8.5, "r")
            d = 4 if one.closing >= 0 else -4                    # down = coming at you
            pygame.draw.aalines(surf, color, True, [A.mid(x + 153, yy - d), A.mid(x + 163, yy - d), A.mid(x + 158, yy + d)])
        if not near:
            self._put(surf, "NONE", A.mid(x, y + 24), HUD_DIM, 8.5)

    # ---- the console --------------------------------------------------------------
    def _gun_plate(self, surf, world, player, gun):
        A, u = self.art, self.art.u
        frac = max(0.0, gun.shields / gun.spec.max_shields)
        color = HUD_GREEN if frac > 0.5 else WARN if frac > 0.25 else DANGER
        x = MOUNT_X
        self._put(surf, gunnery.station_name(world, gun), A.foot(x, -138), HUD_GREEN, 11)
        self._put(surf, "INTEGRITY", A.foot(x, -114), HUD_DIM, 8.5)
        self._put(surf, f"{math.ceil(frac * 100)}%", A.foot(x + 266, -114), color, 13, "r")
        for i in range(24):
            bx, by = A.foot(x + i * 11.1, -100)
            pygame.draw.rect(surf, color if frac * 24 > i else HUD_FAINT, (bx, by, 9 * u, 9 * u))
        points = math.ceil(max(0.0, gun.shields))
        self._rows(surf, A.foot, x, -76, [
            ("LASER HITS LEFT", math.ceil(points / world.tuning.laser.damage), HUD_GREEN),
            ("KILLS", player.kills, HUD_GREEN), ("DEATHS", player.deaths, HUD_GREEN)], 266)
        self._put(surf, "HIT" if world.time - gun.last_hit_time < 1.0 else "", A.foot(x + 200, -114), DANGER, 10, "r")

    def _weapons_plate(self, surf, world, player, gun, s):
        A, u = self.art, self.art.u
        x, wide = WEAPON_X, 204
        ready = gun.fire_cooldown <= 0
        self._put(surf, "LASER", A.foot(x, -138), HUD_DIM, 8.5)
        self._put(surf, "READY" if ready else f"{gun.fire_cooldown:.1f} S", A.foot(x + wide, -138),
                  HUD_GREEN if ready else WARN, 10, "r")
        self._bar_h(surf, x, -126, wide, 1.0 - gun.fire_cooldown / s.cooldown, HUD_GREEN if ready else WARN)
        self._put(surf, "MISSILES", A.foot(x, -100), HUD_DIM, 8.5)
        if not s.missiles:
            self._put(surf, "NOT FITTED", A.foot(x + wide, -100), HUD_DIM, 9, "r")
            self._rows(surf, A.foot, x, -72, [("REACH", f"{s.range:.0f}", HUD_GREEN),
                                              ("DAMAGE", f"{s.damage:.0f}", HUD_GREEN)], wide)
            return
        for i in range(s.missiles):
            mx, my = x + wide - 8 - 20 * (s.missiles - 1 - i), -100
            pts = [A.foot(mx + dx, my + dy) for dx, dy in
                   ((0, -9), (2.6, -4), (2.6, 3), (6, 9), (-6, 9), (-2.6, 3), (-2.6, -4))]
            if i < gun.missiles:
                solid(surf, pts, HUD_GREEN)
            else:
                pygame.draw.aalines(surf, HUD_DIM, True, pts)
        why = gunnery.lock_state(world, player, gun)
        p = player.lock_progress
        state, color = (("LOCKED", DANGER) if p >= 1.0 else ("TRACKING", WARN) if p > 0 else
                        (f"LOADING {math.ceil(gun.missile_cooldown)}", WARN) if why == "LOADING" else
                        (why or "TRACKING", HUD_DIM))
        self._put(surf, "LOCK", A.foot(x, -74), HUD_DIM, 8.5)
        self._put(surf, state, A.foot(x + wide, -74), color, 9.5, "r")
        self._bar_h(surf, x, -63, wide, p, color)
        t = math.ceil(gun.reload_timer)
        self._put(surf, "REARM", A.foot(x, -36), HUD_DIM, 8.5)
        self._put(surf, f"{t // 60}:{t % 60:02d}" if t > 0 else "FULL LOAD", A.foot(x + wide, -36),
                  HUD_GREEN if t <= 0 else HUD_DIM, 9.5, "r")

    def _bar_h(self, surf, x, y, wide, frac, color):
        u = self.art.u
        bx, by = self.art.foot(x, y)
        r = pygame.Rect(int(bx), int(by), int(wide * u), max(5, int(8 * u)))
        pygame.draw.rect(surf, HUD_FAINT, r, 1)
        pygame.draw.rect(surf, color, (r.x + 2, r.y + 2, int((r.w - 4) * max(0.0, min(1.0, frac))), r.h - 4))

    def _battery_plate(self, surf, world, player):
        """The state of every turret on your carrier; without one, of the base's guns."""
        A = self.art
        x, wide = BATTERY_X, 208
        cap = world.capital_of(player.team) if player.team else None
        self._put(surf, "BATTERY" if cap is not None else "GROUND GUNS", A.foot(x, -138), HUD_DIM, 8.5)
        if cap is None:
            guns = world.guns()
            up = [g for g in guns if g.alive]
            self._rows(surf, A.foot, x, -112, [
                ("WORKING", f"{len(up)} OF {len(guns)}", HUD_GREEN),
                ("OCCUPIED", sum(1 for g in guns if g.manned_by), HUD_GREEN),
                ("NEXT REBUILT", f"{math.ceil(gunnery.next_rebuild(world, player))} S" if len(up) < len(guns) else "---",
                 HUD_GREEN)], wide)
            return
        hull = max(0.0, cap.shields / cap.spec.max_shields)
        rows = []
        for t in gunnery.battery(world, player.team):
            if not t.alive:
                wait = math.ceil(t.respawn_timer)
                value, color = f"OUT {wait // 60}:{wait % 60:02d}", DANGER
            else:
                frac = t.shields / t.spec.max_shields
                who = "YOU" if t.id == player.post else "CREW" if t.manned_by else "AUTO"
                value = f"{who} {math.ceil(frac * 100)}%"
                color = HUD_GREEN if frac > 0.5 else WARN if frac > 0.25 else DANGER
            rows.append((gunnery.station_name(world, t).replace(" TURRET", ""), value, color))
        rows.append(("HULL", f"{math.ceil(hull * 100)}%", HUD_GREEN if hull > 0.5 else WARN if hull > 0.25 else DANGER))
        self._rows(surf, A.foot, x, -114, rows, wide)

    def _ppi(self, surf, world, player, camera, poses, gun, s):
        """Radar, with the barrel always pointing up: a solid ring for the laser's
        reach, dashed ones for the missiles', and a mark at the carrier's bow."""
        A, u = self.art, self.art.u
        x0, y0 = A.foot(SCOPE_X, SCOPE_Y)
        r = SCOPE_R * u
        if gun is None:
            return
        rng = camera.view_range
        k = (r - 4 * u) / rng
        pygame.draw.circle(surf, scale(HUD_GREEN, 0.45), (x0, y0), s.range * k, 1)
        if s.missiles:
            for reach in (s.missile_min, s.missile_range):
                for a in range(0, 360, 20):
                    pygame.draw.aaline(surf, scale(WARN, 0.55), polar(x0, y0, reach * k, a - 4), polar(x0, y0, reach * k, a + 4))
        stroke(surf, [(x0, y0), (x0, y0 - r)], HUD_DIM, 1.0)
        heading, _ = heading_climb(player.forward)
        half = math.degrees(math.atan(camera.cx / camera.focal))
        for a in (-half, half):
            pygame.draw.aaline(surf, HUD_FAINT, polar(x0, y0, 8 * u, a), polar(x0, y0, r, a))
        if gun.carrier is not None:
            bow = math.degrees(heading_climb(gun.carrier.forward)[0] - heading)
            solid(surf, [polar(x0, y0, r - 1, bow), polar(x0, y0, r - 9 * u, bow - 5), polar(x0, y0, r - 9 * u, bow + 5)],
                  PALETTE[gun.carrier.color])
        ch, sh = math.cos(heading), math.sin(heading)
        size = max(1.0, u)

        def spot(pos):
            rel = world.arena.delta(poses[player.id][0], pos)
            right, ahead = rel[0] * ch - rel[2] * sh, rel[0] * sh + rel[2] * ch
            d = math.hypot(right, ahead)
            q = (r - 4 * u) / max(d, rng)
            return float(x0 + right * q), float(y0 - ahead * q), d <= rng
        for a, b in scope_walls(world.arena, poses[player.id][0], heading, rng):
            pygame.draw.aaline(surf, WALL_ON_SCOPE, (x0 + a[0] * k, y0 - a[1] * k), (x0 + b[0] * k, y0 - b[1] * k))
        for ship in world.ships.values():
            if not ship.alive or ship.gunner or ship.id == gun.id or ship is gun.carrier or ship.is_turret:
                continue
            x, y, near = spot(poses[ship.id][0])
            if ship.is_gun and not near:
                continue
            col = PALETTE[ship.color] if near else scale(PALETTE[ship.color], 0.5)
            if ship.is_capital:
                pygame.draw.rect(surf, col, (x - 6 * size, y - 2 * size, 12 * size, 4 * size))
            elif ship.is_gun:
                pygame.draw.rect(surf, scale(col, 0.6), (x - 1, y - 1, 3 * size, 3 * size))
            elif world.is_enemy(player, ship):
                q = 3.2 * size
                pygame.draw.polygon(surf, col, [(x, y - q), (x + q, y + 0.8 * q), (x - q, y + 0.8 * q)])
            else:
                pygame.draw.circle(surf, col, (x, y), 2 * size)
            if ship.id == player.target_id:
                pygame.draw.circle(surf, (235, 245, 240), (x, y), 7 * size, 1)
        for m in world.missiles:
            x, y, near = spot(m.pos)
            if near:
                hot = m.target_id == gun.id
                pygame.draw.circle(surf, DANGER if hot else (230, 230, 230), (x, y), 3 * size if hot else 1)
