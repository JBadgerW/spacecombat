"""The client's side of a LAN game.

The client keeps a *mirror* World that the normal renderer, HUD and sound code
draw from, but it never runs the real game rules: the host does.

  * Your own ship is predicted: every tick your input moves it immediately,
    and when a snapshot arrives the ship is reset to the host's version and
    the inputs the host hasn't processed yet are replayed on top. On a LAN
    the correction is tiny, so flying feels exactly like single player.
  * A gun you man is predicted the same way: it turns at once, on your screen.
  * Everything else is drawn INTERP_DELAY seconds in the past, blended
    between the two snapshots around that moment, so it moves smoothly even
    though snapshots arrive only 30 times a second.
  * Game events (shots, hits, kills...) are released at that same delayed
    moment so explosions line up with the ships you see.
  * Your own laser bolts appear the instant you fire (predicted locally).
"""
from __future__ import annotations

import dataclasses
import socket
import time
from collections import deque

import numpy as np

from ..input.controls import ControlState
from ..math3d import lerp_rotation
from ..match import DART, GUN
from ..sim import gunnery
from ..sim.events import Hit, LaserFired
from ..sim.terrain import Terrain
from ..sim.rules import MatchOver, MatchRules
from ..sim.tuning import Tuning
from ..sim.view import View
from ..sim.world import DT, World
from . import protocol as P

INTERP_DELAY = 0.1
HELLO_EVERY = 0.5
CONNECT_TIMEOUT = 6.0
LOST_TIMEOUT = 5.0
INPUT_REDUNDANCY = 4         # each input packet repeats this many recent inputs
SNAP_KEEP = 32
JOINING = ("connecting", "waiting", "choosing")


def parse_address(text: str, default_port: int = P.GAME_PORT) -> tuple[str, int]:
    text = text.strip()
    if ":" in text:
        host, port = text.rsplit(":", 1)
        return host.strip(), int(port)
    return text, default_port


