"""Every number that sets the pace of the game, in one place.

One Tuning applies to everyone in a match: the player, the bots, and (in LAN
games) every machine, because the host's Tuning is the one the world uses.

Change any of it in settings.json under "tuning", for example:

    "tuning": {
        "arena_size": 5000,
        "ceiling": 800,
        "ship": {"max_speed": 500},
        "laser": {"hit_radius": 35}
    }

Only the values you list change; the rest keep the defaults below.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from functools import cached_property

from .capital import CapitalSpec
from .gunnery import GunnerSpec
from .hangar import CRAFT, PARTS, Kit, build_kits, known
from .powerups import PowerupSpec
from .ship import ShipSpec
from .terrain import GunSpec, TerrainSpec
from .weapons import LaserSpec, MissileSpec

# Aim assist: bolts fired this close (radians) to an enemy's lead point are
# steered onto it. A per-player preference, not part of the shared rules.
AIM_ASSIST = {"off": 0.0, "low": 0.045, "high": 0.09}
# That cone is for a ship at its slowest. It narrows steadily with speed, to
# this fraction of it at full throttle.
AIM_ASSIST_AT_FULL_SPEED = 0.5


SPECS = ("ship", "laser", "missile", "capital", "powerup", "terrain", "guns", "gunner")


def _tupleize(v):
    """JSON lists -> tuples (the specs are frozen, so they hold tuples)."""
    return tuple(_tupleize(x) for x in v) if isinstance(v, list) else v


def _craft_overrides(over: dict) -> dict:
    """The usable part of the player's changes to the ships in hangar.py."""
    out: dict = {}
    for cid, parts in over.items():
        if cid not in CRAFT or not isinstance(parts, dict):
            print(f"warning: unknown tuning.craft setting ignored: {cid}")
            continue
        for part, values in parts.items():
            if part not in PARTS or not isinstance(values, dict):
                print(f"warning: unknown tuning.craft.{cid} setting ignored: {part}")
                continue
            names = {f.name for f in dataclasses.fields(PARTS[part])}
            bad = set(values) - names
            if bad:
                print(f"warning: unknown tuning.craft.{cid}.{part} settings ignored: {sorted(bad)}")
            out.setdefault(cid, {})[part] = {k: _tupleize(v) for k, v in values.items() if k in names}
    return out


@dataclass(frozen=True)
class Tuning:
    arena_size: float = 4000.0             # the base is this wide, both ways (then it wraps, or ends in walls)
    ceiling: float = 650.0                 # highest altitude; ships level off here ...
    ceiling_band: float = 220.0            # ... and climb less steeply this far below it
    roof: bool = False                     # the ceiling is solid: things hang from it, ships crash into it
    walls: bool = False                    # the sides are solid too, instead of wrapping (but
                                           # carriers get ports to go through: see capital.port)
    view_range_fraction: float = 0.45      # how far you can see, as a fraction of the width
    ship: ShipSpec = field(default_factory=ShipSpec)
    laser: LaserSpec = field(default_factory=LaserSpec)
    missile: MissileSpec = field(default_factory=MissileSpec)
    capital: CapitalSpec = field(default_factory=CapitalSpec)
    powerup: PowerupSpec = field(default_factory=PowerupSpec)
    terrain: TerrainSpec = field(default_factory=TerrainSpec)
    guns: GunSpec = field(default_factory=GunSpec)
    gunner: GunnerSpec = field(default_factory=GunnerSpec)

    craft: dict = field(default_factory=dict)      # changes to the other ships: {craft: {part: {name: value}}}

    @cached_property
    def kits(self) -> dict[str, Kit]:
        return build_kits(self)

    def kit(self, craft: str) -> Kit:
        """The numbers this craft flies by."""
        return self.kits[known(craft)]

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
            if key in SPECS and isinstance(value, dict):
                spec = getattr(base, key)
                known = {f.name for f in dataclasses.fields(spec)}
                bad = set(value) - known
                if bad:
                    print(f"warning: unknown tuning.{key} settings ignored: {sorted(bad)}")
                fixed = {k: _tupleize(v) for k, v in value.items() if k in known}
                changes[key] = dataclasses.replace(spec, **fixed)
            elif key == "craft" and isinstance(value, dict):
                changes[key] = _craft_overrides(value)
            elif key in ("arena_size", "ceiling", "ceiling_band", "view_range_fraction"):
                changes[key] = float(value)
            elif key in ("roof", "walls"):
                changes[key] = bool(value)
            else:
                print(f"warning: unknown tuning setting ignored: {key}")
        return dataclasses.replace(base, **changes)

    def make_arena(self):
        from .arena import Arena
        return Arena(self.arena_size, self.ceiling, self.ceiling_band, self.roof, self.walls)

    def to_dict(self) -> dict:
        return dataclasses.asdict(self)
