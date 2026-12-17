"""Every number that sets the pace of the game, in one place.

One Tuning applies to everyone in a match: the player, the bots, and (in LAN
games) every machine, because the host's Tuning is the one the world uses.

Change any of it in settings.json under "tuning", for example:

    "tuning": {
        "arena_size": 5000,
        "ship": {"max_speed": 500},
        "laser": {"hit_radius": 35}
    }

Only the values you list change; the rest keep the defaults below.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

from .asteroids import AsteroidSpec
from .capital import CapitalSpec
from .powerups import PowerupSpec
from .ship import ShipSpec
from .weapons import LaserSpec, MissileSpec

# Aim assist: bolts fired this close (radians) to an enemy's lead point are
# steered onto it. A per-player preference, not part of the shared rules.
AIM_ASSIST = {"off": 0.0, "low": 0.045, "high": 0.09}


def _tupleize(v):
    """JSON lists -> tuples (the specs are frozen, so they hold tuples)."""
    return tuple(_tupleize(x) for x in v) if isinstance(v, list) else v


@dataclass(frozen=True)
class Tuning:
    arena_size: float = 4000.0
    view_range_fraction: float = 0.45      # how far you can see, as a fraction of the cube
    ship: ShipSpec = field(default_factory=ShipSpec)
    laser: LaserSpec = field(default_factory=LaserSpec)
    missile: MissileSpec = field(default_factory=MissileSpec)
    capital: CapitalSpec = field(default_factory=CapitalSpec)
    powerup: PowerupSpec = field(default_factory=PowerupSpec)
    asteroid: AsteroidSpec = field(default_factory=AsteroidSpec)

    @property
    def view_range(self) -> float:
        return self.arena_size * self.view_range_fraction

    @staticmethod
    def from_overrides(over: dict | None) -> "Tuning":
        """Defaults, with any values from `over` (e.g. settings.json "tuning") applied."""
        base = Tuning()
        if not over:
            return base
        changes = {}
        for key, value in over.items():
            if key in ("ship", "laser", "missile", "capital", "powerup", "asteroid") and isinstance(value, dict):
                spec = getattr(base, key)
                known = {f.name for f in dataclasses.fields(spec)}
                bad = set(value) - known
                if bad:
                    print(f"warning: unknown tuning.{key} settings ignored: {sorted(bad)}")
                fixed = {k: _tupleize(v) for k, v in value.items() if k in known}
                changes[key] = dataclasses.replace(spec, **fixed)
            elif key in ("arena_size", "view_range_fraction"):
                changes[key] = float(value)
            else:
                print(f"warning: unknown tuning setting ignored: {key}")
        return dataclasses.replace(base, **changes)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)
