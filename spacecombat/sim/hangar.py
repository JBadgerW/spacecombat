"""The ships a pilot can fly.

The Dart is the yardstick: it flies by the match's ordinary ship, laser and
missile numbers (see tuning.py). Every other craft is listed here as what it
does differently. To try other numbers without touching the code, put them in
settings.json under "tuning", for example:

    "tuning": {"craft": {"gnat": {"ship": {"yaw_rate": 1.8}, "laser": {"damage": 9}}}}

Adding a craft takes an entry in CRAFT and a wireframe in render/models.py.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

from .ship import ShipSpec
from .weapons import LaserSpec, MissileSpec

DART, GNAT, ANVIL, MAUL = "dart", "gnat", "anvil", "maul"


@dataclass(frozen=True)
class Craft:
    name: str
    hint: str                                       # for the menus: strengths, then weaknesses
    ship: dict = field(default_factory=dict)        # changes to ShipSpec,
    laser: dict = field(default_factory=dict)       # LaserSpec
    missile: dict = field(default_factory=dict)     # and MissileSpec
    ordnance: str = "MISSILES"
    loaded: bool = False                            # starts every life with a full rack, whoever flies it


CRAFT = {
    DART: Craft("DART", "All-rounder: no great weakness, and a hull that holds for a while after its shields are gone"),
    GNAT: Craft(
        "GNAT", "Dogfighter: out-turns everything, can stop dead, guns barely heat up. Thin shields, no missiles",
        ship={"min_speed": 0.0, "max_speed": 330.0, "yaw_rate": 2.0, "max_climb": 0.8,
              "max_shields": 55.0, "max_hull": 0.0, "radius": 15.0, "hit_radius": 22.0},
        laser={"damage": 8.0, "heat_time": 15.0, "muzzles": ((-17.0, 0.0, 9.0), (17.0, 0.0, 9.0))},
        missile={"carried": 0}),
    ANVIL: Craft(
        "ANVIL", "Heavy gunship: four cannons and the thickest shields. Slow, clumsy and a huge target",
        ship={"min_speed": 60.0, "max_speed": 243.0, "yaw_rate": 0.75, "max_climb": 0.45,
              "max_shields": 200.0, "max_hull": 0.0, "radius": 28.0, "hit_radius": 42.0},
        laser={"damage": 10.0, "cooldown": 0.06, "heat_time": 2.5,
               "muzzles": ((-21.0, -1.0, 27.0), (21.0, -1.0, 27.0), (-28.0, -1.0, 22.0), (28.0, -1.0, 22.0))}),
    MAUL: Craft(
        "MAUL", "Torpedo bomber: always has 2 torpedoes, and 5 sink a carrier. Too slow to escape a dogfight",
        ship={"min_speed": 65.0, "max_speed": 255.0, "yaw_rate": 0.7, "max_climb": 0.45,
              "max_shields": 150.0, "max_hull": 0.0, "radius": 26.0, "hit_radius": 40.0},
        laser={"damage": 10.0, "cooldown": 0.16, "muzzles": ((-4.0, -1.0, 26.0), (4.0, -1.0, 26.0))},
        missile={"carried": 2, "damage": 250.0, "max_speed": 450.0, "turn_rate": 0.35,
                 "rails": ((-32.0, 3.0, 24.0), (32.0, 3.0, 24.0))},
        ordnance="TORPEDO", loaded=True),
}
PARTS = {"ship": ShipSpec, "laser": LaserSpec, "missile": MissileSpec}


@dataclass(frozen=True)
class Kit:
    """A craft's numbers in one match: the match's own, with its differences applied."""
    ship: ShipSpec
    laser: LaserSpec
    missile: MissileSpec
    ordnance: str = "MISSILES"
    loaded: bool = False


def known(craft) -> str:
    """This craft's id, or the Dart's if there's no such craft."""
    return craft if isinstance(craft, str) and craft in CRAFT else DART


def build_kits(tuning) -> dict[str, Kit]:
    kits = {}
    for cid, c in CRAFT.items():
        own = tuning.craft.get(cid, {})
        parts = {p: dataclasses.replace(getattr(tuning, p), **{**getattr(c, p), **own.get(p, {})}) for p in PARTS}
        kits[cid] = Kit(**parts, ordnance=c.ordnance, loaded=c.loaded)
    return kits
