import numpy as np

from spacecombat.input.controls import ControlState
from spacecombat.match import MatchSetup, build_match
from spacecombat.net import protocol as P
from spacecombat.sim import events as ev
from spacecombat.sim.powerups import Powerup
from spacecombat.sim.rules import MatchRules
from spacecombat.sim.world import DT, World


def world_with(kind):
    w = World(seed=2, rules=MatchRules(score_limit=0, powerups=True))
    me = w.add_ship("ME")
    me.invulnerable = 0
    pu = Powerup(99, kind, w.arena.wrap(me.pos + me.forward * 60))
    w.powerups = [pu]
    return w, me


def fly(w, ticks, ctl=ControlState()):
    out = []
    for _ in range(ticks):
        out += w.step({s.id: ctl for s in w.ships.values()}, DT)
    return out


def test_shield_powerup_recharges():
    w, me = world_with("shield")
    me.shields = 10
    me.since_hit = 0
    taken = [e for e in fly(w, 30) if isinstance(e, ev.PowerupTaken)]
    assert taken and taken[0].kind == "shield" and taken[0].ship_id == me.id
    assert me.shields == me.spec.max_shields and not w.powerups


def count_shots(w, ship, ticks=60):
    return sum(isinstance(e, ev.LaserFired) and e.ship_id == ship.id
               for e in fly(w, ticks, ControlState(fire=True)))


def test_rapid_fire_then_full_rate_until_destroyed():
    w, me = world_with("rapid")
    w.powerups, pickup = [], w.powerups
    assert 4 <= count_shots(w, me) <= 5            # slow guns: half the full rate
    pickup[0].pos = w.arena.wrap(me.pos + me.forward * 60)
    w.powerups = pickup
    fly(w, 30)
    assert me.rapid > 9
    assert count_shots(w, me) >= 15
    fly(w, int(10 / DT))
    assert me.rapid == 0
    assert 7 <= count_shots(w, me) <= 9            # 1 / 0.12 s ~ 8 a second


def kill(w, ship):
    ship.invulnerable = 0
    w.damage(ship, 999, 0, ship.pos, "laser", [])


def test_destroyed_ship_drops_its_assets_even_with_powerups_off():
    w = World(seed=2, rules=MatchRules(score_limit=0))
    bot = w.add_ship("BOT", armed=True)
    me = w.add_ship("ME")
    bot.missiles = 2
    kill(w, bot)
    assert sorted((p.kind, p.amount) for p in w.powerups) == [("missiles", 2), ("rapid", 0)]
    me.missiles = 1
    me.pos = w.arena.wrap(bot.pos - me.forward * 20)
    taken = [e.kind for e in fly(w, 20) if isinstance(e, ev.PowerupTaken)]
    assert sorted(taken) == ["missiles", "rapid"]
    assert me.missiles == 3 and me.full_rate and me.rapid > 9
    assert not w.powerups and not w._powerup_due        # drops don't come back


def test_dropped_missiles_never_overfill_the_rack():
    w, me = world_with("missiles")
    w.powerups[0].amount = 3
    me.missiles = 2
    fly(w, 30)
    assert me.missiles == w.tuning.missile.carried


def test_unarmed_ships_guns_and_turrets_drop_nothing():
    w = World(seed=1, rules=MatchRules("team", score_limit=0, capitals=True))
    w.add_capital(1)
    w.setup_base()
    kill(w, w.add_ship("ME", team=2))
    kill(w, w.turrets_of(1)[0])
    kill(w, w.guns()[0])
    assert not w.powerups


def test_drops_vanish_after_a_while():
    w = World(seed=2, rules=MatchRules(score_limit=0))
    kill(w, w.add_ship("BOT", armed=True))
    w.ships.clear()
    life = w.tuning.powerup.drop_life
    fly(w, int((life - 1) / DT))
    assert len(w.powerups) == 2
    fly(w, int(2 / DT))
    assert not w.powerups


def test_drops_stay_above_ground_and_out_of_structures():
    w, me, bots = build_match(MatchSetup(bots=1), "ME", seed=4)
    bot = w.ships[bots[0].ship_id]
    for _ in range(200):
        bot.alive, bot.missiles, bot.full_rate = True, 4, True
        while True:                                  # skimming the ground, anywhere it can fly
            bot.pos = w.arena.random_point(w.rng)
            bot.pos[1] = w.tuning.terrain.clearance
            if w.terrain.clear(w.arena, bot.pos, bot.spec.radius * 0.8):
                break
        w.powerups = []
        kill(w, bot)
        assert len(w.powerups) == 2
        for p in w.powerups:
            assert p.pos[1] >= w.tuning.powerup.radius
            assert w.terrain.clear(w.arena, p.pos, 5)


