"""Draws every structure on the base in one batch.

There are dozens of structures and they never move, so instead of drawing
them one model at a time, their edges are kept in one array: each frame the
ones in view are picked out, clipped and projected together.
"""
from __future__ import annotations

import numpy as np
import pygame

from .camera import Camera, clip_segments
from .models import STRUCTURE_COLOR, structure_model
from .wire import WireRenderer, fade


class StructureSet:
    def __init__(self, terrain):
        hangs = [terrain.hangs(k) for k in range(len(terrain))]
        self.base = terrain.center.copy()                    # footprint centres, on the ground or roof
        self.base[:, 1] = [terrain.top(k) if h else 0.0 for k, h in enumerate(hangs)]
        models = [structure_model(terrain.half[k], int(terrain.kind[k]), h) for k, h in enumerate(hangs)]
        self.radius = np.array([m.radius for m in models])
        # Every edge, as local endpoints and the structure it belongs to.
        a = [m.verts[m.edges[:, 0]] for m in models]
        b = [m.verts[m.edges[:, 1]] for m in models]
        self.a = np.concatenate(a) if a else np.zeros((0, 3))
        self.b = np.concatenate(b) if b else np.zeros((0, 3))
        self.owner = np.concatenate([np.full(len(m.edges), k) for k, m in enumerate(models)]) \
            if models else np.zeros(0, int)

    def draw(self, surf: pygame.Surface, cam: Camera, arena, wire: WireRenderer) -> int:
        if not len(self.base):
            return 0
        # Camera -> each structure. (What's seen through a port is drawn separately: see ports.py.)
        rel = self.base - cam.pos if arena.walls else arena.delta(cam.pos, self.base)
        dist = np.linalg.norm(rel, axis=1)
        c = cam.to_camera(rel)
        r = self.radius
        z = c[:, 2]
        # The same generous frustum test as Camera.sphere_visible, for all at once.
        zc = np.maximum(z, cam.near)
        vis = ((dist <= cam.view_range + r) & (z >= cam.near - r) & (z <= cam.view_range + r)
               & (np.abs(c[:, 0]) < zc * cam.cx / cam.focal + r * 1.5)
               & (np.abs(c[:, 1]) < zc * cam.cy / cam.focal + r * 1.5))
        pick = vis[self.owner]
        if not pick.any():
            return 0
        owner = self.owner[pick]
        a = cam.to_camera(self.a[pick] + rel[owner])
        b = cam.to_camera(self.b[pick] + rel[owner])
        a, b, keep = clip_segments(a, b, cam.near)
        if not len(a):
            return 0
        owner = owner[keep]
        sa, sb = cam.project(a), cam.project(b)
        shade = {int(k): fade(STRUCTURE_COLOR, wire.brightness_at(float(dist[k]))) for k in np.unique(owner)}
        line = pygame.draw.aaline
        for p, q, k in zip(sa.tolist(), sb.tolist(), owner.tolist()):
            line(surf, shade[k], p, q)
        return len(sa)
