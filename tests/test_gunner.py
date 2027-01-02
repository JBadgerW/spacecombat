"""Players in gun turrets and ground guns."""
import math

import numpy as np
import pytest

from spacecombat import scenarios
from spacecombat.input.controls import ControlState
from spacecombat.match import GUN, MatchSetup, build_match
from spacecombat.math3d import attitude, heading_climb
from spacecombat.sim import events as ev
from spacecombat.sim import gunnery
from spacecombat.sim.rules import TEAMS, standings
from spacecombat.sim.tuning import Tuning
from spacecombat.sim.world import DT
from spacecombat.ui.menus import StationMenu


def carrier_match(turret=2, station=GUN, scenario="carriers", **kw):
    """You in one of Red's turrets, and nobody else about."""
    setup = MatchSetup(mode=TEAMS, capitals=True, bots=0, score_limit=0, station=station, turret=turret, **kw)
    tuning = Tuning.from_overrides(scenarios.merged_tuning(scenario, None))
    w, me, _ = build_match(setup, "ME", tuning, seed=3)
    return w, me


def base_match(seed=3):
    w, me, _ = build_match(MatchSetup(bots=0, score_limit=0, station=GUN), "ME", seed=seed)
    return w, me


def run(w, seconds, inputs=None):
    out = []
    for _ in range(round(seconds / DT)):
        out += w.step(inputs or {}, DT)
    return out


def foe_at(w, me, off, team=2):
    foe = w.add_ship("FOE", team=team, pos=w.arena.wrap(me.pos + np.asarray(off, float)), R=attitude(0.0, 0.0))
    foe.invulnerable = 0.0
    return foe


def point_at(w, me, off):
    d = np.asarray(off, float) / np.linalg.norm(off)
    me.R = attitude(*heading_climb(d))


def hold(ship):
    """Keep a ship where it is (step() would fly it on)."""
    ship.step = lambda ctl, dt, arena: ship.snap()


def silence_the_rest(w, me):
    """Keep the empty guns out of it."""
    for g in w.turrets_of(1) + w.turrets_of(2) + w.guns():
        if g.id != me.post:
            g.fire_cooldown = g.missile_cooldown = 1e9


# ---- getting into one ------------------------------------------------------
@pytest.mark.parametrize("turret, name", [(1, "FORE TURRET"), (2, "MIDSHIPS TURRET"), (3, "AFT TURRET")])
def test_you_start_in_the_turret_you_chose(turret, name):
    w, me = carrier_match(turret)
    gun = w.ships[me.post]
    assert me.alive and gun.team == me.team == 1 and gun.manned_by == me.id
    assert gunnery.station_name(w, gun) == name
    assert me in w.fighters() and me in standings(w) and not me.is_fighter


def test_without_a_carrier_you_get_a_ground_gun():
    w, me = base_match()
    assert me.alive and w.ships[me.post].is_gun
    assert w.ships[me.post] not in w.enemies_of(me)


def test_you_ride_along_with_the_carrier():
    w, me = carrier_match()
    before = me.pos.copy()
    run(w, 1.0)
    assert np.allclose(me.pos, w.ships[me.post].pos)
    assert w.arena.distance(before, me.pos) == pytest.approx(w.tuning.capital.speed, rel=0.01)


# ---- aiming ------------------------------------------------------------------
@pytest.mark.parametrize("scenario, team", [("carriers", 1), ("cavern_carriers", 2)])
def test_it_turns_all_the_way_round_and_stops_at_its_limits(scenario, team):
    w, me = carrier_match(scenario=scenario, player_team=team)
    gun = w.ships[me.post]
    assert gun.up_sign == (1 if team == 1 else -1)
    low, high = gunnery.limits(w.tuning, gun)
    run(w, 3.0, {me.id: ControlState(pitch=1.0)})
    assert heading_climb(me.R[2])[1] == pytest.approx(high, abs=1e-6)
    run(w, 3.0, {me.id: ControlState(pitch=-1.0)})
    assert heading_climb(me.R[2])[1] == pytest.approx(low, abs=1e-6)
    assert me.R[1, 1] > 0 and gun.up_sign == (1 if team == 1 else -1)    # the view is upright, the gun isn't
    assert np.allclose(gun.R[2], me.R[2])
    turned, last = 0.0, heading_climb(me.R[2])[0]
    for _ in range(240):
        w.step({me.id: ControlState(yaw=1.0)}, DT)
        now = heading_climb(me.R[2])[0]
        turned, last = turned + (now - last + math.pi) % (2 * math.pi) - math.pi, now
    assert turned > 2 * math.pi


