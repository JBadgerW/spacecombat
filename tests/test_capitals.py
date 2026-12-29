import dataclasses

import numpy as np
import pytest

from spacecombat.input.controls import ControlState
from spacecombat.match import MatchSetup, build_match
from spacecombat.sim import events as ev
from spacecombat.sim.rules import MatchRules, standings, team_scores
from spacecombat.sim.tuning import Tuning
from spacecombat.sim.world import DT, World


def capital_world(**rules):
    w = World(seed=1, rules=MatchRules("team", score_limit=0, capitals=True, **rules))
    red, blue = w.add_capital(1), w.add_capital(2)
    return w, red, blue


def test_capitals_sit_half_an_arena_apart_and_cruise():
    w, red, blue = capital_world()
    assert red.is_capital and red.spec.max_shields == w.tuning.capital.hull
    assert abs(w.arena.distance(red.pos, blue.pos) - w.arena.size / 2) < 1
    start = red.pos.copy()
    for _ in range(60):
        w.step({}, DT)
    moved = np.linalg.norm(w.arena.delta(start, red.pos))
    assert abs(moved - w.tuning.capital.speed) < 1
    # Opposite courses: they drift apart along z but stay half an arena apart in x.
    assert abs(abs(w.arena.delta(red.pos, blue.pos)[0]) - w.arena.size / 2) < 1


def test_fighters_spawn_beside_their_carrier():
    w, red, blue = capital_world()
    for team, cap in ((1, red), (2, blue)):
        s = w.add_ship("P", team=team)
        d = w.arena.distance(s.pos, cap.pos)
        assert 200 < d < 650
        assert np.allclose(s.R, cap.R)


def test_laser_hits_anywhere_along_the_hull_and_is_armoured():
    w, red, blue = capital_world()
    attacker = w.add_ship("A", team=2)
    # A bolt fired across the hull near the stern, 220 units from the centre.
    stern = w.arena.wrap(red.pos - red.forward * 220)
    start = w.arena.wrap(stern - red.R[0] * 100)
    w.lasers.add(start, red.R[0] * 2600, attacker.id, attacker.team, 0.5)
    hits = []
    for _ in range(3):
        hits += [e for e in w.step({}, DT) if isinstance(e, ev.Hit)]
    assert hits and hits[0].target_id == red.id
    assert hits[0].damage == w.tuning.laser.damage * w.tuning.capital.laser_armor


def test_turrets_shoot_enemy_fighters_but_not_friends():
    w, red, blue = capital_world()
    friend = w.add_ship("F", team=1, pos=w.arena.wrap(red.pos + red.R[1] * 500), R=red.R)
    enemy = w.add_ship("E", team=2, pos=w.arena.wrap(red.pos + red.R[1] * 600), R=red.R)
    enemy.invulnerable = 0
    shots, hits = 0, []
    turrets = {t.id for t in w.turrets_of(1)}
    for _ in range(240):
        evs = w.step({}, DT)
        shots += sum(1 for e in evs if isinstance(e, ev.LaserFired) and e.ship_id in turrets)
        hits += [e for e in evs if isinstance(e, ev.Hit) and e.attacker_id in turrets]
    assert shots > 4
    assert hits and all(h.target_id == enemy.id for h in hits)
    assert hits[0].damage == w.tuning.capital.turret_damage


def test_ramming_a_carrier_destroys_the_fighter():
    w, red, blue = capital_world()
    me = w.add_ship("ME", team=2, pos=w.arena.wrap(red.pos + red.R[0] * 120), R=red.R)
    me.invulnerable = 0
    me.R = np.array([red.R[2], red.R[1], -red.R[0]])     # nose pointing at the hull
    killed = []
    for _ in range(60):
        killed += [e for e in w.step({}, DT) if isinstance(e, ev.Killed)]
    assert killed and killed[0].victim_id == me.id and killed[0].kind == "ram"
    assert red.shields < red.spec.max_shields


def test_destroying_the_enemy_carrier_wins_and_kills_dont_count_turrets():
    w, red, blue = capital_world()
    me = w.add_ship("ME", team=1)
    events = []
    w.damage(blue, 1e6, me.id, blue.pos, "missile", events)
    assert not blue.alive and me.kills == 0
    out = w.step({}, DT)
    over = [e for e in out if type(e).__name__ == "MatchOver"]
    assert over and over[0].winner_team == 1
    assert red not in standings(w) and team_scores(w) == {1: 0, 2: 0}