class ClientSession:
    def __init__(self, address: tuple[str, int], name: str, aim_assist: str = "high",
                 team: int | None = None, station: str = DART, turret: int = 1):
        self.address = (socket.gethostbyname(address[0]), int(address[1]))
        self.name = name
        self.aim_assist = aim_assist
        self.team = team               # 1 red, 2 blue, 0 either, None = ask if it's a team game
        self.station, self.turret = station, turret      # what we'd like to man (see MatchSetup)
        self.station_seq = 0           # counts our CHANGE STATIONs in this match
        self.station_gun = 0
        self.teams: dict = {}          # while choosing: {"1": [humans, bots], "2": ...}
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("", 0))
        self.sock.setblocking(False)
        # connecting / waiting (for the host to start a match) / choosing (a team) /
        # connected / rejected / lost / closed
        self.status = "connecting"
        self.host = ""                 # while waiting: the host's name, and everyone who's there
        self.pilots: list[str] = []
        self.reason = ""
        self.started = time.monotonic()
        self.last_hello = 0.0
        self.last_heard = time.monotonic()
        self.token = 0
        self.world: World | None = None
        self.own_id = 0
        self.bot_ids: set[int] = set()
        self.input_seq = 0
        self.view = View()             # what we have on screen: the host picks our targets from it
        self.history: deque = deque(maxlen=240)          # (seq, ControlState)
        self.last_event = 0
        self.snaps: deque = deque(maxlen=SNAP_KEEP)       # (time, {id: state}, [missiles])
        self.latest: dict | None = None
        self.queued: list = []                            # (time, event) waiting for render time
        self.render_time = 0.0
        self.new_match = False                            # set when a match (re)starts
        self.messages: list[str] = []
        self.shots: list = []                             # our own, drawn ahead of the host
        self.fire_cooldown = 0.0
        self.cannon = 0

    # ---- networking -------------------------------------------------------
    def _send(self, kind: int, body: dict) -> None:
        try:
            self.sock.sendto(P.encode(kind, body), self.address)
        except OSError:
            pass

    def poll(self) -> None:
        now = time.monotonic()
        if self.status in JOINING:
            # While choosing we keep asking, so the line-ups on screen stay current;
            # while waiting, so that we're let in when a match starts.
            if self.status == "connecting" and now - self.started > CONNECT_TIMEOUT:
                self.status, self.reason = "lost", "NO ANSWER FROM HOST"
                return
            if now - self.last_hello > HELLO_EVERY:
                self.last_hello = now
                self._send(P.HELLO, {"name": self.name, "aim_assist": self.aim_assist,
                                     "team": self.team, "station": self.station, "turret": self.turret,
                                     "version": P.VERSION})
        while True:
            try:
                data, addr = self.sock.recvfrom(P.MAX_PACKET)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                break
            if addr != self.address:
                continue
            try:
                kind, body = P.decode(data)
            except P.ProtocolError as e:
                self.status, self.reason = "rejected", str(e).upper()
                continue
            self.last_heard = now
            try:
                if kind == P.WELCOME and self.status in JOINING:
                    self.token = int(body["token"])
                    self.last_event = int(body["evseq"])
                    self.station_seq = 0
                    self._load_match(body["info"])
                    self.status = "connected"
                elif kind == P.CHOOSE_TEAM and self.team is None and self.status != "connected":
                    self.teams = {t: [int(n) for n in body["teams"][t]] for t in ("1", "2")}
                    self.status = "choosing"
                elif kind == P.WAIT:
                    self.host = str(body["host"])
                    self.pilots = [str(n) for n in body["pilots"]]
                    self.status = "waiting"
                elif kind == P.REJECT:
                    self.status, self.reason = "rejected", str(body.get("reason", "REFUSED"))
                elif kind == P.BYE:
                    self.status, self.reason = "closed", str(body.get("reason", "HOST LEFT"))
                elif kind == P.SNAPSHOT and self.status == "connected":
                    self._snapshot(body)
            except (KeyError, TypeError, ValueError, IndexError) as e:
                self.messages.append(f"BAD PACKET: {e}")
        if self.status in ("connected", "choosing", "waiting") and now - self.last_heard > LOST_TIMEOUT:
            self.status, self.reason = "lost", "CONNECTION TO HOST LOST"

    def choose_team(self, team: int) -> None:
        """Answer the host's question (1 red, 2 blue, 0 either) and go on joining."""
        self.team = team
        self.status = "connecting"
        self.started = time.monotonic()
        self.last_hello = 0.0

    def change_station(self, gunner: bool, gun_id: int = 0, craft: str = DART) -> None:
        """Ask the host for a gun (0 = any), or a ship."""
        self.station, self.station_gun = GUN if gunner else craft, gun_id
        self.station_seq += 1
        self.turret = gunnery.turret_number(self.world, self.world.ships.get(gun_id)) or self.turret

    def close(self) -> None:
        if self.status == "connected" or self.status in JOINING:
            self._send(P.BYE, {})
        self.status = "closed"
        self.sock.close()

    # ---- match setup ------------------------------------------------------
    def _load_match(self, info: dict) -> None:
        tuning = Tuning.from_overrides(info["tuning"])
        self.world = World(seed=0, rules=MatchRules.from_dict(info["rules"]), tuning=tuning)
        self.world.terrain = Terrain.from_wire(info.get("terrain", []))
        self.bot_ids = set()
        self.own_id = 0
        self._apply_roster(info["roster"])
        self.snaps.clear()
        self.queued.clear()
        self.latest = None
        self.render_time = 0.0
        self.new_match = True

    def _apply_roster(self, roster: list) -> None:
        w = self.world
        present = set()
        for entry in roster:
            sid, name, team, color, token = entry[:5]
            kind = str(entry[5]) if len(entry) > 5 else "fighter"
            sid = int(sid)
            present.add(sid)
            if sid not in w.ships:
                w.add_ship(str(name), team=int(team), color=int(color), ship_id=sid, kind=kind)
            w.ships[sid].armed = int(token) == -1        # a bot (their hulls differ)
            if int(token) == self.token:
                self.own_id = sid
            if int(token) == -1:
                self.bot_ids.add(sid)
        for sid in [s for s in w.ships if s not in present]:
            w.remove_ship(sid)
        for team in (1, 2):                              # where each turret is, bow to stern
            for t, mount in zip(w.turrets_of(team), w.tuning.capital.turrets):
                t.mount = np.asarray(mount, float)

    @property
    def own(self):
        return self.world.ships.get(self.own_id) if self.world else None

    def _own_gun(self):
        """The gun we're in, if we are in one."""
        ship = self.own
        return self.world.ships.get(ship.post) if ship is not None and ship.gunner and ship.alive else None

    # ---- snapshots ----------------------------------------------------------
    def _snapshot(self, body: dict) -> None:
        # Events first: a new match or roster change must be known before ship data.
        for seq, t, wire in body.get("ev", []):
            seq = int(seq)
            if seq <= self.last_event:
                continue
            self.last_event = seq
            kind = wire[0]
            if kind == "S":
                self._load_match(wire[1])
            elif kind == "P":
                self._apply_roster(wire[1])
            else:
                self.queued.append((float(t), P.event_from_wire(wire)))
        t = float(body["time"])
        states = {}
        for w in body["ships"]:
            st = P.ship_from_wire(w)
            states[st["id"]] = st
        missiles = [P.missile_from_wire(m) for m in body["missiles"]]
        self.world.powerups = [P.powerup_from_wire(p) for p in body.get("pw", [])]
        if self.snaps and t <= self.snaps[-1][0]:
            return                                       # old or duplicate
        self.snaps.append((t, states, missiles))
        self.latest = states
        self._reconcile(states.get(self.own_id), int(body.get("ack", 0)))

    def _reconcile(self, st: dict | None, ack: int) -> None:
        """Reset our ship to the host's version, then replay unprocessed inputs."""
        ship = self.own
        if ship is None or st is None:
            return
        was_alive = ship.alive
        for k in P.SHIP_FIELDS:
            setattr(ship, k, st[k])
        self.world.fit(ship)
        if not st["alive"]:
            ship.pos, ship.R = st["pos"], st["R"]
            ship.snap()
            return
        before = ship.pos.copy()
        ship.pos, ship.R = st["pos"].copy(), st["R"].copy()
        ship.ang_vel, ship.sector = st["ang_vel"].copy(), st["sector"].copy()
        gun = self._own_gun()
        ship.carrier = gun.carrier if gun is not None else None
        for seq, ctl in self.history:
            if seq <= ack:
                continue
            if gun is not None:
                gunnery.turn(ship, gun, ctl, DT, self.world.tuning)
            elif not ship.gunner:
                ship.step(ctl, DT, self.world.arena)
                ship.update_heat(ctl.fire, self.world.kit(ship).laser, DT)
        if gun is not None:
            self._man_gun(ship, gun)
        jump = float(np.linalg.norm(self.world.arena.delta(before, ship.pos)))
        if not was_alive or jump > 150:
            ship.snap()                                  # respawned: no streak

    # ---- per tick (60 Hz) -----------------------------------------------------
    def tick(self, ctl: ControlState) -> None:
        if self.status != "connected" or self.world is None:
            return
        self.input_seq += 1
        self.history.append((self.input_seq, ctl))
        recent = list(self.history)[-INPUT_REDUNDANCY:]
        self._send(P.INPUT, {"in": [[s, P.controls_to_wire(c)] for s, c in recent],
                             "ackev": self.last_event, "view": self.view.to_wire(),
                             "st": [self.station_seq, self.station, self.station_gun, self.turret]})
        ship = self.own
        w = self.world
        gun = self._own_gun()
        if gun is not None:
            gun.prev_R = gun.R.copy()
            gunnery.turn(ship, gun, ctl, DT, w.tuning)
            self._predict_gun(ship, gun, ctl)
        elif ship is not None and ship.alive and not ship.gunner:
            ship.step(ctl, DT, w.arena)
            self._predict_fire(ship, ctl)
        w.lasers.step(DT, w.arena, [])                   # visual bolts only

    def _man_gun(self, ship, gun) -> None:
        """Keep our gun up to date: unlike the rest of the scene its condition is
        the host's latest. It's drawn where its carrier is, though, a little behind."""
        latest = (self.latest or {}).get(gun.id)
        if latest is not None:
            for k in P.SHIP_FIELDS:
                setattr(gun, k, latest[k])
        ship.pos = gun.pos.copy()
        ship.prev_pos = gun.pos.copy()

    def _predict_gun(self, ship, gun, ctl: ControlState) -> None:
        w = self.world
        s = gunnery.stats(w.tuning, gun)
        gun.fire_cooldown = max(0.0, gun.fire_cooldown - DT)
        if not ctl.fire or gun.fire_cooldown > 0:
            return
        pos = gunnery.muzzle(w, gun)
        vel = w._assisted_aim(ship, pos, s.bolt_speed, s.range) * s.bolt_speed
        w.lasers.add(pos, vel, ship.id, ship.team, gunnery.bolt_life(s), gun.id)
        self.shots.append(LaserFired(ship.id, pos, vel))
        gun.fire_cooldown = s.cooldown

    def _predict_fire(self, ship, ctl: ControlState) -> None:
        """Show our own bolts immediately (the host fires the real ones)."""
        w = self.world
        laser = w.kit(ship).laser
        self.fire_cooldown = max(0.0, self.fire_cooldown - DT)
        ship.update_heat(ctl.fire or self.fire_cooldown > 0, laser, DT)
        if not ctl.fire or self.fire_cooldown > 0 or ship.overheated:
            return
        muzzle = np.array(laser.muzzles[self.cannon % len(laser.muzzles)])
        self.cannon = (self.cannon + 1) % len(laser.muzzles)
        pos = w.arena.wrap(ship.pos + muzzle @ ship.R)
        speed = laser.speed + ship.speed
        vel = w._assisted_aim(ship, pos, speed) * speed
        w.lasers.add(pos, vel, ship.id, ship.team, laser.life)
        self.shots.append(LaserFired(ship.id, pos, vel))
        self.fire_cooldown = w.shot_cooldown(ship)

    # ---- per frame ---------------------------------------------------------------
    def update_render(self, dt: float) -> list:
        """Advance the delayed clock, pose everyone else, and release due events."""
        if self.world is None or not self.snaps:
            return []
        newest = self.snaps[-1][0]
        target = newest - INTERP_DELAY
        self.render_time += dt
        if any(isinstance(e, MatchOver) for _, e in self.queued) or self.world.over:
            # The host's clock has stopped for good, so there's no newer snapshot
            # to stay behind: run on to the very end. (Event times are rounded
            # to a millisecond, hence the margin.)
            self.render_time = min(max(self.render_time, target), newest + 0.001)
        elif abs(self.render_time - target) > 0.25:
            self.render_time = target
        else:
            self.render_time += (target - self.render_time) * 0.1
        self._pose_others(self.render_time)

        due, keep = [], []
        for t, e in self.queued:
            (due if t <= self.render_time else keep).append((t, e))
        self.queued = keep
        out, self.shots = self.shots, []                 # (so that we hear our own guns)
        w = self.world
        for t, e in due:
            if isinstance(e, LaserFired):
                if e.ship_id == self.own_id or e.vel is None:
                    continue                             # we drew our own already
                age = max(0.0, self.render_time - t)
                w.lasers.add(w.arena.wrap(e.pos + e.vel * age), e.vel, e.ship_id,
                             w.ships[e.ship_id].team if e.ship_id in w.ships else 0,
                             max(0.01, self._bolt_life(e.ship_id) - age))
            elif isinstance(e, MatchOver):
                w.over = e
            elif isinstance(e, Hit) and e.kind == "laser":
                self._remove_bolt_near(e.attacker_id, e.pos)
            out.append(e)
        return out

    def _bolt_life(self, shooter_id: int) -> float:
        w = self.world
        gun = w.ships.get(shooter_id)
        if gun is not None and gun.gunner:
            gun = w.ships.get(gun.post)
        if gun is None or not (gun.is_gun or gun.is_turret):
            return (w.kit(gun) if gun is not None else w.tuning).laser.life
        return gunnery.bolt_life(gunnery.stats(w.tuning, gun))

    def _remove_bolt_near(self, owner: int, pos) -> None:
        lz = self.world.lasers
        if len(lz) == 0:
            return
        d = np.linalg.norm(self.world.arena.delta(lz.pos, np.asarray(pos)), axis=1)
        d[lz.owner != owner] = np.inf
        k = int(np.argmin(d))
        if d[k] < 150:
            mask = np.ones(len(lz), dtype=bool)
            mask[k] = False
            lz._keep(mask)

    def _pose_others(self, t: float) -> None:
        snaps = self.snaps
        a = b = snaps[0]
        for s in snaps:
            if s[0] <= t:
                a = s
            else:
                b = s
                break
        else:
            b = a
        span = b[0] - a[0]
        alpha = 0.0 if span <= 1e-6 else min(1.0, max(0.0, (t - a[0]) / span))
        w = self.world
        arena = w.arena
        own_gun = self._own_gun()
        for sid, ship in w.ships.items():
            if sid == self.own_id:
                continue
            sa = a[1].get(sid)
            if sa is None:
                continue
            sb = b[1].get(sid, sa)
            if sa["alive"] and sb["alive"]:
                pos = arena.wrap(sa["pos"] + arena.delta(sa["pos"], sb["pos"]) * alpha)
                R = lerp_rotation(sa["R"], sb["R"], alpha)
            else:
                pos, R = sa["pos"], sa["R"]
            if ship is own_gun:                              # (we turn it ourselves)
                ship.pos = pos
                ship.prev_pos = pos.copy()
                self._man_gun(self.own, ship)
                continue
            ship.pos, ship.R = pos, R
            ship.snap()
            for k in P.SHIP_FIELDS:
                setattr(ship, k, sa[k])
            w.fit(ship)
            ship.sector = sa["sector"]
        # Missiles, matched by id across the two snapshots.
        mb = {m.id: m for m in b[2]}
        out = []
        for m in a[2]:
            n = mb.get(m.id)
            if n is not None:            # blend into a copy; stored snapshots stay untouched
                d = m.dir + (n.dir - m.dir) * alpha
                m = dataclasses.replace(m, pos=arena.wrap(m.pos + arena.delta(m.pos, n.pos) * alpha),
                                        dir=d / max(float(np.linalg.norm(d)), 1e-9))
            out.append(m)
        w.missiles = out
        # The match clock shown on the HUD follows the delayed view too.
        w.time = t
