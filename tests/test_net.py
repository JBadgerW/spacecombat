import random
import time

import numpy as np
import pytest

from spacecombat.input.controls import ControlState
from spacecombat.match import MatchSetup, build_match
from spacecombat.net import protocol as P
from spacecombat.net.client import ClientSession, parse_address
from spacecombat.net.discovery import LanScanner
from spacecombat.net.host import HostSession
from spacecombat.sim import events as ev
from spacecombat.sim.rules import MatchOver
from spacecombat.sim.view import View
from spacecombat.sim.world import DT


# ---- protocol -------------------------------------------------------------
def test_events_round_trip():
    R = np.eye(3)
    samples = [ev.LaserFired(3, np.array([1.0, 2, 3]), np.array([10.0, 0, 0])),
               ev.Hit(2, 3, 12.0, np.array([5.0, 5, 5]), "missile"),
               ev.Killed(2, 3, np.array([1.0, 1, 1]), R, np.array([0.0, 0, 9]), "ram"),
               ev.Respawned(4), ev.MissileFired(1, 2, np.array([0.0, 0, 0])),
               ev.MissileGone(np.array([7.0, 8, 9])), MatchOver("RED TEAM", 0, 1)]
    for e in samples:
        kind, body = P.decode(P.encode(P.SNAPSHOT, {"w": P.event_to_wire(e)}))
        back = P.event_from_wire(body["w"])
        assert type(back) is type(e)
    k = P.event_from_wire(P.event_to_wire(samples[2]))
    assert np.allclose(k.R, R) and k.kind == "ram"


def test_ship_and_controls_round_trip():
    w, p, _ = build_match(MatchSetup(bots=0), "ME", seed=1)
    p.kills, p.lock_progress = 3, 0.5
    st = P.ship_from_wire(P.decode(P.encode(P.SNAPSHOT, {"s": P.ship_to_wire(p)}))[1]["s"])
    assert np.allclose(st["pos"], p.pos, atol=0.01) and np.allclose(st["R"], p.R, atol=1e-4)
    assert st["kills"] == 3 and st["lock_progress"] == 0.5
    c = ControlState(pitch=0.5, yaw=-1, fire=True, throttle_set=0.25)
    assert P.controls_from_wire(P.controls_to_wire(c)) == c


def test_garbage_is_rejected():
    for bad in (b"", b"XX\x01\x05abc", P.MAGIC + bytes((99, 5)) + b"zz", P.MAGIC + b"\x01\x05notzlib"):
        with pytest.raises(P.ProtocolError):
            P.decode(bad)


def test_parse_address():
    assert parse_address("192.168.1.5") == ("192.168.1.5", P.GAME_PORT)
    assert parse_address(" 10.0.0.2:5000 ") == ("10.0.0.2", 5000)


# ---- a real host and client on localhost ----------------------------------
class Rig:
    """Host + clients in one process, stepped by hand."""

    def __init__(self, setup=MatchSetup(bots=3, score_limit=0), drop=0.0):
        self.host = HostSession("HOSTY", port=0, discovery_port=0, bind="127.0.0.1")
        self.setup = setup
        self.world, self.me, self.bots = build_match(setup, "HOSTY", seed=5)
        self.host.attach(self.world, self.bots, setup, self.me.id)
        self.clients: list[ClientSession] = []
        self.client_inputs: dict = {}
        self.events = []
        self.drop = drop
        rnd = random.Random(1)
        if drop:                          # lose some host->client packets
            real = self.host._send
            self.host._send = lambda addr, k, b: (None if k == P.SNAPSHOT and rnd.random() < drop
                                                  else real(addr, k, b))

    def join(self, name, team=0):
        c = ClientSession(("127.0.0.1", self.host.port), name, team=team)
        self.clients.append(c)
        for _ in range(50):
            c.poll()
            self.host.poll()
            if c.status in ("connected", "choosing"):
                break
            time.sleep(0.002)
        return c

    def close(self):
        for c in self.clients:
            c.close()
        self.host.close()


def run(rig, ticks, host_ctl=None):
    rig.client_events = getattr(rig, "client_events", {})
    for _ in range(ticks):
        for c in rig.clients:
            c.poll()
        rig.host.poll()
        inputs = {b.ship_id: b.think(rig.world, DT) for b in rig.bots}
        inputs.update(rig.host.inputs())
        if host_ctl:
            inputs[rig.me.id] = host_ctl
        evs = rig.world.step(inputs, DT)
        rig.events += evs
        rig.host.after_step(evs)
        for c in rig.clients:
            if c.status == "connected":
                c.tick(rig.client_inputs.get(c.name, ControlState()))
                rig.client_events.setdefault(c.name, []).extend(c.update_render(DT))


