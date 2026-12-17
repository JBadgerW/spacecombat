"""Heads-up display.

Crosshair, mouse virtual stick, enemy brackets, current target with lead pip
and off-screen arrow, throttle, shields, score, kill feed, two-disc radar
(front and rear hemispheres), damage flash, death/respawn messages.
"""
from __future__ import annotations

import math

import numpy as np
import pygame

from ..sim.aim import lead_point
from ..sim.events import Hit, Killed, PowerupTaken, Respawned
from ..sim.powerups import LABELS as POWERUP_LABELS
from ..sim.rules import TEAMS, standings, team_scores
from .cockpit import CockpitPanel
from .models import PALETTE, POWERUP_COLORS
from .vecfont import Font

HUD_GREEN = (80, 255, 120)
HUD_DIM = (40, 130, 60)
HUD_FAINT = (25, 70, 35)
WARN = (255, 220, 70)
DANGER = (255, 70, 60)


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
                if (victim is not None and victim.is_capital and me is not None and me.team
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
                if killer and killer is not victim:
                    verb = "rammed" if e.kind == "ram" else "destroyed"
                    self.feed.append([f"{killer.name} {verb} {vn}", 5.0])
                elif e.kind == "asteroid":
                    self.feed.append([f"{vn} hit an asteroid", 5.0])
                else:
                    self.feed.append([f"{vn} was destroyed", 5.0])
                del self.feed[:-5]
                if e.victim_id == player_id:
                    self.killed_by = killer.name if killer and killer is not victim else ""
            elif isinstance(e, PowerupTaken) and e.ship_id == player_id:
                self.toast(POWERUP_LABELS.get(e.kind, e.kind.upper()), 2.5)
            elif isinstance(e, Respawned) and e.ship_id == player_id:
                self.killed_by = ""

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
            radar = ((w // 2 - r - 10, h - r - 18), (w // 2 + r + 10, h - r - 18), r)
        else:
            L = self.panel.draw(surf, player, self.small, blink=(self.clock % 0.5) < 0.3)
            self.panel_top = L.top
            radar = (L.radar_fwd, L.radar_aft, L.radar_r)

        if player.alive:
            self._crosshair(surf, cx, cy)
            if stick is not None:
                self._stick(surf, cx, cy, stick)
            self._targets(surf, world, player, camera, poses)
        self._radar(surf, world, player, camera, poses, *radar)
        self._gauges(surf, player, w, h, world.tuning.missile.carried)
        self._score(surf, player, w)

        self.draw_feed(surf)
        toast_y = (self.panel_top - 30) if self.panel_top else h - 170
        for i, (msg, _) in enumerate(self.toasts):
            self.text(surf, msg, (cx, toast_y - 22 * i), HUD_GREEN, center=True)

        if not player.alive:
            self.text(surf, "DESTROYED", (cx, cy - 40), DANGER, big=True, center=True)
            if self.killed_by:
                self.text(surf, f"BY {self.killed_by}", (cx, cy - 8), DANGER, center=True)
            self.text(surf, f"RESPAWN IN {max(0.0, player.respawn_timer):.0f}", (cx, cy + 20),
                      HUD_GREEN, center=True)
        elif player.invulnerable > 0:
            self.text(surf, "SPAWN SHIELD", (cx, cy + 60), WARN, center=True)

        if player.alive and player.incoming:
            self._incoming_warning(surf, world, player, w)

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
            if is_target:
                self._target_info(surf, ship, dist, w, h)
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
                lead = lead_point(rel, ship.velocity, world.tuning.laser.speed + player.speed)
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

    def _target_info(self, surf, ship, dist, w, h):
        x, y = w - 260, h - 190
        col = PALETTE[ship.color]
        self.text(surf, f"TGT {ship.name}", (x, y), col)
        self.text(surf, f"RNG {dist:5.0f}", (x, y + 18), HUD_DIM)
        frac = max(0.0, ship.shields / ship.spec.max_shields)
        pygame.draw.rect(surf, HUD_DIM, (x, y + 40, 120, 8), 1)
        pygame.draw.rect(surf, col, (x + 2, y + 42, int(116 * frac), 4))

    def _gauges(self, surf, player, w, h, player_carried: int = 4):
        # Throttle (left)
        bx, by, bh = 30, h - 220, 160
        pygame.draw.rect(surf, HUD_DIM, (bx, by, 14, bh), 1)
        fill = int(bh * player.throttle)
        pygame.draw.rect(surf, HUD_GREEN, (bx + 3, by + bh - fill, 8, fill))
        self.text(surf, "THR", (bx - 4, by + bh + 6), HUD_DIM)
        self.text(surf, f"SPD {player.speed:4.0f}", (bx + 24, by + bh - 16))

        # Missiles (above the shields)
        mx, my = w - 260, h - 112
        self.text(surf, "MSL", (mx, my), HUD_DIM)
        for i in range(player_carried):
            box = (mx + 40 + i * 16, my + 3, 10, 12)
            if i < player.missiles:
                pygame.draw.rect(surf, HUD_GREEN, box)
            else:
                pygame.draw.rect(surf, HUD_FAINT, box, 1)
        if player.rapid > 0:
            col = POWERUP_COLORS["rapid"]
            self.text(surf, f"RAPID {player.rapid:2.0f}", (mx + 120, my), col if player.rapid > 3 or
                      int(self.clock * 6) % 2 else scale(col, 0.4))

        # Shields (bottom right)
        frac = max(0.0, player.shields / player.spec.max_shields)
        col = HUD_GREEN if frac > 0.5 else WARN if frac > 0.25 else DANGER
        x, y = w - 260, h - 60
        self.text(surf, f"SHIELDS {frac * 100:3.0f}%", (x, y - 20), col)
        pygame.draw.rect(surf, HUD_DIM, (x, y, 220, 14), 1)
        pygame.draw.rect(surf, col, (x + 3, y + 3, int(214 * frac), 8))

        sx, sy, sz = player.sector.tolist()
        self.text(surf, f"SECTOR {sx:+d} {sy:+d} {sz:+d}", (w - 20, 20), HUD_DIM, right=True)

    def _score(self, surf, player, w):
        self.text(surf, f"KILLS {player.kills}   DEATHS {player.deaths}", (20, 20), HUD_DIM)

    def _radar(self, surf, world, player, camera, poses, fwd, aft, r):
        """Two discs: everything in front of you (left), everything behind (right).

        A blip's position in a disc is the direction you'd turn to face it: dead
        center of the front disc is straight ahead, center of the rear disc is
        straight behind. Bright blips are within visual range.
        """
        (fx, y0), (rx, _) = fwd, aft
        for x, label in ((fx, "FWD"), (rx, "AFT")):
            pygame.draw.circle(surf, HUD_DIM, (x, y0), r, 1)
            pygame.draw.circle(surf, HUD_FAINT, (x, y0), r // 2, 1)
            pygame.draw.line(surf, HUD_FAINT, (x - r, y0), (x + r, y0))
            pygame.draw.line(surf, HUD_FAINT, (x, y0 - r), (x, y0 + r))
            self.text(surf, label, (x, y0 - r - 18), HUD_DIM, center=True)
        if not player.alive:
            return
        ppos = poses[player.id][0]
        for ship in world.ships.values():
            if ship is player or not ship.alive:
                continue
            rel = world.arena.delta(ppos, poses[ship.id][0])
            dist = float(np.linalg.norm(rel))
            if dist < 1e-6:
                continue
            c = camera.to_camera(rel[None, :])[0] / dist
            x = fx if c[2] >= 0 else rx
            bx, by = int(x + c[0] * (r - 3)), int(y0 - c[1] * (r - 3))
            col = PALETTE[ship.color]
            if not world.is_enemy(player, ship):
                col = scale(col, 0.6)
            if dist > camera.view_range:
                col = scale(col, 0.45)
            if ship.is_capital:                       # a bar: the big ship
                pygame.draw.rect(surf, col, (bx - 5, by - 2, 11, 5))
                if ship.id == player.target_id:
                    pygame.draw.rect(surf, col, (bx - 8, by - 5, 17, 11), 1)
            elif ship.id == player.target_id:
                pygame.draw.rect(surf, col, (bx - 3, by - 3, 7, 7), 1)
            else:
                pygame.draw.circle(surf, col, (bx, by), 2)
        for pu in world.powerups:                     # power-ups in view: a small cross
            rel = world.arena.delta(ppos, pu.pos)
            dist = float(np.linalg.norm(rel))
            if dist < 1e-6 or dist > camera.view_range:
                continue
            c = camera.to_camera(rel[None, :])[0] / dist
            x = fx if c[2] >= 0 else rx
            bx, by = int(x + c[0] * (r - 3)), int(y0 - c[1] * (r - 3))
            col = scale(POWERUP_COLORS[pu.kind], 0.8)
            pygame.draw.line(surf, col, (bx - 2, by), (bx + 2, by))
            pygame.draw.line(surf, col, (bx, by - 2), (bx, by + 2))
        for m in world.missiles:
            rel = world.arena.delta(ppos, m.pos)
            dist = float(np.linalg.norm(rel))
            if dist < 1e-6 or dist > camera.view_range:
                continue
            c = camera.to_camera(rel[None, :])[0] / dist
            x = fx if c[2] >= 0 else rx
            col = DANGER if m.target_id == player.id else (230, 230, 230)
            pygame.draw.line(surf, col, (int(x + c[0] * (r - 3)) - 1, int(y0 - c[1] * (r - 3))),
                             (int(x + c[0] * (r - 3)) + 1, int(y0 - c[1] * (r - 3))))
