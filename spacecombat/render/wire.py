"""Draws wireframe models in the wrap-around arena, with distance fade."""
from __future__ import annotations

import numpy as np
import pygame

from ..sim.arena import Arena
from .camera import Camera, clip_segments
from .models import Model


def fade(color, brightness: float):
    b = max(0.0, min(1.0, brightness))
    return (int(color[0] * b), int(color[1] * b), int(color[2] * b))


class WireRenderer:
    def __init__(self, camera: Camera, arena: Arena, fade_start: float = 0.55):
        self.camera = camera
        self.arena = arena
        self.fade_start = fade_start   # fraction of view range where fading begins
        self.lines_drawn = 0

    def brightness_at(self, dist: float) -> float:
        rng = self.camera.view_range
        start = rng * self.fade_start
        if dist <= start:
            return 1.0
        return max(0.0, 1.0 - (dist - start) / (rng - start))

    def draw_model(self, surf: pygame.Surface, model: Model, pos: np.ndarray,
                   R: np.ndarray, color) -> bool:
        """Draw one model. Returns True if anything was drawn."""
        cam = self.camera
        rel = self.arena.delta(cam.pos, pos)           # shortest way across the wrap
        dist = float(np.linalg.norm(rel))
        if dist > cam.view_range + model.radius:
            return False
        center = cam.to_camera(rel[None, :])[0]
        if not cam.sphere_visible(center, model.radius):
            return False

        world_v = model.verts @ R + rel                 # local -> world (camera-relative)
        cv = cam.to_camera(world_v)
        a, b, _ = clip_segments(cv[model.edges[:, 0]], cv[model.edges[:, 1]], cam.near)
        if len(a) == 0:
            return False
        sa, sb = cam.project(a), cam.project(b)
        col = fade(color, self.brightness_at(dist))
        line = pygame.draw.aaline
        for p, q in zip(sa.tolist(), sb.tolist()):
            line(surf, col, p, q)
        self.lines_drawn += len(sa)
        return True
