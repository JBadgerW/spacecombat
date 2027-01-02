"""Heads-up display.

Crosshair, mouse virtual stick, enemy brackets, current target with lead pip
and off-screen arrow, see-through throttle, shield and gun heat bars either side
of the crosshair, score, kill feed, a top-down radar with your target and missiles
beside it, PULL UP (or DIVE, or TURN) warning, damage flash,
death/respawn messages.
"""
from __future__ import annotations

import math
import weakref

import numpy as np
import pygame

from ..math3d import heading_climb
from ..sim.aim import lead_point
from ..sim.events import Hit, Killed, PowerupTaken, Respawned
from ..sim.powerups import LABELS as POWERUP_LABELS
from ..sim.rules import TEAMS, standings, team_scores
from .cockpit import CockpitPanel, readout_box
from .grid import WALL_COLOR
from .models import PALETTE, POWERUP_COLORS
from .vecfont import Font

HUD_GREEN = (80, 255, 120)
HUD_DIM = (40, 130, 60)
HUD_FAINT = (25, 70, 35)
WARN = (255, 220, 70)
DANGER = (255, 70, 60)
BAR_ALPHA = 130             # how solid the throttle and shield bars are (255 = solid)


def scale(color, k):
    return tuple(int(c * k) for c in color)


class Hud:
    def __init__(self):
        self.font = Font(16)
        self.big = Font(28, bold=True)
        self.small = Font(12)
        self.panel = CockpitPanel()
        self.panel_top = None            # y of the instrument panel's top, when it's shown
        self.clock = 0.0
        self.carrier_alert = -99.0       # when we last warned that your carrier is under attack
        self.toasts: list[list] = []     # [text, seconds left]
        self.feed: list[list] = []       # kill feed [text, seconds left]
        self.damage_flash = 0.0
        self.hit_confirm = 0.0
        self.killed_by = ""
        self.leaving = False             # destroyed our own ship, to change station

    # ---- messages ---------------------------------------------------------
    def toast(self, msg: str, seconds: float = 4.0) -> None:
        self.toasts.append([msg, seconds])
        del self.toasts[:-4]

    def handle(self, events, world, player_id: int) -> None:
        ships = world.ships
        for e in events:
            if isinstance(e, Hit):
                victim = ships.get(e.target_id)
                me = ships.get(player_id)
                if (victim is not None and victim is not me and (victim.is_capital or victim.carrier) and me is not None and me.team
                        and victim.team == me.team and self.clock - self.carrier_alert > 15):
                    self.carrier_alert = self.clock
                    self.toast("YOUR CARRIER IS UNDER ATTACK", 3.0)
                if e.target_id == player_id:
                    self.damage_flash = 0.35
                elif e.attacker_id == player_id:
                    self.hit_confirm = 0.15
            elif isinstance(e, Killed):
                victim = ships.get(e.victim_id)
                killer = ships.get(e.killer_id)
                vn = victim.name if victim else "?"
                if victim is not None and (victim.is_gun or victim.is_turret) and not (killer and killer.is_pilot):
                    pass                                    # not news
                elif e.kind == "station":
                    self.feed.append([f"{vn} changed station", 5.0])
                elif killer and killer is not victim:
                    verb = "rammed" if e.kind == "ram" else "destroyed"
                    self.feed.append([f"{killer.name} {verb} {vn}", 5.0])
                elif e.kind == "crash":
                    self.feed.append([f"{vn} crashed", 5.0])
                else:
                    self.feed.append([f"{vn} was destroyed", 5.0])
                del self.feed[:-5]
                if e.victim_id == player_id:
                    self.leaving = e.kind == "station"
                    self.killed_by = killer.name if killer and killer is not victim else ""
            elif isinstance(e, PowerupTaken) and e.ship_id == player_id:
                self.toast(POWERUP_LABELS.get(e.kind, e.kind.upper()), 2.5)
            elif isinstance(e, Respawned) and e.ship_id == player_id:
                self.killed_by = ""
                self.leaving = False

    def update(self, dt: float) -> None:
        self.clock += dt
        for lst in (self.toasts, self.feed):
            for t in lst:
                t[1] -= dt
        self.toasts = [t for t in self.toasts if t[1] > 0]
        self.feed = [t for t in self.feed if t[1] > 0]
        self.damage_flash = max(0.0, self.damage_flash - dt)
        self.hit_confirm = max(0.0, self.hit_confirm - dt)

    def text(self, surf, s, pos, color=HUD_GREEN, big=False, center=False, right=False):
        img = (self.big if big else self.font).render(s, True, color)
        r = img.get_rect()
        if center:
            r.center = pos
        elif right:
            r.topright = pos
        else:
            r.topleft = pos
        surf.blit(img, r)

    # ---- main draw ----------------------------------------------------------
    def draw(self, surf: pygame.Surface, world, player, camera, poses: dict, fps: float,
             debug: bool, extra: list[str] = (), stick: tuple[float, float] | None = None,
             chase: bool = False):
        w, h = surf.get_size()
        cx, cy = w // 2, h // 2

        if chase:
            self.panel_top = None
            r = 52
            radar, radar_r = (w // 2 - r - 14, h - r - 18), r
            box = readout_box(w, radar[1], r)
        else:
            L = self.panel.draw(surf)
            self.panel_top = L.top
            radar, radar_r, box = L.radar, L.radar_r, L.readouts

        if player.alive:
            self._bars(surf, world, player, cx, cy)
            self._crosshair(surf, cx, cy)
            if stick is not None:
                self._stick(surf, cx, cy, stick)
            self._targets(surf, world, player, camera, poses)
        self._radar(surf, world, player, camera, poses, radar, radar_r)
        self._readouts(surf, world, player, poses, box)
        self._score(surf, world, player, w)

        self.draw_feed(surf)
        toast_y = (self.panel_top - 30) if self.panel_top else h - 170
        for i, (msg, _) in enumerate(self.toasts):
            self.text(surf, msg, (cx, toast_y - 22 * i), HUD_GREEN, center=True)

        if not player.alive:
            self.text(surf, "CHANGING STATION" if self.leaving else "DESTROYED", (cx, cy - 40), DANGER, big=True, center=True)
            if self.killed_by:
                self.text(surf, f"BY {self.killed_by}", (cx, cy - 8), DANGER, center=True)
            self.text(surf, f"RESPAWN IN {max(0.0, player.respawn_timer):.0f}", (cx, cy + 20),
                      HUD_GREEN, center=True)
        elif player.invulnerable > 0:
            self.text(surf, "SPAWN SHIELD", (cx, cy + 60), WARN, center=True)

        if player.alive and player.incoming:
            self._incoming_warning(surf, world, player, w)
        if player.alive and pull_up(world, player):
            if (self.clock % 0.4) < 0.25:
                self.text(surf, pull_up(world, player), (cx, cy + 90), WARN, big=True, center=True)

        if self.damage_flash > 0:
            k = self.damage_flash / 0.35
            pygame.draw.rect(surf, scale(DANGER, k), (0, 0, w, h), max(1, int(10 * k)))

        if debug:
            lines = [f"FPS {fps:5.1f}",
                     f"POS {player.pos[0]:6.0f} {player.pos[1]:6.0f} {player.pos[2]:6.0f}"] + list(extra)
            for i, s in enumerate(lines):
                self.text(surf, s, (20, 60 + 18 * i), HUD_DIM)

    def draw_feed(self, surf):
        cx = surf.get_width() // 2
        for i, (msg, t) in enumerate(self.feed):
            self.text(surf, msg, (cx, 58 + 20 * i), scale(HUD_GREEN, min(1.0, t)), center=True)

    def draw_match_status(self, surf, world, player):
        """Top-center line: score race and time left."""
        rules = world.rules
        cx = surf.get_width() // 2
        limit = f"FIRST TO {rules.score_limit}" if rules.score_limit else "NO SCORE LIMIT"
        if rules.mode == TEAMS:
            sc = team_scores(world)
            status = f"RED {sc[1]}  :  {sc[2]} BLUE      {limit}"
        else:
            order = standings(world)
            leader = order[0] if order else None
            if leader is None or leader.kills == 0:
                lead = "NO LEADER"
            elif leader is player:
                lead = "YOU LEAD"
            else:
                lead = f"LEADER {leader.name} {leader.kills}"
            status = f"YOU {player.kills}      {lead}      {limit}"
        if rules.time_limit > 0:
            left = max(0.0, rules.time_limit - world.time)
            status += f"      {int(left) // 60}:{int(left) % 60:02d}"
        self.text(surf, status, (cx, 30), HUD_GREEN, center=True)
        if rules.capitals:
            self._carrier_gauges(surf, world)

    def _carrier_gauges(self, surf, world):
        """Top left, under kills/deaths: each team's capital ship's hull."""
        for i, team in enumerate((1, 2)):
            cap = world.capital_of(team)
            if cap is None:
                continue
            frac = max(0.0, cap.shields / cap.spec.max_shields) if cap.alive else 0.0
            col = PALETTE[cap.color]
            y = 48 + 20 * i
            self.text(surf, cap.name if cap.alive else f"{cap.name} LOST", (20, y), scale(col, 0.8))
            pygame.draw.rect(surf, scale(col, 0.5), (180, y + 3, 120, 9), 1)
            pygame.draw.rect(surf, col, (182, y + 5, int(116 * frac), 5))

    def draw_scoreboard(self, surf, lines: list[str]):
        w, h = surf.get_size()
        box = pygame.Surface((520, 40 + 20 * len(lines)), pygame.SRCALPHA)
        box.fill((0, 0, 0, 200))
        r = box.get_rect(center=(w // 2, h // 2))
        surf.blit(box, r)
        pygame.draw.rect(surf, HUD_DIM, r, 1)
        for i, line in enumerate(lines):
            self.text(surf, line, (r.x + 24, r.y + 20 + 20 * i), HUD_GREEN)

    # ---- pieces -------------------------------------------------------------
    def _crosshair(self, surf, cx, cy):
        g = 12
        col = WARN if self.hit_confirm > 0 else HUD_GREEN
        for (x0, y0, x1, y1) in ((cx - 2 * g, cy, cx - g // 2, cy), (cx + g // 2, cy, cx + 2 * g, cy),
                                 (cx, cy - 2 * g, cx, cy - g // 2), (cx, cy + g // 2, cx, cy + 2 * g)):
            pygame.draw.aaline(surf, col, (x0, y0), (x1, y1))
        if self.hit_confirm > 0:          # little "X" when your shots land
            for sx, sy in ((1, 1), (1, -1)):
                pygame.draw.aaline(surf, WARN, (cx - 7 * sx, cy - 7 * sy), (cx - 3 * sx, cy - 3 * sy))
                pygame.draw.aaline(surf, WARN, (cx + 7 * sx, cy + 7 * sy), (cx + 3 * sx, cy + 3 * sy))
        pygame.draw.circle(surf, HUD_DIM, (cx, cy), 2)

    def _stick(self, surf, cx, cy, stick):
        ring = 90
        pygame.draw.circle(surf, HUD_FAINT, (cx, cy), ring, 1)
        sx, sy = stick
        if abs(sx) > 0.01 or abs(sy) > 0.01:
            px, py = cx + sx * ring, cy - sy * ring
            pygame.draw.aaline(surf, HUD_DIM, (cx, cy), (px, py))
            pygame.draw.circle(surf, HUD_GREEN, (int(px), int(py)), 3)

    def _brackets(self, surf, x, y, size, color, full: bool):
        s = size
        c = max(4, s // 2) if full else max(3, s // 3)
        for dx, dy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            px, py = x + dx * s, y + dy * s
            pygame.draw.line(surf, color, (px, py), (px - dx * c, py))
            pygame.draw.line(surf, color, (px, py), (px, py - dy * c))

    def _targets(self, surf, world, player, camera, poses):
        arena = world.arena
        w, h = surf.get_size()
        ppos = poses[player.id][0]
        cam_off = arena.delta(camera.pos, ppos)      # non-zero in chase view
        target = world.ships.get(player.target_id)
        for ship in world.enemies_of(player):
            pos = poses[ship.id][0]
            rel = arena.delta(ppos, pos)
            dist = float(np.linalg.norm(rel))
            c = camera.to_camera((rel + cam_off)[None, :])[0]
            is_target = ship is target
            if dist > camera.view_range:
                if is_target:
                    self._edge_arrow(surf, c, camera, PALETTE[ship.color])
                continue
            if c[2] <= camera.near:
                if is_target:
                    self._edge_arrow(surf, c, camera, PALETTE[ship.color])
                continue
            x, y = camera.project(c[None, :])[0]
            if not (0 <= x < w and 0 <= y < h):
                if is_target:
                    self._edge_arrow(surf, c, camera, PALETTE[ship.color])
                continue
            if ship.is_capital:
                size = int(max(14, min(220, camera.focal * world.tuning.capital.length * 0.4 / c[2])))
            else:
                size = int(max(10, min(80, camera.focal * ship.spec.radius / c[2] * 1.3)))
            col = PALETTE[ship.color] if is_target else scale(PALETTE[ship.color], 0.5)
            self._brackets(surf, int(x), int(y), size, col, is_target)
            if is_target:
                self.text(surf, f"{ship.name} {dist:4.0f}", (int(x) + size + 6, int(y) - size), col)
                self._lock_marker(surf, int(x), int(y), size, player.lock_progress)
                lead = lead_point(rel, ship.velocity, world.kit(player).laser.speed + player.speed)
                lc = camera.to_camera((lead + cam_off)[None, :])[0]
                if lc[2] > camera.near:
                    lx, ly = camera.project(lc[None, :])[0]
                    pts = [(lx, ly - 6), (lx + 6, ly), (lx, ly + 6), (lx - 6, ly)]
                    pygame.draw.aalines(surf, col, True, pts)

    def _lock_marker(self, surf, x, y, size, progress):
        """A diamond that closes in on the target while locking; red when locked."""
        if progress <= 0:
            return
        if progress >= 1.0:
            r = size + 8
            col = DANGER
            self.text(surf, "LOCK", (x, y + size + 16), DANGER, center=True)
        else:
            r = int(size + 8 + (1.0 - progress) * 3 * size)
            col = WARN
        pts = [(x, y - r), (x + r, y), (x, y + r), (x - r, y)]
        pygame.draw.lines(surf, col, True, pts, 2 if progress >= 1.0 else 1)

    def _incoming_warning(self, surf, world, player, w):
        nearest = min((float(np.linalg.norm(world.arena.delta(m.pos, player.pos)))
                       for m in world.missiles if m.target_id == player.id), default=None)
        if nearest is None:
            return
        # Flash faster as it gets closer.
        rate = 3 + 12 * max(0.0, 1 - nearest / 2000)
        if int(world.time * rate) % 2 == 0:
            self.text(surf, "MISSILE", (w // 2, 120), DANGER, big=True, center=True)
        self.text(surf, f"{nearest:4.0f}", (w // 2, 146), DANGER, center=True)

    def _edge_arrow(self, surf, c, camera, color):
        """Arrow at the edge of the screen pointing the way to turn."""
        w, h = surf.get_size()
        dx, dy = float(c[0]), float(-c[1])
        n = math.hypot(dx, dy)
        if n < 1e-6:
            dx, dy, n = 0.0, 1.0, 1.0        # dead astern: point down
        dx, dy = dx / n, dy / n
        # On an ellipse that stays clear of the kill feed (top) and radar (bottom).
        down = h * (0.17 if self.panel_top else 0.30)    # stay above the instrument panel
        x, y = w / 2 + dx * w * 0.30, h / 2 + dy * (down if dy > 0 else h * 0.30)
        px, py = -dy, dx
        tip = (x + dx * 14, y + dy * 14)
        pygame.draw.aalines(surf, color, True,
                            [tip, (x + px * 9, y + py * 9), (x - px * 9, y - py * 9)])

    def _readouts(self, surf, world, player, poses, box):
        """Beside the radar: your target (name, range, shields), your missiles
        and the rapid-fire countdown."""
        font = self.font if box.height >= 150 else self.small
        lh = font.render("0").get_height()

        def put(s, x, y, color):
            surf.blit(font.render(s, True, color), (x, y))

        x, width = box.left, box.width
        rows = [box.top + i * (box.height - lh) // 4 for i in range(5)]      # evenly spaced

        target = world.ships.get(player.target_id) if player.alive else None
        if target is not None and target.alive and world.is_enemy(player, target):
            tcol = PALETTE[target.color]
            name = target.name
            while len(name) > 1 and font.render(name).get_width() > width:
                name = name[:-1]
            put(name, x, rows[0], tcol)
            dist = float(np.linalg.norm(world.arena.delta(poses[player.id][0], poses[target.id][0])))
            put(f"RNG {dist:.0f}", x, rows[1], HUD_DIM)
            tfrac = max(0.0, target.shields / target.spec.max_shields)
            ty = rows[2] + lh // 2 - 4
            pygame.draw.rect(surf, HUD_DIM, (x, ty, width, 8), 1)
            pygame.draw.rect(surf, tcol, (x + 2, ty + 2, int((width - 4) * tfrac), 4))
            if target.max_hull:                  # its hull: a thin line under its shields
                pygame.draw.rect(surf, scale(tcol, 0.3), (x, ty + 10, width, 3))
                pygame.draw.rect(surf, tcol, (x, ty + 10, int(width * target.hull / target.max_hull), 3))
        else:
            put("NO TARGET", x, rows[0], HUD_FAINT)

        put("MSL", x, rows[3], HUD_DIM)
        mx = x + font.render("MSL").get_width() + 6
        carried = world.kit(player).missile.carried
        if not carried:
            put("NONE", mx, rows[3], HUD_FAINT)
        pitch = min(16, max(3, (box.right - mx) // max(1, carried)))
        for i in range(carried):
            pip = (mx + i * pitch, rows[3], max(2, pitch - 4), lh)
            if i < player.missiles:
                pygame.draw.rect(surf, HUD_GREEN, pip)
            else:
                pygame.draw.rect(surf, HUD_FAINT, pip, 1)
        if player.rapid > 0:
            col = POWERUP_COLORS["rapid"]
            put(f"RAPID {player.rapid:.0f}", x, rows[4],
                col if player.rapid > 3 or int(self.clock * 6) % 2 else scale(col, 0.4))

    def _bars(self, surf, world, player, cx, cy):
        """Upright, see-through bars either side of the crosshair: throttle
        (with your speed under it) on the left; shields, hull (in a ship
        that has one) and gun heat on the right."""
        frac = max(0.0, player.shields / player.spec.max_shields)
        col = HUD_GREEN if frac > 0.5 else WARN if frac > 0.25 else DANGER
        h = surf.get_height()
        off = max(160, int(h * 0.33))            # clear of the mouse stick's ring
        self._bar(surf, cx - off, cy, 1, int(h * 0.24), player.throttle, HUD_GREEN,
                  "SPD", f"{player.speed:.0f}")
        self._bar(surf, cx + off, cy, -1, int(h * 0.24), frac, col, "SHLD", f"{frac * 100:.0f}%")
        if player.max_hull:
            off += 70
            hull = player.hull / player.max_hull
            col = HUD_GREEN if hull > 0.5 else WARN if hull > 0.25 else DANGER
            self._bar(surf, cx + off, cy, -1, int(h * 0.24), hull, col, "HULL", f"{math.ceil(hull * 100)}%")
        heat, value = player.heat, f"{player.heat * 100:.0f}%"
        col = HUD_GREEN if heat < 0.5 else WARN if heat < 0.8 else DANGER
        if player.overheated:                    # locked: count down the seconds left
            col = DANGER
            value = f"{math.ceil(heat * player.cool_time(world.kit(player).laser))}S"
            if (self.clock % 0.5) < 0.3:
                self.text(surf, "GUNS OVERHEATED", (cx, cy + 118), DANGER, center=True)
        self._bar(surf, cx + off + 70, cy, -1, int(h * 0.24), heat, col, "HEAT", value)

    def _bar(self, surf, x, y, inward, bh, frac, col, label, value):
        """One bar centred on (x, y), its label above and its value below.
        It has a line only on its inner side (inward: 1 = right, -1 = left),
        with a short tick at the top and bottom."""
        top, bottom = (self.font.render(s, True, col) for s in (label, value))
        gap = top.get_height() + 6
        layer = pygame.Surface((max(60, top.get_width(), bottom.get_width()), bh + 2 * gap),
                               pygame.SRCALPHA)
        mid = layer.get_width() // 2
        bar = pygame.Rect(mid - 8, gap, 16, bh)
        inner = bar.right - 1 if inward > 0 else bar.left
        pygame.draw.lines(layer, col, False, [(inner - 8 * inward, bar.top), (inner, bar.top),
                                              (inner, bar.bottom - 1), (inner - 8 * inward, bar.bottom - 1)])
        fill = int((bh - 6) * min(1.0, max(0.0, frac)))
        pygame.draw.rect(layer, col, (bar.x + 3, bar.bottom - 3 - fill, bar.width - 6, fill))
        layer.blit(top, top.get_rect(midtop=(mid, 0)))
        layer.blit(bottom, bottom.get_rect(midtop=(mid, bar.bottom + 6)))
        layer.set_alpha(BAR_ALPHA)
        surf.blit(layer, layer.get_rect(center=(x, y)))

    def _score(self, surf, world, player, w):
        self.text(surf, f"KILLS {player.kills}   DEATHS {player.deaths}", (20, 20), HUD_DIM)
        if not world.arena.walls:
            sx, _, sz = player.sector.tolist()
            self.text(surf, f"SECTOR {sx:+d} {sz:+d}", (w - 20, 20), HUD_DIM, right=True)

    def _radar(self, surf, world, player, camera, poses, center, r):
        """Top-down radar, heading up: you're at the centre, flying up the
        scope. The inner ring is half visual range and the rim visual range;
        anything farther sits dim on the rim, in its direction."""
        x0, y0 = center
        pygame.draw.circle(surf, HUD_DIM, (x0, y0), r, 1)
        pygame.draw.circle(surf, HUD_FAINT, (x0, y0), r // 2, 1)
        pygame.draw.line(surf, HUD_FAINT, (x0 - r, y0), (x0 + r, y0))
        pygame.draw.line(surf, HUD_FAINT, (x0, y0 - r), (x0, y0 + r))
        self.text(surf, "RADAR", (x0, y0 - r - 18), HUD_DIM, center=True)
        pygame.draw.lines(surf, HUD_GREEN, True, [(x0, y0 - 5), (x0 + 4, y0 + 4), (x0 - 4, y0 + 4)])
        if not player.alive:
            return
        ppos = poses[player.id][0]
        heading, _ = heading_climb(player.forward)
        ch, sh = math.cos(heading), math.sin(heading)
        rng = camera.view_range

        def spot(rel):
            """Scope position for an offset, and whether it's within range."""
            right = rel[0] * ch - rel[2] * sh
            ahead = rel[0] * sh + rel[2] * ch
            d = math.hypot(right, ahead)
            k = (r - 4) / rng if d <= rng else (r - 4) / max(d, 1e-6)
            return int(x0 + right * k), int(y0 - ahead * k), d <= rng

        for a, b in scope_walls(world.arena, ppos, heading, rng):
            k = (r - 4) / rng
            pygame.draw.aaline(surf, WALL_ON_SCOPE, (x0 + a[0] * k, y0 - a[1] * k), (x0 + b[0] * k, y0 - b[1] * k))
        for ship in world.ships.values():
            if ship is player or not ship.alive or ship.gunner:
                continue
            bx, by, near = spot(world.arena.delta(ppos, poses[ship.id][0]))
            col = PALETTE[ship.color]
            if not world.is_enemy(player, ship):
                col = scale(col, 0.6)
            if not near:
                col = scale(col, 0.45)
            if ship.is_gun and not near:
                continue                              # guns: only the ones close by
            if ship.is_turret and ship.id != player.target_id:
                continue                              # the carrier's bar is there already
            if ship.is_capital:                       # a bar: the big ship
                pygame.draw.rect(surf, col, (bx - 5, by - 2, 11, 5))
                if ship.id == player.target_id:
                    pygame.draw.rect(surf, col, (bx - 8, by - 5, 17, 11), 1)
            elif ship.id == player.target_id:
                pygame.draw.rect(surf, col, (bx - 3, by - 3, 7, 7), 1)
            elif ship.is_gun:
                pygame.draw.rect(surf, scale(col, 0.8), (bx - 1, by - 1, 3, 3))
            else:
                pygame.draw.circle(surf, col, (bx, by), 2)
        for pu in world.powerups:                     # power-ups in range: a small cross
            bx, by, near = spot(world.arena.delta(ppos, pu.pos))
            if not near:
                continue
            col = scale(POWERUP_COLORS[pu.kind], 0.8)
            pygame.draw.line(surf, col, (bx - 2, by), (bx + 2, by))
            pygame.draw.line(surf, col, (bx, by - 2), (bx, by + 2))
        for m in world.missiles:
            bx, by, near = spot(world.arena.delta(ppos, m.pos))
            if not near:
                continue
            col = DANGER if m.target_id == player.id else (230, 230, 230)
            pygame.draw.line(surf, col, (bx - 1, by), (bx + 1, by))


WALL_ON_SCOPE = scale(WALL_COLOR, 0.75)


def scope_walls(arena, pos, heading: float, reach: float) -> list:
    """The parts of the arena's walls within `reach`, for a heading-up radar: pairs
    of (right, ahead) points, in world units from `pos`. Ports are gaps."""
    if not arena.walls:
        return []
    ch, sh = math.cos(heading), math.sin(heading)
    out = []
    for axis, along in ((0, 2), (2, 0)):
        for wall in (0.0, arena.size):
            off = wall - float(pos[axis])
            if abs(off) >= reach:
                continue
            half = math.sqrt(reach * reach - off * off)
            lo, hi = max(-half, -float(pos[along])), min(half, arena.size - float(pos[along]))
            spans = [lo]                              # from, to, from, to ...: with gaps at the ports
            for p in sorted(arena.ports) if axis == 2 else ():
                spans += [p.x - p.half - float(pos[0]), p.x + p.half - float(pos[0])]
            spans.append(hi)
            for v0, v1 in zip(spans[::2], spans[1::2]):
                v0, v1 = max(v0, lo), min(v1, hi)
                if v0 < v1:
                    out.append(tuple((x * ch - z * sh, x * sh + z * ch) for x, z in
                                     ((off, v) if axis == 0 else (v, off) for v in (v0, v1))))
    return out


_pull_up_memo: list = [None, ""]


def pull_up(world, ship, seconds: float = 1.4) -> str:
    """The warning to show if the ship will hit the ground, a roof, a wall or a
    structure within `seconds` flying as it is, else "". (Worked out once per tick: the HUD and sound both ask.)"""
    key = (weakref.ref(world), world.tick, ship.id, seconds)     # (an id could be reused by the next world)
    if _pull_up_memo[0] == key:
        return _pull_up_memo[1]
    move = ship.velocity * seconds
    if ship.pos[1] + move[1] < world.tuning.terrain.clearance:
        warn = "PULL UP"
    elif world.arena.roof and ship.pos[1] + move[1] > world.arena.ceiling - world.tuning.terrain.clearance:
        warn = "DIVE"
    else:
        hit, _, k = world.terrain.segment_hits(world.arena, ship.pos[None, :], move[None, :],
                                               margin=ship.spec.radius * 0.6, ground=False)
        if hit[0]:
            warn = "DIVE" if world.terrain.hangs(int(k[0])) else "PULL UP"
        else:
            t, _ = world.arena.wall_times(ship.pos[None, :], move[None, :], ship.spec.radius * 0.8)
            warn = "TURN" if t[0] <= 1.0 else ""
    _pull_up_memo[:] = [key, warn]
    return warn
