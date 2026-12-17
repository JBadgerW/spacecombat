"""Aiming helpers shared by the HUD lead pip and (later) the bots."""
from __future__ import annotations

import math

import numpy as np


def intercept_time(rel: np.ndarray, target_vel: np.ndarray, shot_speed: float) -> float | None:
    """Time for a shot at `shot_speed` to meet a target moving at `target_vel`.

    rel: target position relative to the shooter. Solves |rel + v t| = s t and
    returns the smallest positive t, or None if the shot can never catch up.
    """
    a = float(target_vel @ target_vel) - shot_speed * shot_speed
    b = 2.0 * float(rel @ target_vel)
    c = float(rel @ rel)
    if abs(a) < 1e-9:
        return -c / b if b < 0 else None
    disc = b * b - 4 * a * c
    if disc < 0:
        return None
    r = math.sqrt(disc)
    ts = [t for t in ((-b - r) / (2 * a), (-b + r) / (2 * a)) if t > 0]
    return min(ts) if ts else None


def lead_point(rel: np.ndarray, target_vel: np.ndarray, shot_speed: float) -> np.ndarray:
    """Where to aim (relative to the shooter) so a shot meets the target."""
    t = intercept_time(rel, target_vel, shot_speed)
    return rel if t is None else rel + target_vel * t
