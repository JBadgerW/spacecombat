"""Reference grid (a match option): a faint 3D lattice of lines filling space.

Lines run along all three axes at a fixed spacing that divides the arena
evenly, so the lattice wraps seamlessly at the faces. It's purely visual: a
sense of speed, heading and roll when there's nothing else nearby.

Only lines within view range of the camera are drawn, cut into short pieces
so each piece can fade with its distance like everything else.
"""
from __future__ import annotations

import math

import numpy as np
import pygame

from .camera import Camera, clip_segments

GRID_COLOR = (55, 105, 190)
TARGET_SPACING = 500.0
REACH = 1300.0          # the grid fades out closer than ships do (keeps it light)


class ReferenceGrid:
    def __init__(self, arena_size: float, spacing: float = TARGET_SPACING):
        n = max(1, round(arena_size / spacing))
        self.spacing = arena_size / n            # divides the arena: seamless wrap
        self.piece = self.spacing / 2            # so do the pieces each line is cut into

    def segments(self, cam_pos: np.ndarray, reach: float) -> tuple[np.ndarray, np.ndarray]:
        """Camera-relative grid pieces near the camera: (starts (N,3), ends (N,3)).
        Pieces farther than `reach` are filtered out by the caller."""
        S, PIECE = self.spacing, self.piece
        steps = int(math.ceil(2 * reach / PIECE)) + 2
        starts = []
        for axis in range(3):
            b, c = [k for k in range(3) if k != axis]
            cb, cc, ca = cam_pos[b], cam_pos[c], cam_pos[axis]
            ib = np.arange(math.floor((cb - reach) / S), math.ceil((cb + reach) / S) + 1) * S - cb
            jc = np.arange(math.floor((cc - reach) / S), math.ceil((cc + reach) / S) + 1) * S - cc
            db, dc = np.meshgrid(ib, jc, indexing="ij")
            close = db * db + dc * dc < reach * reach
            db, dc = db[close], dc[close]                        # lines near enough to matter
            # Pieces start on whole multiples of PIECE along each line, so they
            # don't crawl as the camera moves.
            t = math.floor((ca - reach) / PIECE) * PIECE - ca + np.arange(steps) * PIECE
            p = np.zeros((len(db), steps, 3))
            p[:, :, axis] = t[None, :]
            p[:, :, b] = db[:, None]
            p[:, :, c] = dc[:, None]
            starts.append(p.reshape(-1, 3))
        a = np.concatenate(starts) if starts else np.zeros((0, 3))
        e = a.copy()
        PIECE = self.piece
        n = [len(x) for x in starts]
        off = 0
        for axis, k in enumerate(n):
            e[off:off + k, axis] += PIECE
            off += k
        return a, e

    def draw(self, surf: pygame.Surface, camera: Camera) -> int:
        reach = min(REACH, camera.view_range)
        a, b = self.segments(camera.pos, reach)
        if not len(a):
            return 0
        dist = np.linalg.norm((a + b) / 2, axis=1)
        near = dist < reach
        a, b, dist = a[near], b[near], dist[near]
        ca, cb, keep = clip_segments(camera.to_camera(a), camera.to_camera(b), camera.near)
        if not len(ca):
            return 0
        dist = dist[keep]
        sa, sb = camera.project(ca), camera.project(cb)
        w, h = surf.get_size()
        bright = (1.0 - dist / reach) ** 1.2
        line = pygame.draw.aaline
        drawn = 0
        for (x0, y0), (x1, y1), k in zip(sa.tolist(), sb.tolist(), bright.tolist()):
            if k < 0.04:
                continue
            if max(x0, x1) < 0 or min(x0, x1) > w or max(y0, y1) < 0 or min(y0, y1) > h:
                continue
            line(surf, (int(GRID_COLOR[0] * k), int(GRID_COLOR[1] * k), int(GRID_COLOR[2] * k)),
                 (x0, y0), (x1, y1))
            drawn += 1
        return drawn