def test_it_gets_to_speed_quickly_and_the_tuning_can_change_that():
    def swing(over, seconds):
        w, me, _ = build_match(MatchSetup(bots=0, station=GUN), "ME", Tuning.from_overrides(over), seed=3)
        start = heading_climb(me.R[2])[0]
        run(w, seconds, {me.id: ControlState(yaw=1.0)})
        return math.degrees((heading_climb(me.R[2])[0] - start) % (2 * math.pi))
    assert swing(None, 0.25) > 20
    assert 1 < swing(None, DT * 3) < 4                   # a tap is still a small correction
    assert swing({"gunner": {"traverse": 60}}, 0.25) < swing(None, 0.25) / 2


# ---- shooting ------------------------------------------------------------------
@pytest.mark.parametrize("make, rate", [(carrier_match, "turret"), (base_match, "gun")])
def test_a_manned_gun_fires_faster_with_the_same_damage_and_reach(make, rate):
    w, me = make()
    c, g = w.tuning.capital, w.tuning.guns
    cooldown, damage, reach, speed = ((c.turret_cooldown, c.turret_damage, c.turret_range, c.turret_bolt_speed)
                                      if rate == "turret" else (g.cooldown, g.damage, g.range, g.bolt_speed))
    foe = foe_at(w, me, (0, 300, 300), team=2 if me.team else 0)
    silence_the_rest(w, me)
    hold(foe)
    point_at(w, me, (0, 300, 300))
    evs = run(w, 2 * cooldown + 0.3, {me.id: ControlState(fire=True)})
    shots = [e for e in evs if isinstance(e, ev.LaserFired) and e.ship_id == me.id]
    hits = [e for e in evs if isinstance(e, ev.Hit) and e.target_id == foe.id and e.attacker_id == me.id]
    assert len(shots) == 7 and len(hits) >= 2                  # three times its own rate
    assert {e.damage for e in hits} == {damage}
    assert np.linalg.norm(shots[0].vel) == pytest.approx(speed)
    assert np.allclose(shots[0].vel / speed, me.forward)              # no scatter
    assert gunnery.stats(w.tuning, w.ships[me.post]).range == reach


def test_kills_from_a_gun_are_yours():
    w, me = carrier_match()
    foe = foe_at(w, me, (0, 200, 300))
    silence_the_rest(w, me)
    hold(foe)
    foe.shields, foe.hull = 1.0, 0.0
    point_at(w, me, (0, 200, 300))
    evs = run(w, 0.6, {me.id: ControlState(fire=True)})
    assert me.kills == 1
    assert [e.killer_id for e in evs if isinstance(e, ev.Killed)] == [me.id]


def test_missiles_lock_in_two_seconds_and_go_one_at_a_time():
    w, me = carrier_match()
    gun = w.ships[me.post]
    foe = foe_at(w, me, (0, 250, 900))
    silence_the_rest(w, me)
    hold(foe)
    foe.spec = type(foe.spec)(max_shields=1e6)
    foe.shields = 1e6
    point_at(w, me, (0, 250, 900))
    run(w, 1.8)
    assert 0 < me.lock_progress < 1
    run(w, 0.4)
    assert me.lock_progress == 1.0
    evs = run(w, 0.1, {me.id: ControlState(missile=True)})
    assert [e.ship_id for e in evs if isinstance(e, ev.MissileFired)] == [me.id]
    assert gun.missiles == 3 == me.missiles and gun.missile_cooldown > 7 and 59 < gun.reload_timer <= 60
    assert gunnery.lock_state(w, me, gun) == "LOADING"
    foe.pos = w.arena.wrap(me.pos + np.array([0, 50.0, 200.0]))
    gun.missile_cooldown = 0.0
    point_at(w, me, (0, 50, 200))
    assert gunnery.lock_state(w, me, gun) == "TOO CLOSE"