@pytest.fixture
def rig():
    r = Rig()
    yield r
    r.close()


def test_join_and_mirror(rig):
    c = rig.join("guest")
    assert c.status == "connected"
    assert len(rig.world.fighters()) == 5 and c.own_id in rig.world.ships
    assert rig.world.ships[c.own_id].name == "GUEST"
    run(rig, 30)
    assert set(c.world.ships) == set(rig.world.ships)
    assert {s.name for s in c.world.ships.values()} == {s.name for s in rig.world.ships.values()}
    assert "GUEST JOINED" in rig.host.messages


def test_client_input_flies_the_host_ship_and_prediction_agrees(rig):
    c = rig.join("guest")
    rig.client_inputs["guest"] = ControlState(yaw=1.0, throttle=1.0)
    run(rig, 120)
    host_ship = rig.world.ships[c.own_id]
    assert host_ship.throttle == 1.0 and host_ship.ang_vel[1] > 1.0      # turning hard
    # The client's predicted ship is a little ahead of the host's (unprocessed inputs), never far.
    gap = np.linalg.norm(rig.world.arena.delta(host_ship.pos, c.own.pos))
    assert gap < host_ship.speed * DT * 8


def test_events_and_scores_reach_the_client_even_with_packet_loss():
    r = Rig(drop=0.3)
    try:
        c = r.join("guest")
        guest = r.world.ships[c.own_id]
        victims = [r.world.ships[b.ship_id] for b in r.bots]
        for v in victims[:2]:
            r.world.damage(v, 999, guest.id, v.pos, "laser", r.events)
            r.host.after_step([e for e in r.events if isinstance(e, ev.Killed)][-1:])
        run(r, 90)
        kills = [e for e in r.client_events["guest"] if isinstance(e, ev.Killed)]
        assert len(kills) == 2 and all(k.killer_id == guest.id for k in kills)
        assert c.own.kills == 2
        assert c.world.ships[guest.id].kills == 2
    finally:
        r.close()


def test_other_ships_lasers_show_up_on_the_client(rig):
    c = rig.join("guest")
    run(rig, 20, host_ctl=ControlState(fire=True))
    assert any(isinstance(e, ev.LaserFired) and e.ship_id == rig.me.id
               for e in rig.client_events["guest"])
    assert (c.world.lasers.owner == rig.me.id).any()


def test_full_game_bot_makes_room_and_returns_when_player_leaves():
    r = Rig(MatchSetup(bots=7, score_limit=0))
    try:
        assert len(r.world.fighters()) == 8
        c = r.join("guest")
        assert c.status == "connected" and len(r.world.fighters()) == 8 and len(r.bots) == 6
        c.close()
        r.clients.clear()
        for _ in range(20):
            r.host.poll()
            time.sleep(0.002)
        assert len(r.world.fighters()) == 8 and len(r.bots) == 7
        assert any("LEFT" in m for m in r.host.messages)
    finally:
        r.close()


def test_full_game_without_bots_rejects():
    r = Rig(MatchSetup(bots=0, score_limit=0))
    try:
        for i in range(7):
            assert r.join(f"p{i}").status == "connected"
        late = r.join("late")
        assert late.status == "rejected" and "FULL" in late.reason
    finally:
        r.close()


def test_team_join_balances_teams():
    r = Rig(MatchSetup(mode="team", bots=2, score_limit=0))
    try:
        c = r.join("guest")
        teams = [s.team for s in r.world.fighters()]
        assert teams.count(1) == 2 and teams.count(2) == 2
        assert r.world.ships[c.own_id].team == 1
    finally:
        r.close()


def sizes(world):
    teams = [s.team for s in world.fighters()]
    return teams.count(1), teams.count(2)


@pytest.mark.parametrize("bots", [2, 3, 7])
@pytest.mark.parametrize("team", [1, 2])
def test_joining_player_gets_the_team_they_choose(bots, team):
    r = Rig(MatchSetup(mode="team", bots=bots, score_limit=0))
    try:
        before = len(r.world.fighters())
        c = r.join("guest", team=None)
        assert c.status == "choosing" and len(r.world.fighters()) == before   # not seated yet
        assert c.teams["1"][0] == 1 and c.teams["1"][1] + c.teams["2"][1] == bots
        c.choose_team(team)
        for _ in range(50):
            c.poll()
            r.host.poll()
            if c.status == "connected":
                break
            time.sleep(0.002)
        assert c.status == "connected"
        assert r.world.ships[c.own_id].team == c.own.team == team
        red, blue = sizes(r.world)
        assert abs(red - blue) <= 1 and red + blue == min(before + 1, 8)
        assert r.me.id in r.world.ships and r.me.team == 1          # the host never moves
        # The choice holds for the host's next match.
        r.world, r.me, r.bots = build_match(r.setup, "HOSTY", seed=9)
        r.host.attach(r.world, r.bots, r.setup, r.me.id)
        run(r, 30)
        assert r.world.ships[c.own_id].team == c.own.team == team
    finally:
        r.close()


