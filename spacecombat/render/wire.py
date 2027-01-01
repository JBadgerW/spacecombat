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

    def draw_carrier(self, surf: pygame.Surface, model: Model, pos: np.ndarray, R: np.ndarray, color) -> None:
        """Draw a carrier. One that's partway through a port shows at both, cut off
        at the walls (ports.py draws the rest of it, as seen through the opening)."""
        L = self.arena.size
        if not self.arena.ports:
            self.draw_model(surf, model, pos, R, color)
            return
        cam = self.camera
        for shift in (-L, 0.0, L):
            at = pos + np.array([0.0, 0.0, shift])
            if not -model.radius < at[2] < L + model.radius:
                continue
            rel = at - cam.pos
            dist = float(np.linalg.norm(rel))
            if dist > cam.view_range + model.radius or not cam.sphere_visible(cam.to_camera(rel[None, :])[0], model.radius):
                continue
            v = model.verts @ R + at
            a, b, _ = clip_segments(v[model.edges[:, 0]], v[model.edges[:, 1]], 0.0)          # z >= 0 ...
            flip = np.array([1.0, 1.0, -1.0])
            a, b, _ = clip_segments(a * flip, b * flip, -L)                                   # ... and z <= L
            a, b, _ = clip_segments(cam.to_camera(a * flip - cam.pos), cam.to_camera(b * flip - cam.pos), cam.near)
            if not len(a):
                continue
            col = fade(color, self.brightness_at(dist))
            for p, q in zip(cam.project(a).tolist(), cam.project(b).tolist()):
                pygame.draw.aaline(surf, col, p, q)
            self.lines_drawn += len(a)

    def draw_segments(self, surf: pygame.Surface, centers: np.ndarray, halves: np.ndarray,
                      colors, alphas: np.ndarray | None = None) -> None:
        """Draw free line segments (laser bolts, debris).

        centers: (N,3) world positions of segment midpoints (wrapped).
        halves:  (N,3) half-length vectors; each segment is center +/- half.
        colors:  one RGB tuple or a list of N tuples.
        alphas:  optional (N,) extra brightness multipliers (0..1).
        """
        if len(centers) == 0:
            return
        cam = self.camera
        rel = self.arena.delta(cam.pos, centers)
        dist = np.linalg.norm(rel, axis=1)
        vis = dist < cam.view_range
        if not vis.any():
            return
        idx = np.nonzero(vis)[0]
        rel, h = rel[idx], halves[idx]
        a, b, keep = clip_segments(cam.to_camera(rel - h), cam.to_camera(rel + h), cam.near)
        if len(a) == 0:
            return
        idx = idx[keep]
        sa, sb = cam.project(a), cam.project(b)
        single = isinstance(colors, tuple)
        line = pygame.draw.aaline
        for j, (p, q) in enumerate(zip(sa.tolist(), sb.tolist())):
            k = idx[j]
            bright = self.brightness_at(float(dist[k]))
            if alphas is not None:
                bright *= float(alphas[k])
            if bright <= 0.02:
                continue
            line(surf, fade(colors if single else colors[k], bright), p, q)
        self.lines_drawn += len(sa)
