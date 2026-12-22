"""Things that happen during a tick. World.step returns them so the renderer,
the sound system, the HUD and (later) the network can react."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class LaserFired:
    ship_id: int
    pos: np.ndarray
    vel: np.ndarray | None = None   # bolt velocity (lets LAN clients draw the bolt)


@dataclass
class Hit:
    target_id: int
    attacker_id: int        # 0 = nobody (e.g. world hazard)
    damage: float
    pos: np.ndarray
    kind: str = "laser"     # "laser", "missile", "ram" or "crash"


@dataclass
class Killed:
    victim_id: int
    killer_id: int          # 0 = nobody
    pos: np.ndarray
    R: np.ndarray
    vel: np.ndarray
    kind: str = "laser"


@dataclass
class Respawned:
    ship_id: int


@dataclass
class MissileFired:
    ship_id: int
    target_id: int
    pos: np.ndarray


@dataclass
class PowerupTaken:
    ship_id: int
    kind: str               # "shield", "rapid" or "missiles"
    pos: np.ndarray


@dataclass
class Impact:
    """A laser bolt stopped on the ground or a structure (sparks, no damage)."""
    pos: np.ndarray


@dataclass
class MissileGone:
    """A missile ran out of fuel (hits are reported as Hit events)."""
    pos: np.ndarray
