"""The ground: a grid of lines on the base's surface (y = 0), and the horizon.

Grid lines run east-west and north-south at a spacing that divides the
arena evenly, so the grid wraps seamlessly at the edges. It's what shows
your speed, height and heading when nothing else is near. Only lines
within reach of the camera are drawn, cut into short pieces so each piece
can fade with its distance like everything else. An arena with a solid roof
gets a second grid across it, in another colour.
"""
from __future__ import annotations

import math

import numpy as np
import pygame

from .camera import Camera, clip_segments

GROUND_COLOR = (40, 120, 90)
HORIZON_COLOR = (35, 90, 70)
ROOF_COLOR = (120, 105, 205)
TARGET_SPACING = 250.0
REACH = 1600.0


class GroundGrid:
    def __init__(self, arena_size: float, spacing: float = TARGET_SPACING):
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
        return np.concatenate(starts), np.concatenate(ends)

    def draw(self, surf: pygame.Surface, camera: Camera, height: float = 0.0, color=GROUND_COLOR) -> int:
        if height == 0.0:
            self._draw_horizon(surf, camera)
        reach = min(REACH, camera.view_range)
        a, b = self.segments(camera.pos, reach, height)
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

    def _draw_horizon(self, surf: pygame.Surface, camera: Camera) -> None:
        c = camera.to_camera(self.horizon)
        vis = c[:, 2] > 0.05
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
