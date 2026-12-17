"""Small 3D math helpers.

Orientation convention used everywhere in the game:
    An orientation is a 3x3 array R whose ROWS are the object's basis vectors
    expressed in world coordinates:
        R[0] = right, R[1] = up, R[2] = forward
    Local -> world:   world = local @ R
    World -> local:   local = world @ R.T
    The basis is right-handed: cross(right, up) == forward.
"""
from __future__ import annotations

import math

import numpy as np

IDENTITY = np.eye(3)


def normalize(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-12 else v


def orthonormalize(R: np.ndarray) -> np.ndarray:
    """Remove numeric drift, keeping forward as the most trusted axis."""
    f = normalize(R[2])
    u = R[1] - np.dot(R[1], f) * f
    u = normalize(u)
    r = np.cross(u, f)
    return np.array([r, u, f])


def rotate_local(R: np.ndarray, pitch: float, yaw: float, roll: float) -> np.ndarray:
    """Rotate an orientation by angles (radians) about its OWN axes.

    pitch > 0: nose up.   yaw > 0: nose right.   roll > 0: right wing down.
    """
    r, u, f = R[0], R[1], R[2]
    if pitch:
        c, s = math.cos(pitch), math.sin(pitch)
        f, u = c * f + s * u, c * u - s * f
    if yaw:
        c, s = math.cos(yaw), math.sin(yaw)
        f, r = c * f + s * r, c * r - s * f
    if roll:
        c, s = math.cos(roll), math.sin(roll)
        r, u = c * r - s * u, c * u + s * r
    return orthonormalize(np.array([r, u, f]))


def look_rotation(forward: np.ndarray, up_hint: np.ndarray | None = None) -> np.ndarray:
    """Orientation whose forward axis points along `forward`."""
    f = normalize(np.asarray(forward, dtype=float))
    if up_hint is None:
        up_hint = np.array([0.0, 1.0, 0.0])
    if abs(np.dot(f, normalize(up_hint))) > 0.99:
        up_hint = np.array([0.0, 0.0, 1.0]) if abs(f[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    r = normalize(np.cross(up_hint, f))
    u = np.cross(f, r)
    return np.array([r, u, f])


def random_rotation(rng: np.random.Generator) -> np.ndarray:
    f = normalize(rng.normal(size=3))
    up = normalize(rng.normal(size=3))
    return look_rotation(f, up)


def lerp_rotation(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    """Cheap blend between two nearby orientations (good for frame interpolation)."""
    return orthonormalize(a + (b - a) * t)