def test_bots_start_armed_and_players_dont():
    for powerups in (False, True):
        w, me, bots = build_match(MatchSetup(bots=3, powerups=powerups), "ME", seed=4)
        assert me.missiles == 0 and not me.full_rate
        for b in bots:
            s = w.ships[b.ship_id]
            assert s.missiles == w.tuning.missile.carried and s.full_rate


def test_missile_powerup_refills_the_rack():
    w, me = world_with("missiles")
    me.missiles = 0
    fly(w, 30)
    assert me.missiles == w.tuning.missile.carried


def test_taken_powerups_reappear_elsewhere():
    w, me = world_with("shield")
    where = w.powerups[0].pos.copy()
    fly(w, 30)
    assert not w.powerups
    fly(w, int(w.tuning.powerup.respawn / DT) + 2)
    assert len(w.powerups) == 1
    assert w.arena.distance(w.powerups[0].pos, where) > 1


def test_capital_ships_cant_take_powerups():
    w = World(seed=1, rules=MatchRules("team", score_limit=0, capitals=True, powerups=True))
    red = w.add_capital(1)
    w.powerups = [Powerup(1, "shield", w.arena.wrap(red.pos + red.forward * 300))]
    fly(w, 120)
    assert len(w.powerups) == 1


def test_build_match_scatters_powerups_away_from_carriers():
    w, me, bots = build_match(MatchSetup(mode="team", bots=3, capitals=True, powerups=True), "ME", seed=4)
    assert len(w.powerups) == w.tuning.powerup.count
    caps = [s.pos for s in w.ships.values() if s.is_capital]
    for pu in w.powerups:
        assert w.arena.distance(pu.pos, np.array(caps)).min() > w.tuning.powerup.clearance
    w2, _, _ = build_match(MatchSetup(bots=3), "ME", seed=4)
    assert not w2.powerups


def test_bots_collect_powerups():
    w, me, bots = build_match(MatchSetup(bots=7, score_limit=0, powerups=True), None, seed=4)
    taken = 0
    for _ in range(int(120 / DT)):
        taken += sum(isinstance(e, ev.PowerupTaken)
                     for e in w.step({b.ship_id: b.think(w, DT) for b in bots}, DT))
    assert taken >= 5


def test_powerups_on_the_wire():
    ship = World(seed=1).add_ship("BOT", armed=True)
    st = P.ship_from_wire(P.decode(P.encode(P.SNAPSHOT, {"s": P.ship_to_wire(ship)}))[1]["s"])
    assert st["full_rate"] is True and st["missiles"] == 4
    pu = Powerup(7, "rapid", np.array([1.0, 2.0, 3.0]))
    back = P.powerup_from_wire(P.decode(P.encode(P.SNAPSHOT, {"p": P.powerup_to_wire(pu)}))[1]["p"])
    assert back.id == 7 and back.kind == "rapid" and np.allclose(back.pos, pu.pos)
    e = P.event_from_wire(P.event_to_wire(ev.PowerupTaken(3, "shield", np.zeros(3))))
    assert isinstance(e, ev.PowerupTaken) and e.ship_id == 3 and e.kind == "shield"
    assert MatchRules.from_dict(MatchRules(powerups=True).to_dict()).powerups


def test_lan_client_sees_powerups_and_pickups():
    import time

    from spacecombat.net.client import ClientSession
    from spacecombat.net.host import HostSession
    setup = MatchSetup(bots=0, score_limit=0, powerups=True)
    world, me, bots = build_match(setup, "HOSTY", seed=2)
    host = HostSession("HOSTY", port=0, discovery_port=0, bind="127.0.0.1")
    client = ClientSession(("127.0.0.1", host.port), "guest")
    try:
        host.attach(world, bots, setup, me.id)
        for _ in range(100):
            client.poll()
            host.poll()
            if client.status == "connected":
                break
            time.sleep(0.002)
        guest = world.ships[client.own_id]
        guest.invulnerable = 0
        world.powerups[0].pos = world.arena.wrap(guest.pos + guest.forward * 50)
        seen = []
        for _ in range(60):
            client.poll()
            host.poll()
            host.after_step(world.step(host.inputs(), DT))
            client.tick(ControlState())
            seen += client.update_render(DT)
            time.sleep(0.001)
        assert len(client.world.powerups) == len(world.powerups) == world.tuning.powerup.count - 1
        taken = [e for e in seen if isinstance(e, ev.PowerupTaken)]
        assert taken and taken[0].ship_id == guest.id
    finally:
        client.close()
        host.close()
