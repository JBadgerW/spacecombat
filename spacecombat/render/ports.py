"""What you see through the ports in an arena's walls: the far end of the cavern.

A port joins the north and south walls, so looking out of one you look in at
the other. That view is the ordinary scenery drawn again from a camera moved
one arena's length along, and only inside the opening's outline on screen.
"""
from __future__ import annotations

import numpy as np
import pygame

from .camera import Camera


def opening_on_screen(cam: Camera, port, z: float, top: float) -> pygame.Rect | None:
    """The screen rectangle around a port's opening in the wall at z, or None."""
    low, high = max(port.low, 0.0), min(port.high, top)
    corners = np.array([(port.x - port.half, low, z), (port.x - port.half, high, z),
                        (port.x + port.half, high, z), (port.x + port.half, low, z)])
    c = cam.to_camera(corners - cam.pos)
    pts = []
    for p, q in zip(c, np.roll(c, -1, axis=0)):          # cut off whatever is behind the camera
        if p[2] >= cam.near:
            pts.append(p)
        if (p[2] >= cam.near) != (q[2] >= cam.near):
            pts.append(p + (q - p) * (cam.near - p[2]) / (q[2] - p[2]))
    if not pts:
        return None
    s = cam.project(np.array(pts))
    x0, y0 = np.clip(s.min(axis=0), -10.0, 1e5)
    x1, y1 = np.clip(s.max(axis=0), -10.0, 1e5)
    r = pygame.Rect(int(x0), int(y0), int(x1 - x0) + 2, int(y1 - y0) + 2).clip((0, 0, cam.width, cam.height))
    return r if r.w and r.h else None


def draw_through_ports(surf: pygame.Surface, cam: Camera, arena, draw_scene) -> None:
    """Call draw_scene() with the camera moved and drawing limited, for each port in sight."""
    here, clip = cam.pos, surf.get_clip()
    for port in arena.ports:
        for z, shift in ((0.0, arena.size), (arena.size, -arena.size)):
            if np.linalg.norm(here - np.array([port.x, here[1], z])) > cam.view_range:
                continue
            rect = opening_on_screen(cam, port, z, arena.ceiling)
            if rect is None:
                continue
            surf.set_clip(rect.clip(clip))
            cam.pos = here + np.array([0.0, 0.0, shift])
            try:
                draw_scene()
            finally:
                cam.pos = here
                surf.set_clip(clip)