def test_everyone_may_choose_the_same_team():
    r = Rig(MatchSetup(mode="team", bots=2, score_limit=0))
    try:
        for i in range(4):
            assert r.join(f"p{i}", team=1).status == "connected"
        assert sizes(r.world) == (5, 2)                             # the bots all went to blue
    finally:
        r.close()


def test_free_for_all_does_not_ask_for_a_team(rig):
    assert rig.join("guest", team=None).status == "connected"


def test_new_match_reseats_the_client(rig):
    c = rig.join("guest")
    run(rig, 10)
    world2, me2, bots2 = build_match(rig.setup, "HOSTY", seed=9)
    rig.world, rig.me, rig.bots = world2, me2, bots2
    rig.host.attach(world2, bots2, rig.setup, me2.id)
    run(rig, 30)
    assert c.world.ships.keys() == world2.ships.keys()
    assert world2.ships[c.own_id].name == "GUEST"


def test_host_shutdown_tells_the_client(rig):
    c = rig.join("guest")
    rig.host.close()
    for _ in range(20):
        c.poll()
        time.sleep(0.002)
    assert c.status == "closed" and "HOST" in c.reason
    rig.host.close = lambda: None


def test_discovery_finds_the_host(rig):
    port = rig.host.discovery.sock.getsockname()[1]
    scan = LanScanner(port)
    try:
        for _ in range(50):
            scan.scan()
            rig.host.poll()
            time.sleep(0.005)
            scan.poll()
            if scan.found:
                break
        (addr, info), = scan.games()
        assert info["name"] == "HOSTY" and addr[1] == rig.host.port
    finally:
        scan.close()


def test_discovery_lists_a_host_once_even_if_it_answers_twice():
    """A host can hear both the broadcast and the 127.0.0.1 probe and reply to
    each; the list should show it once, at its network address."""
    class FakeSock:
        def __init__(self, packets):
            self.packets = list(packets)

        def recvfrom(self, _n):
            if not self.packets:
                raise BlockingIOError
            return self.packets.pop(0)

        def close(self):
            pass

    reply = {"name": "HOSTY", "port": 47800, "id": "abc123"}
    other = {"name": "OTHER", "port": 47800, "id": "def456"}
    scan = LanScanner(0)
    scan.sock.close()
    scan.sock = FakeSock([(P.encode(P.DISCOVER_REPLY, reply), ("127.0.0.1", 5000)),
                          (P.encode(P.DISCOVER_REPLY, reply), ("10.1.2.3", 5000)),
                          (P.encode(P.DISCOVER_REPLY, reply), ("127.0.0.1", 5000)),
                          (P.encode(P.DISCOVER_REPLY, other), ("10.1.2.9", 5000))])
    scan.poll()
    assert [(addr, info["name"]) for addr, info in scan.games()] == [
        (("10.1.2.3", 47800), "HOSTY"), (("10.1.2.9", 47800), "OTHER")]


def test_gun_heat_agrees_between_client_and_host():
    r = Rig(MatchSetup(bots=0, score_limit=0))
    try:
        c = r.join("guest")
        r.client_inputs["guest"] = ControlState(fire=True)
        ship = r.world.ships[c.own_id]
        ship.invulnerable = 99.0
        run(r, 90)
        assert 0.4 < ship.heat < 0.55 and abs(c.own.heat - ship.heat) < 0.05
        run(r, 110)
        assert ship.overheated and c.own.overheated and c.own.overheats == 1
        drawn = int((c.world.lasers.owner == c.own_id).sum())
        run(r, 60)
        assert drawn and not (c.world.lasers.owner == c.own_id).any()      # no phantom bolts while locked
    finally:
        r.close()


def test_host_knows_what_the_client_has_on_screen(rig):
    c = rig.join("guest")
    run(rig, 20)
    c.view = View(1.2, 0.5, 175.0, 30.0)
    run(rig, 10)
    assert rig.world.ships[c.own_id].view == c.view
