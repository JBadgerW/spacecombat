"""Capital ships: each team's base in a Team Bases match.

A capital ship is a Ship with kind "capital": a carrier skimming the base's
surface. It cruises slowly straight ahead, has a big hull instead of shields
(no recharge), and three turrets on its back that shoot at enemy fighters. Its team's fighters
launch and respawn alongside it. Destroying the enemy's capital ship wins the
match.

Each turret is a Ship of its own (kind "turret"), so targeting, missiles, hits
and the network treat it like a ground gun. Damage to a turret never touches
the hull. A destroyed turret is rebuilt after `turret_rebuild` seconds.

The two carriers start side by side, half the arena apart, and head opposite
ways (north and south) at the same speed. So they never turn, and are never
closer than at the start. Each goes round the arena along its own lane, which
is kept clear of structures, ground guns and power-ups. In an arena with walls
each lane has a port at either end, just big enough for the carrier: it goes
out through one and comes in through the other. Anyone else can, too.

For hits, the long hull is a chain of spheres along its axis, so the same
swept sphere tests that work for fighters work here.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cache

import numpy as np

from .arena import Arena, Port
from .ship import ShipSpec


@dataclass(frozen=True)
class CapitalSpec:
    length: float = 520.0
    hull_radius: float = 50.0        # radius of each sphere in the hull chain
    hull: float = 1250.0             # hit points
    laser_armor: float = 0.25        # fraction of laser damage that gets through the hull
                                     # (3 a bolt); missiles do full damage (45)
    speed: float = 30.0              # always straight ahead (0 = landed)
    lane_half: float = 170.0         # half the width of the lane kept clear for it
    port_half: float = 75.0          # the ports in any walls: half the width, 15 to spare each side ...
    port_height: float = 140.0       # ... and the height from the ground (or roof) it's on, also 15 to spare
    turret_range: float = 1100.0
    turret_cooldown: float = 1.2     # seconds between shots, per turret
    turret_damage: float = 6.0
    turret_error: float = 0.05       # radians of aiming scatter
    turret_bolt_speed: float = 2200.0
    turret_hp: float = 264.0         # 22 laser hits (12 each), or six missiles (45 each)
    # Turret missiles: the same missile pilots carry, one in the air per target.
    turret_missiles: int = 4         # each turret's full load
    turret_reload: float = 60.0      # back to a full load this long after the first one is fired
    turret_missile_range: float = 1400.0
    turret_missile_min: float = 350.0    # too close: lasers only
    turret_lock_time: float = 2.0    # seconds it must track the same pilot before launching
    turret_missile_cooldown: float = 8.0
    turret_radius: float = 24.0      # what shots have to hit
    turret_rebuild: float = 240.0    # seconds after being destroyed
    # Turret centres, ship-local (x right, y up, z forward), along its back.
    # The turret's model stands 13 below its centre, on the hull.
    turrets: tuple = ((0.0, 41.0, 110.0), (0.0, 46.5, -10.0), (0.0, 51.0, -190.0))
    blue_hangs: bool = False         # under a roof: Blue's carrier cruises along it, upside down
    ram_damage: float = 200.0        # to a fighter that flies into the hull
    spawn_side: tuple = (220.0, 420.0)   # fighters launch this far off its beam ...
    spawn_height: tuple = (160.0, 300.0)  # ... this far from the ground (or roof) it's on

    def ship_spec(self) -> ShipSpec:
        return ShipSpec(min_speed=self.speed, max_speed=self.speed, pitch_rate=0.0, yaw_rate=0.0,
                        max_climb=0.0, radius=self.hull_radius, max_shields=self.hull,
                        shield_regen=0.0, regen_delay=1e9)

    def turret_ship_spec(self) -> ShipSpec:
        return ShipSpec(min_speed=0.0, max_speed=0.0, pitch_rate=0.0, yaw_rate=0.0, max_climb=0.0,
                        radius=self.turret_radius, max_shields=self.turret_hp,
                        shield_regen=0.0, regen_delay=1e9)

    def hull_offsets(self) -> np.ndarray:
        """Distances along the forward axis of the hull spheres' centres."""
        return _hull_offsets(self.length, self.hull_radius)


@cache
def _hull_offsets(length: float, radius: float) -> np.ndarray:
    half = length / 2 - radius * 0.8
    n = max(2, int(round(2 * half / (radius * 1.1))) + 1)
    out = np.linspace(-half, half, n)
    out.flags.writeable = False
    return out


def port(team: int, spec: CapitalSpec, arena: Arena, hangs: bool) -> Port:
    """The openings in an arena's walls for a team's carrier."""
    low, high = (arena.ceiling - spec.port_height, np.inf) if hangs else (-np.inf, spec.port_height)
    return Port(lane_x(team, arena), spec.port_half, low, high, team)


def lane_x(team: int, arena: Arena) -> float:
    return (0.25 if team == 1 else 0.75) * arena.size


def hull_centers(ship, spec: CapitalSpec, arena) -> np.ndarray:
    """World positions of the hull spheres."""
    return arena.wrap(ship.pos[None, :] + spec.hull_offsets()[:, None] * ship.forward[None, :])