def test_the_missiles_are_reloaded_a_minute_after_the_first():
    w, me = carrier_match()
    silence_the_rest(w, me)
    gun = w.ships[me.post]
    gun.missiles, gun.reload_timer = 0, w.tuning.capital.turret_reload
    run(w, 59.5)
    assert gun.missiles == me.missiles == 0
    run(w, 1.0)
    assert gun.missiles == me.missiles == 4 and gun.reload_timer == 0


def test_ground_guns_have_no_missiles():
    w, me = base_match()
    assert me.missiles == 0 and gunnery.lock_state(w, me, w.ships[me.post]) == "NO MISSILES"


def test_empty_guns_still_run_themselves():
    w, me = carrier_match()
    foe = foe_at(w, me, (300, 250, 0))
    hold(foe)
    foe.shields = 1e6
    ids = {t.id for t in w.turrets_of(1)}
    shooters = {e.ship_id for e in run(w, 4.0) if isinstance(e, ev.LaserFired)}
    assert ids - {me.post} <= shooters and me.post not in shooters and me.id not in shooters


# ---- being destroyed ---------------------------------------------------------------
def test_you_move_to_another_turret_then_to_the_nearest_ground_gun():
    w, me = carrier_match(1)
    seen = [me.post]
    for n in range(1, 3):
        w.damage(w.ships[me.post], 1e6, 0, me.pos, "laser", [])
        assert not me.alive and me.deaths == n and me.post == 0
        run(w, 2.9)
        assert not me.alive
        run(w, 0.2)
        assert me.alive and w.ships[me.post].is_turret and me.post not in seen
        seen.append(me.post)
    w.damage(w.ships[me.post], 1e6, 0, me.pos, "laser", [])
    here = me.pos.copy()
    run(w, 3.1)
    assert w.ships[me.post].is_gun
    assert me.post == min(w.guns(), key=lambda g: w.arena.distance(here, g.pos)).id
    # Next time, a rebuilt turret comes first again.
    w.respawn(w.ships[seen[0]], [])
    w.damage(w.ships[me.post], 1e6, 0, me.pos, "laser", [])
    run(w, 3.1)
    assert me.post == seen[0]


def destroy_all(w, me, crew=()):
    """Every gun `me` could use, theirs last, except those with these pilots in."""
    for g in w.turrets_of(1) + w.guns():
        if g.id != me.post and g.manned_by not in [p.id for p in crew]:
            w.damage(g, 1e6, 0, g.pos, "laser", [])
    w.damage(w.ships[me.post], 1e6, 0, me.pos, "laser", [])


def test_with_no_gun_free_the_ground_gun_nearest_your_carrier_is_rebuilt():
    w, me = carrier_match(1)
    mate = w.add_ship("MATE", team=1)
    gunnery.man(w, mate, w.turrets_of(1)[1])
    me.pos = w.capital_of(2).pos.copy()
    destroy_all(w, me, [mate])
    run(w, 2.9)
    assert not me.alive and not any(g.alive for g in w.guns())
    evs = run(w, 0.2)
    gun = w.ships[me.post]
    cap = w.capital_of(1)
    assert me.alive and gun.alive and gun.is_gun and gun.shields == gun.spec.max_shields == me.shields
    assert gun is min(w.guns(), key=lambda g: w.arena.distance(cap.pos, g.pos))
    assert {e.ship_id for e in evs if isinstance(e, ev.Respawned)} == {gun.id, me.id}
    others = [g for g in w.guns() if g is not gun]
    assert not any(g.alive for g in others)               # the rest take their two minutes
    assert all(g.respawn_timer == pytest.approx(120 - 3.1, abs=0.1) for g in others)


