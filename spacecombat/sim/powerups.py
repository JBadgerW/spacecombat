"""Power-ups (a match option): pickups floating in the arena.

Fly through one to take it:
  shield   - shields recharged to full, at once
  rapid    - rapid fire for a while, then the full fire rate until destroyed
  missiles - missile rack refilled

A taken power-up reappears somewhere else after a delay, as a random kind.
Only fighters can take them (not capital ships).

Players start every life with no missiles and slow guns. A destroyed fighter
drops what it had (its missiles, its full-rate guns) as pickups, even when the
match option is off. Drops vanish after a while and don't reappear.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

KINDS = ("shield", "rapid", "missiles")
LABELS = {"shield": "SHIELDS RECHARGED", "rapid": "RAPID FIRE", "missiles": "MISSILES LOADED"}


@dataclass(frozen=True)
class PowerupSpec:
    count: int = 8                  # in the arena at once
    respawn: float = 12.0           # seconds before a taken one reappears elsewhere
    radius: float = 40.0            # pickup reach (added to the ship's radius)
    rapid_time: float = 10.0        # seconds of rapid fire
    rapid_factor: float = 0.5       # cooldown multiplier while rapid fire lasts
    basic_factor: float = 2.0       # cooldown multiplier before a ship's first rapid fire
    drop_life: float = 30.0         # seconds before a destroyed ship's drops vanish
    clearance: float = 450.0        # don't appear this close to a capital ship


@dataclass
class Powerup:
    id: int
    kind: str
    pos: np.ndarray
    amount: int = 0                 # missiles in it (0 = a full rack)
    expires: float | None = None    # dropped by a destroyed ship: vanishes at this time
