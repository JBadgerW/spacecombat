"""Two layers of stars.

NearStars: points that live inside the arena and wrap with it. They give
parallax, so you can feel your speed, and they keep flowing seamlessly when
you cross a face of the cube.

SkyStars: directions only (infinitely far). They rotate with you but never
move, so they are your attitude reference.
"""
from __future__ import annotations

import numpy as np
import pygame

from ..math3d import normalize
from ..sim.arena import Arena
from .camera import Camera


class NearStars:
    def __init__(self, arena: Arena, count: int = 1800, seed: int = 7):
        rng = np.random.default_rng(seed)
        self.arena = arena
        self.points = rng.uniform(0, arena.size, size=(count, 3))

    def draw(self, surf: pygame.Surface, cam: Camera) -> None:
        rel = self.arena.delta(cam.pos, self.points)
        cpts = cam.to_camera(rel)
        z = cpts[:, 2]
        vis = (z > cam.near * 4) & (z < cam.view_range)
        cpts = cpts[vis]
        if len(cpts) == 0:
            return
        scr = cam.project(cpts)
        dist = np.linalg.norm(cpts, axis=1)
        bright = np.clip(1.0 - dist / cam.view_range, 0.0, 1.0) ** 1.5
        w, h = cam.width, cam.height
        for (x, y), b, d in zip(scr.tolist(), bright.tolist(), dist.tolist()):
            if 0 <= x < w and 0 <= y < h:
                g = int(60 + 195 * b)
                if d < 250:
                    pygame.draw.rect(surf, (g, g, g), (int(x), int(y), 2, 2))
                else:
                    surf.set_at((int(x), int(y)), (g, g, g))


class SkyStars:
    def __init__(self, count: int = 600, seed: int = 11):
        rng = np.random.default_rng(seed)
        d = rng.normal(size=(count, 3))
        self.dirs = d / np.linalg.norm(d, axis=1, keepdims=True)
        self.shade = rng.integers(35, 90, size=count)

    def draw(self, surf: pygame.Surface, cam: Camera) -> None:
        c = cam.to_camera(self.dirs)
        vis = c[:, 2] > 0.05
        scr = cam.project(c[vis])
        w, h = cam.width, cam.height
        for (x, y), g in zip(scr.tolist(), self.shade[vis].tolist()):
            if 0 <= x < w and 0 <= y < h:
                surf.set_at((int(x), int(y)), (g, g, g + 15))
