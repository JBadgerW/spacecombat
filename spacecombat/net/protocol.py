"""LAN wire format.

Every datagram is:  b"SC" + version byte + message-type byte + zlib(JSON body).

JSON keeps the protocol easy to read and debug; zlib keeps packets small
(a full 8-ship snapshot is well under 1 KB). Numbers are rounded before
encoding to save space.

Reliability: game events (shots, hits, kills, roster changes, match start/end)
go into the host's numbered event log. Every snapshot carries all events the
client hasn't acknowledged yet, and every client input packet carries the
number of the last event it received, so events arrive even if packets are
lost. Inputs are sent with the last few repeated for the same reason.
"""
from __future__ import annotations

import json
import zlib

import numpy as np

from ..input.controls import ControlState
from ..sim import events as ev
from ..sim.hangar import known
from ..sim.rules import MatchOver

MAGIC = b"SC"
VERSION = 14
GAME_PORT = 47800
DISCOVERY_PORT = 47801
MAX_PACKET = 65000

HELLO, WELCOME, REJECT, INPUT, SNAPSHOT, BYE, DISCOVER, DISCOVER_REPLY, CHOOSE_TEAM, WAIT = range(1, 11)


class ProtocolError(ValueError):
    pass


def encode(msg_type: int, body: dict) -> bytes:
    data = zlib.compress(json.dumps(body, separators=(",", ":")).encode(), 1)
    return MAGIC + bytes((VERSION, msg_type)) + data


def decode(packet: bytes) -> tuple[int, dict]:
    """Returns (type, body). Raises ProtocolError for anything malformed."""
    if len(packet) < 4 or packet[:2] != MAGIC:
        raise ProtocolError("not a Space Combat packet")
    if packet[2] != VERSION:
        raise ProtocolError(f"protocol version {packet[2]} (we speak {VERSION})")
    try:
        body = json.loads(zlib.decompress(packet[4:], bufsize=MAX_PACKET))
    except (zlib.error, ValueError, UnicodeDecodeError) as e:
        raise ProtocolError(f"bad body: {e}") from None
    if not isinstance(body, dict):
        raise ProtocolError("body is not an object")
    return packet[3], body


# ---- small helpers -------------------------------------------------------
def _v(a, nd: int = 2) -> list:
    return [round(float(x), nd) for x in a]


def _arr(x) -> np.ndarray:
    return np.array(x, dtype=float)


def rot_to_wire(R: np.ndarray) -> list:
    """Orientation as up + forward (the right axis is rebuilt)."""
    return _v(R[1], 5) + _v(R[2], 5)


def rot_from_wire(w) -> np.ndarray:
    from ..math3d import orthonormalize
    u, f = _arr(w[0:3]), _arr(w[3:6])
    return orthonormalize(np.array([np.cross(u, f), u, f]))


# ---- controls ------------------------------------------------------------
def controls_to_wire(c: ControlState) -> list:
    return [round(c.pitch, 3), round(c.yaw, 3), round(c.roll, 3), round(c.throttle, 3),
            round(c.throttle_set, 3), int(c.fire), int(c.missile), int(c.target_cycle)]


def controls_from_wire(w) -> ControlState:
    p, y, r, t, ts, fire, missile, cycle = w
    return ControlState(float(p), float(y), float(r), float(t), float(ts),
                        bool(fire), bool(missile), bool(cycle)).clamped()


# ---- ships ----------------------------------------------------------------
SHIP_FIELDS = ("alive", "throttle", "shields", "hull", "kills", "deaths", "missiles", "lock_progress",
               "incoming", "target_id", "invulnerable", "respawn_timer", "last_hit_time", "rapid",
               "full_rate", "heat", "overheated", "overheats", "hull_damage",
               "gunner", "post", "manned_by", "missile_cooldown", "reload_timer", "craft")


def ship_to_wire(s) -> list:
    return [s.id, _v(s.pos), rot_to_wire(s.R), _v(s.ang_vel, 4), s.sector.tolist(),
            int(s.alive), round(s.throttle, 4), round(s.shields, 2), round(s.hull, 2), s.kills, s.deaths, s.missiles,
            round(s.lock_progress, 3), s.incoming, s.target_id, round(s.invulnerable, 2),
            round(s.respawn_timer, 2), round(s.last_hit_time, 3), round(s.rapid, 2),
            int(s.full_rate), round(s.heat, 4), int(s.overheated), s.overheats,
            round(s.hull_damage), int(s.gunner), s.post, s.manned_by,
            round(max(0.0, s.missile_cooldown), 2), round(s.reload_timer, 1), s.craft]


