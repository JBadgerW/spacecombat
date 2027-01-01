"""The ground: a grid of lines on the base's surface (y = 0), and the horizon.

Grid lines run east-west and north-south at a spacing that divides the
arena evenly, so the grid wraps seamlessly at the edges. It's what shows
your speed, height and heading when nothing else is near. Only lines
within reach of the camera are drawn, cut into short pieces so each piece
can fade with its distance like everything else. An arena with a solid roof
gets a second grid across it, in another colour. In one with walls both grids
stop at them, and the walls have a grid of their own.
"""
from __future__ import annotations

import math

import numpy as np
import pygame

from ..sim.rules import TEAM_COLORS
from .camera import Camera, clip_segments
from .models import PALETTE

GROUND_COLOR = (40, 120, 90)
HORIZON_COLOR = (35, 90, 70)
ROOF_COLOR = (120, 105, 205)
WALL_COLOR = (75, 155, 205)
TARGET_SPACING = 250.0
REACH = 1600.0


class GroundGrid:
    def __init__(self, arena_size: float, spacing: float = TARGET_SPACING, walls: bool = False):
        self.size = arena_size if walls else None     # where the grid stops, if it does
        n = max(1, round(arena_size / spacing))
        self.spacing = arena_size / n            # divides the arena: seamless wrap
        self.piece = self.spacing                # so do the pieces each line is cut into
        # The horizon: directions all round, level with the ground.
        a = np.linspace(0.0, 2 * math.pi, 73)
        self.horizon = np.column_stack((np.sin(a), np.zeros_like(a), np.cos(a)))

    def segments(self, cam_pos: np.ndarray, reach: float, height: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        """Camera-relative grid pieces near the camera: (starts (N,3), ends (N,3))."""
        S, PIECE = self.spacing, self.piece
        steps = int(math.ceil(2 * reach / PIECE)) + 2
        starts, ends = [], []
        for axis, across in ((0, 2), (2, 0)):    # lines running along x, then along z
            ca, cc = cam_pos[axis], cam_pos[across]
            offs = np.arange(math.floor((cc - reach) / S), math.ceil((cc + reach) / S) + 1) * S - cc
            # Pieces start on whole multiples of PIECE along each line, so they
            # don't crawl as the camera moves.
            t = math.floor((ca - reach) / PIECE) * PIECE - ca + np.arange(steps) * PIECE
            p = np.zeros((len(offs), steps, 3))
            p[:, :, axis] = t[None, :]
            p[:, :, across] = offs[:, None]
            p[:, :, 1] = height - cam_pos[1]
            p = p.reshape(-1, 3)
            e = p.copy()
            e[:, axis] += PIECE
            starts.append(p)
            ends.append(e)
        a, b = np.concatenate(starts), np.concatenate(ends)
        if self.size is not None:
            mid = (a + b)[:, [0, 2]] / 2 + cam_pos[[0, 2]]
            inside = ((mid > -1.0) & (mid < self.size + 1.0)).all(axis=1)
            a, b = a[inside], b[inside]
        return a, b

    def draw(self, surf: pygame.Surface, camera: Camera, height: float = 0.0, color=GROUND_COLOR,
             horizon: bool = True) -> int:
        if height == 0.0 and horizon:
            self._draw_horizon(surf, camera)
        reach = min(REACH, camera.view_range)
        return draw_pieces(surf, camera, *self.segments(camera.pos, reach, height), reach, color)

    def _draw_horizon(self, surf: pygame.Surface, camera: Camera) -> None:
        c = camera.to_camera(self.horizon)
        vis = c[:, 2] > 0.05
        if self.size is not None:                # hidden behind any wall that's near enough to see
            d, p = self.horizon, camera.pos
            room = np.where(d > 0, self.size - p, p) / np.maximum(np.abs(d), 1e-9)
            vis &= np.minimum(room[:, 0], room[:, 2]) > min(REACH, camera.view_range)
        pts = camera.project(c[vis]) if vis.any() else []
        # Consecutive visible directions make the line (it's a loop: fix the seam).
        idx = np.nonzero(vis)[0]
        run: list = []
        for j, k in enumerate(idx.tolist()):
            if run and k != idx[j - 1] + 1:
                if len(run) > 1:
                    pygame.draw.aalines(surf, HORIZON_COLOR, False, run)
                run = []
            run.append(tuple(pts[j]))
        if len(run) > 1:
            pygame.draw.aalines(surf, HORIZON_COLOR, False, run)


class WallGrid:
    """The four walls of a walled arena, as a grid that meets the floor's and roof's."""

    def __init__(self, arena, spacing: float = TARGET_SPACING):
        L, top = arena.size, arena.ceiling
        n, rows = max(1, round(L / spacing)), max(1, round(top / spacing))
        along, up = np.linspace(0.0, L, n + 1), np.linspace(0.0, top, rows + 1)
        a, b = [], []
        for axis, other in ((0, 2), (2, 0)):
            for wall in (0.0, L):
                def point(v, y):
                    p = np.zeros(3)
                    p[axis], p[other], p[1] = wall, v, y
                    return p
                for v in along:                  # uprights
                    a += [point(v, y) for y in up[:-1]]
                    b += [point(v, y) for y in up[1:]]
                for y in up:                     # level lines
                    a += [point(v, y) for v in along[:-1]]
                    b += [point(v, y) for v in along[1:]]
        for port in arena.ports:
            a, b = _cut_out(a, b, port, top)
        self.a, self.b = np.array(a), np.array(b)
        # Each port has a frame, in its carrier's colour.
        self.frames = []
        for p in arena.ports:
            low, high = max(p.low, 0.0), min(p.high, top)
            corners = [(p.x - p.half, low), (p.x - p.half, high), (p.x + p.half, high), (p.x + p.half, low)]
            pts = np.array([[(x, y, z) for x, y in corners] for z in (0.0, L)])
            self.frames.append((pts.reshape(-1, 3), np.roll(pts, -1, axis=1).reshape(-1, 3),
                                PALETTE[TEAM_COLORS[p.team]]))

    def draw(self, surf: pygame.Surface, camera: Camera) -> int:
        reach = min(REACH, camera.view_range)
        for a, b, color in self.frames:
            draw_pieces(surf, camera, a - camera.pos, b - camera.pos, reach, color)
        return draw_pieces(surf, camera, self.a - camera.pos, self.b - camera.pos, reach, WALL_COLOR)


def _cut_out(a: list, b: list, port, top: float) -> tuple[list, list]:
    """Wall lines a -> b (each upright or level) without the parts across a port."""
    lo = np.array([port.x - port.half, max(port.low, 0.0)])
    hi = np.array([port.x + port.half, min(port.high, top)])
    out_a, out_b = [], []
    for p, q in zip(a, b):
        run = 0 if p[0] != q[0] else 1                     # which way it goes: x or y
        if p[2] != q[2] or not lo[1 - run] < p[1 - run] < hi[1 - run]:
            out_a.append(p)
            out_b.append(q)
            continue
        for start, end in ((p[run], min(q[run], lo[run])), (max(p[run], hi[run]), q[run])):
            if start < end:
                s, e = p.copy(), q.copy()
                s[run], e[run] = start, end
                out_a.append(s)
                out_b.append(e)
    return out_a, out_b


def draw_pieces(surf: pygame.Surface, camera: Camera, a: np.ndarray, b: np.ndarray, reach: float, color) -> int:
    """Draw camera-relative grid pieces a -> b, fading to nothing at `reach`."""
    dist = np.linalg.norm((a + b) / 2, axis=1)
    near = dist < reach
    a, b, dist = a[near], b[near], dist[near]
    ca, cb, keep = clip_segments(camera.to_camera(a), camera.to_camera(b), camera.near)
    if not len(ca):
        return 0
    dist = dist[keep]
    sa, sb = camera.project(ca), camera.project(cb)
    w, h = surf.get_size()
    bright = (1.0 - dist / reach) ** 1.1
    line = pygame.draw.aaline
    drawn = 0
    for (x0, y0), (x1, y1), k in zip(sa.tolist(), sb.tolist(), bright.tolist()):
        if k < 0.04:
            continue
        if max(x0, x1) < 0 or min(x0, x1) > w or max(y0, y1) < 0 or min(y0, y1) > h:
            continue
        line(surf, (int(color[0] * k), int(color[1] * k), int(color[2] * k)),
             (x0, y0), (x1, y1))
        drawn += 1
    return drawn