def test_build_match_with_capitals_and_bots_attack_them():
    setup = MatchSetup(mode="team", bots=5, score_limit=0, capitals=True)
    w, player, bots = build_match(setup, "ME", seed=3)
    caps = [s for s in w.ships.values() if s.is_capital]
    assert len(caps) == 2 and len(w.fighters()) == 6
    assert any(b.raider for b in bots)
    hurt = False
    for _ in range(int(60 / DT)):
        w.step({b.ship_id: b.think(w, DT) for b in bots} | {player.id: ControlState()}, DT)
        hurt = hurt or any(c.shields < c.spec.max_shields for c in caps)
    assert hurt


def test_ffa_ignores_the_capital_option():
    w, _, _ = build_match(MatchSetup(mode="ffa", bots=3, capitals=True), "ME", seed=1)
    assert not any(s.is_capital for s in w.ships.values())


def test_capital_tuning_overrides():
    t = Tuning.from_overrides({"capital": {"hull": 900, "spawn_side": [100, 200]}})
    assert t.capital.hull == 900 and t.capital.spawn_side == (100, 200)


def test_lan_client_sees_capital_ships():
    import time

    from spacecombat.net.client import ClientSession
    from spacecombat.net.host import HostSession
    setup = MatchSetup(mode="team", bots=7, score_limit=0, capitals=True)
    world, me, bots = build_match(setup, "HOSTY", seed=2)
    host = HostSession("HOSTY", port=0, discovery_port=0, bind="127.0.0.1")
    client = ClientSession(("127.0.0.1", host.port), "guest", team=0)
    try:
        host.attach(world, bots, setup, me.id)
        for _ in range(100):
            client.poll()
            host.poll()
            if client.status == "connected":
                break
            time.sleep(0.002)
        assert client.status == "connected"
        # Full game (8 fighters): the guest took a bot's seat; carriers don't count.
        assert len(world.fighters()) == 8 and len(world.ships) == 16 + len(world.guns())
        cw = client.world
        launched = {t: world.capital_of(t).pos.copy() for t in (1, 2)}
        assert cw.rules.capitals
        caps = [s for s in cw.ships.values() if s.is_capital]
        assert len(caps) == 2 and caps[0].spec.max_shields == world.tuning.capital.hull
        theirs = cw.turrets_of(2)
        assert len(theirs) == 3 and theirs[0].spec.max_shields == world.tuning.capital.turret_hp
        # A turret destroyed on the host is gone on the client too.
        gone = world.turrets_of(2)[1]
        host.after_step(world.step({}, DT))
        events = []
        world.damage(gone, 1e6, me.id, gone.pos, "laser", events)
        for i in range(60):
            host.after_step(events + world.step({}, DT))
            events = []
            client.poll()
            host.poll()
            client.update_render(DT)
            time.sleep(0.001)
        assert not cw.ships[gone.id].alive and cw.capital_of(2).alive
        # The guest sees the carriers cruise (a moment behind), turrets and all.
        for team in (1, 2):
            real, seen = world.capital_of(team), cw.capital_of(team)
            lag = world.arena.delta(seen.pos, real.pos) @ real.forward
            assert 0 <= lag < real.speed * 0.5
            assert world.arena.delta(launched[team], seen.pos) @ real.forward > 5
            assert np.allclose(seen.velocity, real.velocity)
            for a, b in zip(world.turrets_of(team), cw.turrets_of(team)):
                # (A destroyed turret isn't drawn, so its position isn't smoothed.)
                assert np.allclose(world.arena.delta(seen.pos, b.pos), a.mount @ real.R,
                                   atol=0.05 if b.alive else 1.0)
                assert np.allclose(b.velocity, real.velocity)
    finally:
        client.close()
        host.close()


def shoot(w, attacker, start, at, n=1):
    """Fire n bolts from start straight at a point on Blue's carrier, both keeping
    pace with it; return the Hit events."""
    d = w.arena.delta(start, at)
    d = d / np.linalg.norm(d)
    cap = w.capital_of(2)
    off = w.arena.delta(cap.pos, start)
    hits = []
    for _ in range(n):
        w.lasers.add(w.arena.wrap(cap.pos + off), d * 2600, attacker.id, attacker.team, 0.6)
        for _ in range(20):
            hits += [e for e in w.step({}, DT) if isinstance(e, ev.Hit) and e.attacker_id == attacker.id]
    return hits


def test_carrier_hull_and_turrets():
    w, red, blue = capital_world()
    assert red.spec.max_shields == 1250
    for team in (1, 2):
        assert len(w.turrets_of(team)) == 3
    assert w.tuning.capital.turret_rebuild == 240


