"""The host's side of a LAN game.

The host's World is the only real one. Each remote player sends its inputs;
the host applies one per tick to that player's ship, and sends every client
a snapshot 30 times a second (all ships and missiles, plus any events the
client hasn't acknowledged yet).

A session opens before there is a match (world is None) and lives on between
matches, while the host is choosing a scenario. Players who say HELLO then are
told to WAIT; they keep saying HELLO, and are let in once a match starts.

Players can join and leave at any time. A joining player takes a bot's place
when the match is full; a leaving player's place goes back to a bot. In a team
game a joining player is asked for a team first (CHOOSE_TEAM), and bots change
sides to keep the teams even. Each says which ship they want, or a gun, and
may ask to change during the match: the world settles who gets which gun. In co-op everyone who joins is on the host's
side, taking the place of a wingman if there is one.
"""
from __future__ import annotations

import os
import socket
import time
from collections import deque
from dataclasses import dataclass, field

from ..input.controls import ControlState
from .. import scenarios
from ..match import (DART, GUN, MAX_SHIPS, STATIONS, MatchSetup, add_bot, balance_bots, pilots_in, place_ship,
                     remove_bot, replaceable_bots, start_in_gun)
from ..sim.rules import TEAMS
from ..sim.tuning import AIM_ASSIST
from ..sim.view import View
from . import protocol as P
from .discovery import DiscoveryResponder

SNAPSHOT_EVERY = 2          # ticks (60 Hz sim -> 30 Hz snapshots)
TIMEOUT = 5.0               # seconds of silence before a player is dropped
LOBBY_TIMEOUT = 3.0         # ... or forgotten while waiting for a match
MAX_QUEUED_INPUTS = 6       # more than this and we skip ahead (keeps latency low)
MAX_EVENTS_PER_PACKET = 120
HOST_TOKEN, BOT_TOKEN = 0, -1


@dataclass
class RemotePlayer:
    addr: tuple
    token: int
    name: str
    ship_id: int
    aim_assist: float
    team: int = 0                                  # the team they asked for; 0 = either
    station: str = DART                            # what they man at the start of a match ...
    turret: int = 1                                # ... and which turret, as in MatchSetup
    station_seq: int = 0                           # the last CHANGE STATION we've heard from them
    inputs: deque = field(default_factory=deque)   # (seq, ControlState)
    newest_seq: int = 0
    applied_seq: int = 0
    last_ctl: ControlState = field(default_factory=ControlState)
    ack_events: int = 0
    last_heard: float = field(default_factory=time.monotonic)