def test_two_gunners_without_a_gun_get_one_each():
    w, me = carrier_match(1)
    mate = w.add_ship("MATE", team=1)
    gunnery.man(w, mate, w.turrets_of(1)[1])
    destroy_all(w, me)
    run(w, 3.1)
    assert me.alive and mate.alive and me.post != mate.post
    assert all(w.ships[p.post].is_gun and w.ships[p.post].manned_by == p.id for p in (me, mate))


def test_without_a_carrier_the_nearest_destroyed_gun_is_rebuilt():
    w, me = base_match()
    here = me.post
    destroy_all(w, me)
    run(w, 3.1)
    assert me.alive and me.post == here


def test_with_every_ground_gun_occupied_you_wait():
    w, me = carrier_match(1)
    for g in w.guns():
        gunnery.man(w, w.add_ship("MATE", team=1), g)
    for t in w.turrets_of(1):
        w.damage(t, 1e6, 0, t.pos, "laser", [])
    run(w, 5.0)
    assert not me.alive and gunnery.spare_gun(w, me) is None
    w.turrets_of(1)[0].respawn_timer = 0.1
    run(w, 0.2)
    assert me.alive and w.ships[me.post].is_turret


def test_a_gun_you_take_over_keeps_its_damage():
    w, me = carrier_match(1)
    other = gunnery.battery(w, 1)[1]
    other.shields, other.missiles = 100.0, 1
    w.request_station(me.id, True, other.id)
    run(w, 3.1)
    assert me.post == other.id and me.shields == 100.0 and me.missiles == 1


# ---- friendly fire ------------------------------------------------------------------
def shoot(w, shooter, target, gun=0):
    d = np.array([0.0, 0.6, 0.8])
    w.lasers.add(w.arena.wrap(target.pos + d * 150), -d * 2600, shooter.id, shooter.team, 0.3, gun)
    return [e for e in run(w, 0.2) if isinstance(e, ev.Hit)]


def test_team_mates_can_hit_a_manned_turret_but_not_an_empty_one():
    w, me = carrier_match(1)
    mate = w.add_ship("MATE", team=1)
    silence_the_rest(w, me)
    empty = next(t for t in w.turrets_of(1) if not t.manned_by)
    assert not shoot(w, mate, empty)
    gun = w.ships[me.post]
    hits = shoot(w, mate, gun)
    assert [(e.target_id, e.attacker_id) for e in hits] == [(me.id, mate.id)]
    assert not shoot(w, empty, gun)                    # the same carrier's other turrets miss it
    gun.shields = 1.0
    shoot(w, mate, gun)
    assert not me.alive and mate.kills == 0 and me.deaths == 1


def test_a_team_mates_missile_can_hit_a_manned_turret():
    from spacecombat.sim.weapons import Missile
    for manned in (True, False):
        w, me = carrier_match(1)
        mate = w.add_ship("MATE", team=1)
        gun = w.ships[me.post] if manned else next(t for t in w.turrets_of(1) if not t.manned_by)
        before = gun.shields
        d = np.array([0.0, 0.6, 0.8])
        w.missiles.append(Missile(9, mate.id, 1, 0, w.arena.wrap(gun.pos + d * 200), -d, 500.0, age=1.0))
        run(w, 0.6)
        assert (gun.shields < before) == manned


def test_whose_side_a_manned_ground_gun_is_on():
    w, me = carrier_match(1)
    gun = w.guns()[0]
    friend, foe = w.add_ship("A", team=1), w.add_ship("B", team=2)
    assert gun in w.enemies_of(friend) and gun in w.enemies_of(foe)
    w.request_station(me.id, True, gun.id)
    run(w, 3.1)
    assert me.post == gun.id
    assert gun not in w.enemies_of(friend) and gun in w.enemies_of(foe)
    assert me not in w.enemies_of(foe)                 # the gun is the target, not the pilot
    assert [e.target_id for e in shoot(w, friend, gun)] == [me.id]     # but anyone can hit it


