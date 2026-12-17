"""Phosphor glow: a soft halo around everything bright, like a vector CRT.

The finished frame is shrunk to a quarter size (which averages it), blurred
there (shrinking it again and stretching it back), brightened through a
soft curve, stretched back to full size and added on top of the frame.
Everything heavy happens on the small image, so the pass costs a few ms.

pygame's smoothscale stretches "corner to corner" (the first and last pixels
line up) rather than "centre to centre", which would make the halo drift
away from the lines toward the screen edges. Measured: stretching n pixels
to k*n - k pixels makes one small pixel exactly k big ones, shifted by k/2;
so that is the size used (the leftover shift cancels out end to end).
"""
from __future__ import annotations

import numpy as np
import pygame

LEVELS = {"off": 0.0, "low": 1.5, "high": 3.2}


def _curve(gain: float) -> np.ndarray:
    """Brightness lookup: faint lines get lifted a lot, big bright areas only a
    little (so the shield bar or an explosion doesn't wash out to white)."""
    x = np.arange(256, dtype=np.float32) * gain
    y = 300.0 * x / (x + 170.0)
    return np.clip(y, 0, 255).astype(np.uint8)


class Glow:
    def __init__(self, level: str = "low"):
        self.level = level
        self._size = None
        self._lut_for = None

    @property
    def gain(self) -> float:
        return LEVELS.get(self.level, 0.0)

    def apply(self, surf: pygame.Surface) -> None:
        gain = self.gain
        if gain <= 0:
            return
        size = surf.get_size()
        if self._size != size:
            self._size = size
            q = (max(1, size[0] // 4), max(1, size[1] // 4))
            self.quarter = pygame.Surface(q)
            self.eighth = pygame.Surface((max(1, q[0] // 2), max(1, q[1] // 2)))
            e = self.eighth.get_size()
            self.wide_size = (2 * e[0] - 2, 2 * e[1] - 2)
            self.full_size = (4 * q[0] - 4, 4 * q[1] - 4)
            self.full = pygame.Surface(self.full_size)
        if self._lut_for != gain:
            self._lut_for = gain
            self.lut = _curve(gain)
        sm = pygame.transform.smoothscale
        sm(surf, self.quarter.get_size(), self.quarter)
        sm(self.quarter, self.eighth.get_size(), self.eighth)
        wide = sm(self.eighth, self.wide_size)
        self.quarter.blit(wide, (1, 1), special_flags=pygame.BLEND_ADD)
        px = pygame.surfarray.pixels3d(self.quarter)
        px[...] = self.lut[px]
        del px
        sm(self.quarter, self.full_size, self.full)
        surf.blit(self.full, (0, 0), special_flags=pygame.BLEND_ADD)