@pytest.mark.parametrize("side,up,fwd", [(400, 120, 0), (0, 150, 600), (0, 250, -500), (300, 200, 300)])
@pytest.mark.parametrize("k", [0, 1, 2])
def test_shots_aimed_at_a_turret_destroy_it_and_spare_the_hull(k, side, up, fwd):
    w, red, blue = capital_world()
    me = w.add_ship("ME", team=1)
    tur = w.turrets_of(2)[k]
    start = w.arena.wrap(tur.pos + np.array([side, up, fwd]) @ blue.R)
    hits = shoot(w, me, start, tur.pos, 21)
    assert tur.alive
    hits += shoot(w, me, start, tur.pos)
    assert [h.target_id for h in hits] == [tur.id] * 22
    assert not tur.alive and blue.shields == blue.spec.max_shields
    assert me.kills == 1 and w.over is None
    assert sum(t.alive for t in w.turrets_of(2)) == 2
    # With it gone, a shot down through where it stood reaches the hull.
    hits = shoot(w, me, w.arena.wrap(tur.pos + np.array([0.0, 300.0, 0.0])), tur.pos)
    assert [h.target_id for h in hits] == [blue.id]


def test_shots_at_the_flank_still_hit_the_hull():
    w, red, blue = capital_world()
    me = w.add_ship("ME", team=1)
    for z in (110, -10, -190):
        at = w.arena.wrap(blue.pos + blue.R[2] * z)
        hits = shoot(w, me, w.arena.wrap(at + blue.R[0] * 400), at)
        assert [h.target_id for h in hits] == [blue.id]


def test_missiles_hit_the_part_they_are_locked_on():
    from spacecombat.sim.weapons import Missile
    w, red, blue = capital_world()
    me = w.add_ship("ME", team=1)
    tur = w.turrets_of(2)[0]
    for target in (tur, blue):
        for off in ((0, 130, 550), (500, 100, 0)):
            tur.alive, tur.shields = True, tur.spec.max_shields
            start = w.arena.wrap(target.pos + np.array(off, float) @ blue.R)
            d = w.arena.delta(start, target.pos)
            w.missiles.append(Missile(99, me.id, me.team, target.id, start, d / np.linalg.norm(d), 500.0))
            hits = []
            for _ in range(120):
                hits += [e for e in w.step({}, DT) if isinstance(e, ev.Hit) and e.kind == "missile"]
            assert [h.target_id for h in hits] == [target.id]


def test_six_missiles_destroy_a_turret():
    w, red, blue = capital_world()
    tur = w.turrets_of(2)[0]
    for _ in range(5):
        w.damage(tur, w.tuning.missile.damage, 0, tur.pos, "missile", [])
    assert tur.alive
    w.damage(tur, w.tuning.missile.damage, 0, tur.pos, "missile", [])
    assert not tur.alive


def test_a_dead_turret_stays_silent_for_four_minutes_then_returns():
    w, red, blue = capital_world()
    enemy = w.add_ship("E", team=2, pos=w.arena.wrap(red.pos + red.R[1] * 500), R=red.R)
    dead = w.turrets_of(1)[0]
    w.damage(dead, 1e6, enemy.id, dead.pos, "missile", [])
    start = red.pos.copy()
    fired = set()
    for _ in range(120):
        fired |= {e.ship_id for e in w.step({}, DT) if isinstance(e, ev.LaserFired)}
    assert dead.id not in fired and fired
    w.remove_ship(enemy.id)
    waited = 2.0
    while not dead.alive and waited < 300:
        w.step({}, 0.5)
        waited += 0.5
    assert abs(waited - 240) < 2
    assert dead.shields == dead.spec.max_shields
    # Back where it was on the carrier, which has moved on.
    assert np.allclose(w.arena.delta(red.pos, dead.pos), dead.mount @ red.R)
    assert w.arena.distance(start, red.pos) > 500


def hover(w, red, dist=700):
    """A sturdy enemy keeping pace in plain view of Red's turrets; returns (ship, step)."""
    foe = w.add_ship("E", team=2)
    foe.spec = dataclasses.replace(foe.spec, min_speed=0.0, max_speed=0.0)
    off = red.R[0] * dist + np.array([0.0, 250.0, 0.0])

    def step(dt=DT):
        foe.pos, foe.shields, foe.invulnerable, foe.alive = w.arena.wrap(red.pos + off), 1e9, 0.0, True
        return w.step({}, dt)
    return foe, step


def test_turrets_lock_then_fire_one_missile_at_a_time():
    w, red, blue = capital_world()
    foe, step = hover(w, red)
    ids = {t.id for t in w.turrets_of(1)}
    first, hits = None, []
    for i in range(int(8 / DT)):
        for e in step():
            if isinstance(e, ev.MissileFired):
                assert e.ship_id in ids and e.target_id == foe.id
                first = first or i * DT
            if isinstance(e, ev.Hit) and e.kind == "missile":
                hits.append(e)
        assert len(w.missiles) <= 1
    assert 1.5 < first < 2.5
    assert hits and hits[0].target_id == foe.id and hits[0].damage == w.tuning.missile.damage


