"""The stars in the sky.

SkyStars: directions only (infinitely far), all above the horizon. They
rotate with you but never move, so they are your attitude reference.
"""
from __future__ import annotations

import numpy as np
import pygame

from .camera import Camera


class SkyStars:
    def __init__(self, count: int = 600, seed: int = 11):
        rng = np.random.default_rng(seed)
        d = rng.normal(size=(count, 3))
        d[:, 1] = np.abs(d[:, 1]) + 0.04             # the sky is above the horizon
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