def ship_from_wire(w) -> dict:
    (sid, pos, rot, ang, sector, alive, throttle, shields, hull, kills, deaths, missiles, lock, incoming,
     target, invuln, respawn, last_hit, rapid, full_rate,
     heat, overheated, overheats, hull_damage, gunner, post, manned_by, missile_cooldown, reload_timer, craft) = w
    return {"id": int(sid), "pos": _arr(pos), "R": rot_from_wire(rot), "ang_vel": _arr(ang),
            "sector": np.array(sector, dtype=int), "alive": bool(alive), "throttle": float(throttle),
            "shields": float(shields), "hull": float(hull), "kills": int(kills), "deaths": int(deaths),
            "missiles": int(missiles), "lock_progress": float(lock), "incoming": int(incoming),
            "target_id": int(target), "invulnerable": float(invuln), "respawn_timer": float(respawn),
            "last_hit_time": float(last_hit), "rapid": float(rapid),
            "full_rate": bool(full_rate), "heat": float(heat), "overheated": bool(overheated),
            "overheats": int(overheats), "hull_damage": float(hull_damage),
            "gunner": bool(gunner), "post": int(post), "manned_by": int(manned_by),
            "missile_cooldown": float(missile_cooldown), "reload_timer": float(reload_timer),
            "craft": known(craft)}


# ---- power-ups ------------------------------------------------------------
def powerup_to_wire(p) -> list:
    return [p.id, p.kind, _v(p.pos, 1)]


def powerup_from_wire(w):
    from ..sim.powerups import Powerup
    return Powerup(int(w[0]), str(w[1]), _arr(w[2]))


def roster_entry(s, is_bot: bool) -> list:
    return [s.id, s.name, s.team, s.color, int(is_bot)]


# ---- missiles -------------------------------------------------------------
def missile_to_wire(m) -> list:
    return [m.id, m.owner, m.team, m.target_id, _v(m.pos), _v(m.dir, 4), round(m.speed, 1),
            round(m.age, 2), m.craft]


def missile_from_wire(w):
    from ..sim.weapons import Missile
    mid, owner, team, target, pos, d, speed, age, craft = w
    return Missile(int(mid), int(owner), int(team), int(target), _arr(pos), _arr(d),
                   float(speed), float(age), craft=known(craft))


# ---- events ---------------------------------------------------------------
def event_to_wire(e) -> list | None:
    """Game event -> list (None for events that don't travel)."""
    if isinstance(e, ev.LaserFired):
        return ["L", e.ship_id, _v(e.pos), _v(e.vel if e.vel is not None else (0, 0, 0), 1)]
    if isinstance(e, ev.Hit):
        return ["H", e.target_id, e.attacker_id, round(e.damage, 2), _v(e.pos), e.kind]
    if isinstance(e, ev.Killed):
        return ["K", e.victim_id, e.killer_id, _v(e.pos), rot_to_wire(e.R), _v(e.vel), e.kind]
    if isinstance(e, ev.Respawned):
        return ["R", e.ship_id]
    if isinstance(e, ev.MissileFired):
        return ["M", e.ship_id, e.target_id, _v(e.pos)]
    if isinstance(e, ev.MissileGone):
        return ["G", _v(e.pos)]
    if isinstance(e, ev.Impact):
        return ["I", _v(e.pos, 1)]
    if isinstance(e, ev.PowerupTaken):
        return ["U", e.ship_id, e.kind, _v(e.pos, 1)]
    if isinstance(e, MatchOver):
        return ["O", e.winner, e.winner_ship, e.winner_team]
    return None


def event_from_wire(w):
    """List -> game event."""
    kind = w[0]
    if kind == "L":
        return ev.LaserFired(int(w[1]), _arr(w[2]), _arr(w[3]))
    if kind == "H":
        return ev.Hit(int(w[1]), int(w[2]), float(w[3]), _arr(w[4]), str(w[5]))
    if kind == "K":
        return ev.Killed(int(w[1]), int(w[2]), _arr(w[3]), rot_from_wire(w[4]), _arr(w[5]), str(w[6]))
    if kind == "R":
        return ev.Respawned(int(w[1]))
    if kind == "M":
        return ev.MissileFired(int(w[1]), int(w[2]), _arr(w[3]))
    if kind == "G":
        return ev.MissileGone(_arr(w[1]))
    if kind == "I":
        return ev.Impact(_arr(w[1]))
    if kind == "U":
        return ev.PowerupTaken(int(w[1]), str(w[2]), _arr(w[3]))
    if kind == "O":
        return MatchOver(str(w[1]), int(w[2]), int(w[3]))
    raise ProtocolError(f"unknown event {kind!r}")