class HostSession:
    def __init__(self, host_name: str, port: int = P.GAME_PORT,
                 discovery_port: int = P.DISCOVERY_PORT, bind: str = ""):
        self.host_name = host_name
        self.game_id = os.urandom(6).hex()        # tells discovery replies from one host apart
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((bind, port))               # raises OSError if the port is busy
        self.sock.setblocking(False)
        self.port = self.sock.getsockname()[1]
        self.discovery = DiscoveryResponder(self.describe, discovery_port)
        self.players: dict[tuple, RemotePlayer] = {}
        self.lobby: dict[tuple, tuple] = {}        # waiting for a match: addr -> (name, last heard)
        self.log: list[tuple[int, float, list]] = []   # (seq, game time, wire event)
        self.seq = 0
        self._next_token = 1
        self.world = None
        self.bots: list = []
        self.setup: MatchSetup | None = None
        self.host_ship_id = 0
        self.target_ships = 0
        self.messages: list[str] = []              # for the host's HUD
        self._ticks = 0
        if self.discovery.error:
            self.messages.append(self.discovery.error)

    # ---- match management -------------------------------------------------
    def attach(self, world, bots: list, setup: MatchSetup, host_ship_id: int) -> None:
        """Start this match for everyone connected."""
        self.world, self.bots, self.setup = world, bots, setup
        self.host_ship_id = host_ship_id
        self.target_ships = pilots_in(world, setup)
        for p in self.players.values():           # bring everyone into the new match
            ship = self._seat(p.name, p.aim_assist, p.team, p.station, p.turret)
            p.ship_id = ship.id if ship else 0
            p.inputs.clear()
        self._log(["S", self.match_info()])

    def open_lobby(self) -> None:
        """No match for now (the host is choosing a scenario): everyone waits."""
        now = time.monotonic()
        for addr, p in self.players.items():
            self.lobby[addr] = (p.name, now)
            self._wait(addr)                       # (also the answer to their next INPUT)
        self.players.clear()
        self.world, self.setup, self.bots = None, None, []
        self.log.clear()

    def waiting(self) -> list[str]:
        return [name for name, _ in self.lobby.values()]

    def match_info(self) -> dict:
        w = self.world
        return {"rules": w.rules.to_dict(),
                "terrain": w.terrain.to_wire(),
                "tuning": w.tuning.to_dict(), "roster": self.roster(), "host": self.host_name}

    def roster(self) -> list:
        tokens = {p.ship_id: p.token for p in self.players.values()}
        bot_ids = {b.ship_id for b in self.bots}
        out = []
        for s in self.world.ships.values():
            token = (HOST_TOKEN if s.id == self.host_ship_id else
                     BOT_TOKEN if s.id in bot_ids else tokens.get(s.id, BOT_TOKEN))
            out.append([s.id, s.name, s.team, s.color, token, s.kind])
        return out

    def describe(self) -> dict:
        humans = 1 + len(self.players) + len(self.lobby)
        if self.setup is None:
            what = "CHOOSING..."
        elif self.setup.scenario:
            what = scenarios.get(self.setup.scenario).name
        else:
            what = "TEAMS" if self.setup.mode == TEAMS else "FREE-FOR-ALL"
        return {"name": self.host_name, "port": self.port, "scenario": what, "humans": humans,
                "ships": pilots_in(self.world, self.setup) if self.world else humans, "max": MAX_SHIPS,
                "version": P.VERSION, "id": self.game_id}

    def _unique_name(self, name: str) -> str:
        name = (name or "PILOT").upper()[:12]
        taken = {s.name.upper() for s in self.world.ships.values()}
        if name not in taken:
            return name
        for i in range(2, 100):
            cand = f"{name[:10]}{i}"
            if cand not in taken:
                return cand
        return name

    def team_lineup(self) -> dict:
        """{team: [humans, bots]}, shown to a player choosing a team."""
        bot_ids = {b.ship_id for b in self.bots}
        out = {"1": [0, 0], "2": [0, 0]}
        for s in self.world.fighters():
            out[str(s.team)][s.id in bot_ids] += 1
        return out

    def _seat(self, name: str, aim_assist: float, team: int = 0, station: str = DART, turret: int = 1):
        """Put a human in the match (on `team`, if they chose one), making room
        by removing a bot if needed. In co-op they always join the host's side,
        in a wingman's place if there is one."""
        w, coop = self.world, self.setup.is_coop
        full = pilots_in(w, self.setup) >= MAX_SHIPS
        if coop:
            team = 1
        if (full or coop) and not remove_bot(w, self.bots, self.setup, team) and full:
            return None
        ship = place_ship(w, self.setup, self._unique_name(name), team=team, craft=station)
        balance_bots(w, self.bots, self.setup)
        ship.aim_assist = aim_assist
        if station == GUN:
            start_in_gun(w, ship, turret)
        return ship

    def _log(self, wire: list) -> None:
        self.seq += 1
        self.log.append((self.seq, self.world.time if self.world else 0.0, wire))

    def _log_roster(self) -> None:
        self._log(["P", self.roster()])

    # ---- network ----------------------------------------------------------
    def _send(self, addr, kind: int, body: dict) -> None:
        try:
            self.sock.sendto(P.encode(kind, body), addr)
        except OSError:
            pass

    def poll(self) -> None:
        """Handle every waiting packet (call once per frame)."""
        self.discovery.poll()
        while True:
            try:
                data, addr = self.sock.recvfrom(P.MAX_PACKET)
            except (BlockingIOError, InterruptedError):
                break
            except OSError:
                break
            try:
                kind, body = P.decode(data)
            except P.ProtocolError as e:
                if data[:2] == P.MAGIC:
                    self._send(addr, P.REJECT, {"reason": str(e).upper()})
                continue
            try:
                if kind == P.HELLO:
                    self._hello(addr, body)
                elif kind == P.INPUT:
                    self._input(addr, body)
                elif kind == P.BYE:
                    self.lobby.pop(addr, None)
                    self._drop(addr, "LEFT")
                elif kind == P.DISCOVER:
                    self._send(addr, P.DISCOVER_REPLY, self.describe())
            except (KeyError, TypeError, ValueError, IndexError):
                continue                           # malformed: ignore
        now = time.monotonic()
        for addr in [a for a, p in self.players.items() if now - p.last_heard > TIMEOUT]:
            self._drop(addr, "TIMED OUT")
        self.lobby = {a: v for a, v in self.lobby.items() if now - v[1] <= LOBBY_TIMEOUT}

    def _wait(self, addr) -> None:
        self._send(addr, P.WAIT, {"host": self.host_name, "pilots": [self.host_name, *self.waiting()]})

    def _hello(self, addr, body: dict) -> None:
        if addr in self.players:                   # our welcome was lost: resend
            self._welcome(self.players[addr])
            return
        if self.world is None or self.world.over:
            name = str(body.get("name", "PILOT")).upper()[:12]
            self.lobby[addr] = (name, time.monotonic())
            self._wait(addr)
            return
        if (pilots_in(self.world, self.setup) >= MAX_SHIPS
                and not replaceable_bots(self.world, self.bots, self.setup)):
            self._send(addr, P.REJECT, {"reason": "GAME FULL"})
            return
        team = body.get("team")
        if team is None and self.setup.mode == TEAMS and not self.setup.is_coop:
            if addr in self.lobby:
                self.lobby[addr] = (self.lobby[addr][0], time.monotonic())
            self._send(addr, P.CHOOSE_TEAM, {"teams": self.team_lineup()})
            return
        team = team if team in (1, 2) else 0
        assist = AIM_ASSIST.get(str(body.get("aim_assist", "off")), 0.0)
        station = body.get("station") if body.get("station") in STATIONS else DART
        turret = int(body.get("turret", 1))
        ship = self._seat(str(body.get("name", "PILOT")), assist, team, station, turret)
        p = RemotePlayer(addr, self._next_token, ship.name, ship.id, assist, team, station, turret)
        self._next_token += 1
        self.players[addr] = p
        self.lobby.pop(addr, None)
        self._log_roster()
        self.messages.append(f"{ship.name} JOINED")
        self._welcome(p)

    def _welcome(self, p: RemotePlayer) -> None:
        p.ack_events = self.seq
        self._send(p.addr, P.WELCOME, {"token": p.token, "ship": p.ship_id,
                                       "info": self.match_info(), "evseq": self.seq})

    def _input(self, addr, body: dict) -> None:
        p = self.players.get(addr)
        if p is None:                              # they missed that their match is over
            self._wait(addr)
            return
        p.last_heard = time.monotonic()
        p.ack_events = max(p.ack_events, int(body.get("ackev", 0)))
        for seq, wire in body.get("in", []):
            seq = int(seq)
            if seq > p.newest_seq:
                p.inputs.append((seq, P.controls_from_wire(wire)))
                p.newest_seq = seq
        ship = self.world.ships.get(p.ship_id) if self.world is not None else None
        if ship is not None and "view" in body:
            ship.view = View.from_wire(body["view"])
        if ship is not None and "st" in body:
            seq, station, gun_id, turret = body["st"]
            seq, gun_id, p.turret = int(seq), int(gun_id), int(turret)
            if seq > p.station_seq:                # (sent with every input, in case one is lost)
                p.station_seq = seq
                p.station = station if station in STATIONS else DART     # (for the next match too)
                self.world.request_station(ship.id, p.station == GUN, gun_id, p.station)

    def _drop(self, addr, why: str) -> None:
        p = self.players.pop(addr, None)
        if p is None:
            return
        self.messages.append(f"{p.name} {why}")
        if self.world is not None and p.ship_id in self.world.ships:
            self.world.remove_ship(p.ship_id)
            if pilots_in(self.world, self.setup) < self.target_ships:
                add_bot(self.world, self.bots, self.setup, team=1 if self.setup.is_coop else 0)
            balance_bots(self.world, self.bots, self.setup)
            self._log_roster()

    # ---- per tick -----------------------------------------------------------
    def inputs(self) -> dict[int, ControlState]:
        """One input per remote player for this tick."""
        out = {}
        for p in self.players.values():
            while len(p.inputs) > MAX_QUEUED_INPUTS:
                p.inputs.popleft()
            if p.inputs:
                p.applied_seq, p.last_ctl = p.inputs.popleft()
            out[p.ship_id] = p.last_ctl
        return out

    def after_step(self, events: list) -> None:
        for e in events:
            wire = P.event_to_wire(e)
            if wire is not None:
                self._log(wire)
        self._ticks += 1
        if self._ticks % SNAPSHOT_EVERY == 0:          # (world.tick stops when a match ends)
            self.send_snapshots()

    def send_snapshots(self) -> None:
        w = self.world
        if not self.players:
            self.log.clear()
            return
        ships = [P.ship_to_wire(s) for s in w.ships.values()]
        missiles = [P.missile_to_wire(m) for m in w.missiles]
        powerups = [P.powerup_to_wire(p) for p in w.powerups]
        oldest_needed = min(p.ack_events for p in self.players.values())
        self.log = [e for e in self.log if e[0] > oldest_needed]
        for p in self.players.values():
            evs = [[seq, round(t, 3), wire] for seq, t, wire in self.log if seq > p.ack_events]
            body = {"tick": w.tick, "time": round(w.time, 4), "ack": p.applied_seq,
                    "ships": ships, "missiles": missiles, "pw": powerups,
                    "ev": evs[:MAX_EVENTS_PER_PACKET]}
            self._send(p.addr, P.SNAPSHOT, body)

    def close(self) -> None:
        for addr in {*self.players, *self.lobby}:
            self._send(addr, P.BYE, {"reason": "HOST ENDED THE GAME"})
        self.players.clear()
        self.lobby.clear()
        self.discovery.close()
        self.sock.close()
