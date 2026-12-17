"""Power-ups (a match option): pickups floating in the arena.

Fly through one to take it:
  shield   - shields recharged to full, at once
  rapid    - rapid fire: twice the fire rate for a while
  missiles - missile rack refilled

A taken power-up reappears somewhere else after a delay, as a random kind.
Only fighters can take them (not capital ships).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

KINDS = ("shield", "rapid", "missiles")
LABELS = {"shield": "SHIELDS RECHARGED", "rapid": "RAPID FIRE", "missiles": "MISSILES RELOADED"}


@dataclass(frozen=True)
class PowerupSpec:
    count: int = 8                  # in the arena at once
    respawn: float = 12.0           # seconds before a taken one reappears elsewhere
    radius: float = 40.0            # pickup reach (added to the ship's radius)
    rapid_time: float = 10.0        # seconds of rapid fire
    rapid_factor: float = 0.5       # cooldown multiplier while rapid fire lasts
    clearance: float = 450.0        # don't appear this close to a capital ship


@dataclass
class Powerup:
    id: int
    kind: str
    pos: np.ndarray
