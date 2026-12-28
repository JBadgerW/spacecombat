"""Perspective camera: world -> camera space -> screen, with near-plane clipping.

Camera space: x = right, y = up, z = forward (depth). Screen y grows downward.
"""
from __future__ import annotations

import math

import numpy as np

from ..sim.view import NEAR


class Camera:
    def __init__(self, width: int, height: int, fov_deg: float = 75.0,
                 near: float = NEAR, view_range: float = 2700.0):
        self.near = near
        self.view_range = view_range
        self.fov_deg = fov_deg
        self.resize(width, height)
        self.pos = np.zeros(3)
        self.R = np.eye(3)

    def resize(self, width: int, height: int) -> None:
        self.width, self.height = width, height
        self.cx, self.cy = width / 2.0, height / 2.0
        self.focal = self.cx / math.tan(math.radians(self.fov_deg) / 2.0)

    def set_view(self, pos: np.ndarray, R: np.ndarray) -> None:
        self.pos, self.R = pos, R

    def to_camera(self, rel: np.ndarray) -> np.ndarray:
        """Camera-relative world offsets (N,3) -> camera-space points (N,3)."""
        return rel @ self.R.T

    def project(self, cam: np.ndarray) -> np.ndarray:
        """Camera-space points with z > 0 (N,3) -> screen coordinates (N,2)."""
        inv = self.focal / cam[:, 2]
        return np.column_stack((self.cx + cam[:, 0] * inv, self.cy - cam[:, 1] * inv))

    def sphere_visible(self, center_cam: np.ndarray, radius: float) -> bool:
        """Rough frustum test for a bounding sphere in camera space."""
        x, y, z = center_cam
        if z < self.near - radius or z > self.view_range + radius:
            return False
        # Generous side tests (aspect-aware) so edges near the border are not culled.
        zx = max(z, self.near) * self.cx / self.focal
        zy = max(z, self.near) * self.cy / self.focal
        return abs(x) < zx + radius * 1.5 and abs(y) < zy + radius * 1.5


def clip_segments(a: np.ndarray, b: np.ndarray, near: float):
    """Clip camera-space segments a->b (N,3) against the plane z = near.

    Returns (a', b', keep_mask) where a'/b' are the clipped endpoints of the
    segments that survive.
    """
    za, zb = a[:, 2], b[:, 2]
    keep = (za >= near) | (zb >= near)
    a, b, za, zb = a[keep], b[keep], za[keep], zb[keep]
    a = a.copy()
    b = b.copy()
    behind_a = za < near
    if behind_a.any():
        t = (near - za[behind_a]) / (zb[behind_a] - za[behind_a])
        a[behind_a] = a[behind_a] + (b[behind_a] - a[behind_a]) * t[:, None]
    behind_b = zb < near
    if behind_b.any():
        t = (near - zb[behind_b]) / (za[behind_b] - zb[behind_b])
        b[behind_b] = b[behind_b] + (a[behind_b] - b[behind_b]) * t[:, None]
    return a, b, keep