def test_turret_missiles_need_a_pilot_in_range():
    for dist in (100, 1700):
        w, red, blue = capital_world()
        foe, step = hover(w, red, dist)
        assert not any(isinstance(e, ev.MissileFired) for _ in range(300) for e in step())


def test_turrets_carry_four_missiles_and_reload_after_five_minutes():
    w, red, blue = capital_world()
    tur, *others = w.turrets_of(1)
    for t in others:
        w.damage(t, 1e6, 0, t.pos, "laser", [])
    foe, step = hover(w, red)
    fired = []
    while w.time < 312:
        n = tur.missiles
        step(1 / 30)
        if tur.missiles < n:
            fired.append(w.time)
    assert len(fired) == 5 and fired[3] < 60            # four, then a long wait
    assert 299 < fired[4] - fired[0] < 304
    # A rebuilt turret comes back with a full load.
    w.damage(tur, 1e6, 0, tur.pos, "laser", [])
    w.respawn(tur, [])
    assert tur.missiles == 4 and tur.reload_timer == 0


def test_carriers_never_come_closer_than_they_start():
    w, red, blue = capital_world()
    start = w.arena.distance(red.pos, blue.pos)
    x, gaps = red.pos[0], []
    lap = w.arena.size / w.tuning.capital.speed
    for _ in range(int(lap / 0.5)):                      # all the way round, over the arena's edge
        w.step({}, 0.5)
        gaps.append(float(w.arena.distance(red.pos, blue.pos)))
    assert min(gaps) >= start - 1e-6
    assert max(gaps) > w.arena.size * 0.7                # as far apart as the arena allows
    # Back where it started, to within the last half-second step.
    assert red.pos[0] == x and (abs(w.arena.delta(red.pos, np.array([x, 0, w.arena.size / 2]))[2])
                                < w.tuning.capital.speed * 0.5 + 1e-6)


def test_nothing_is_built_in_the_carriers_way():
    for seed in range(15):
        w = World(seed=seed, rules=MatchRules("team", capitals=True))
        caps = [w.add_capital(1), w.add_capital(2)]
        w.setup_base()
        w.setup_powerups()
        assert len(w.terrain) > 45 and len(w.guns()) == w.tuning.guns.count
        half = w.tuning.capital.lane_half
        for cap in caps:
            off = np.abs(w.arena.delta(cap.pos, w.terrain.center)[:, 0]) - w.terrain.half[:, 0]
            assert off.min() >= half
            for p in [g.pos for g in w.guns()] + [p.pos for p in w.powerups]:
                assert abs(w.arena.delta(cap.pos, p)[0]) >= half


def test_turrets_ride_along_even_while_destroyed():
    w, red, blue = capital_world()
    dead, live = w.turrets_of(1)[:2]
    w.damage(dead, 1e6, 0, dead.pos, "missile", [])
    start, farthest = red.pos.copy(), 0.0
    for t in range(500):
        w.step({}, 0.5)
        farthest = max(farthest, np.linalg.norm(w.arena.delta(start, red.pos)))
        for tur in (dead, live):
            assert np.allclose(w.arena.delta(red.pos, tur.pos), tur.mount @ red.R)
    assert dead.alive and farthest > 500
    assert np.allclose(live.velocity, red.velocity) and np.linalg.norm(live.velocity) > 0


def test_a_slow_shot_led_at_a_moving_turret_hits_it():
    from spacecombat.sim.aim import lead_point
    w, red, blue = capital_world()
    me = w.add_ship("ME", team=1)
    tur = w.turrets_of(2)[1]
    start = w.arena.wrap(tur.pos + np.array([700.0, 250.0, 0.0]))
    aim = lead_point(w.arena.delta(start, tur.pos), tur.velocity, 300.0)
    w.lasers.add(start, aim / np.linalg.norm(aim) * 300.0, me.id, me.team, 5.0)
    me.pos = w.arena.wrap(blue.pos + np.array([0.0, 400.0, 2000.0]))
    hits = []
    for _ in range(200):
        hits += [e for e in w.step({}, DT) if isinstance(e, ev.Hit) and e.attacker_id == me.id]
    assert [h.target_id for h in hits] == [tur.id]
    # 2.5 s of flight: aimed at where the turret was, it would have been 50 off.
    assert w.tuning.capital.speed * 2.5 > w.tuning.capital.turret_radius