# ---- changing station ----------------------------------------------------------------
def test_leaving_a_dart_blows_it_up_and_drops_what_it_had():
    w, me = carrier_match(station="dart")
    me.missiles, me.full_rate, me.kills = 3, True, 5
    w.request_station(me.id, True, gunnery.battery(w, 1)[2].id)
    evs = run(w, DT)
    assert [(e.victim_id, e.kind) for e in evs if isinstance(e, ev.Killed)] == [(me.id, "station")]
    assert {(p.kind, p.amount) for p in w.powerups} == {("missiles", 3), ("rapid", 0)}
    assert not me.alive
    run(w, 3.1)
    assert me.alive and me.post == gunnery.battery(w, 1)[2].id
    assert me.kills == 5 and me.deaths == 0


@pytest.mark.parametrize("to_gun", [False, True])
def test_leaving_a_turret_blows_it_up_for_the_usual_time(to_gun):
    w, me = carrier_match(1)
    left = w.ships[me.post]
    other = gunnery.battery(w, 1)[1]
    w.request_station(me.id, to_gun, other.id if to_gun else 0)
    evs = run(w, DT)
    assert any(isinstance(e, ev.Killed) and e.kind == "station" for e in evs)
    assert not left.alive and left.manned_by == 0
    assert left.respawn_timer == pytest.approx(w.tuning.capital.turret_rebuild, abs=0.1)
    run(w, 3.1)
    assert me.alive and me.deaths == 0
    assert (me.post == other.id) if to_gun else (me.is_fighter and me.shields == 100)
    assert left.respawn_timer == pytest.approx(w.tuning.capital.turret_rebuild - 3.1, abs=0.1)
    left.respawn_timer = 0.5                   # (four minutes takes a while to simulate)
    run(w, 0.4)
    assert not left.alive
    run(w, 0.2)
    assert left.alive


def test_asking_for_where_you_are_changes_nothing():
    w, me = carrier_match(1)
    w.request_station(me.id, True, me.post)
    assert not [e for e in run(w, DT) if isinstance(e, ev.Killed)] and me.alive


def test_a_gun_whose_pilot_leaves_the_game_runs_itself():
    w, me = carrier_match(1)
    gun = w.ships[me.post]
    w.remove_ship(me.id)
    run(w, 0.1)
    assert gun.alive and gun.manned_by == 0


# ---- on screen -------------------------------------------------------------------------
@pytest.mark.parametrize("scenario", ["dogfight", "carriers", "cavern_carriers"])
@pytest.mark.parametrize("size", [(1024, 576), (1920, 1080), (800, 900)])
def test_the_gunners_display_draws(game, scenario, size):
    import pygame
    setup = scenarios.get(scenario).setup()
    setup.station = GUN
    game.windowed_size = size
    game.screen = pygame.Surface(size)
    game.camera.resize(*size)
    game.start_match(setup)
    p = game.player
    assert p.gunner
    game.input.read = lambda dt: ControlState(fire=True, yaw=0.4, pitch=0.2)
    for style in ("visor", "classic"):
        from spacecombat.render.visor import make_hud
        game.hud = make_hud(style, game.hud)
        for _ in range(4):
            for _ in range(10):
                game.step_sim()
            game.render(0.5)
    game.chase_view = True
    game.render(0.5)
    game.world.damage(game.world.ships[p.post], 1e6, 0, p.pos, "laser", game.pending_events)
    game.render(0.5)
    game.hud.damage_flash = 0.0
    for g in game.world.guns() + game.world.turrets_of(p.team):
        if g.alive:
            game.world.damage(g, 1e6, 0, g.pos, "laser", [])
    p.respawn_timer = 0.0
    game.render(0.5)


def test_change_station_from_the_pause_menu(game):
    game.start_match(scenarios.get("carriers").setup())
    game.open_pause_menu()
    item = next(i for i in game.menus.screens[-1].items if i.label == "CHANGE STATION")
    item.on_select()
    menu = game.menus.screens[-1]
    assert isinstance(menu, StationMenu)
    game.render(0.0)
    next(i for i in menu.items if i.label == "AFT TURRET").on_select()
    assert not game.menus.open
    for _ in range(200):
        game.step_sim()
    assert game.player.gunner and gunnery.station_name(game.world, game.world.ships[game.player.post]) == "AFT TURRET"
