"""The ships besides the Dart."""
import numpy as np
import pytest

from spacecombat import scenarios
from spacecombat.input.controls import ControlState
from spacecombat.match import GUN, STATIONS, MatchSetup, build_match
from spacecombat.net import protocol as P
from spacecombat.net.client import ClientSession
from spacecombat.render.models import CRAFT_MODELS
from spacecombat.render.visor import make_hud
from spacecombat.sim import events as ev
from spacecombat.sim.arena import Arena
from spacecombat.sim.hangar import ANVIL, CRAFT, DART, GNAT, MAUL
from spacecombat.sim.powerups import Powerup
from spacecombat.sim.rules import TEAMS
from spacecombat.sim.tuning import Tuning
from spacecombat.sim.world import DT, World
from spacecombat.ui.menus import BriefingMenu, StationMenu

from test_net import Rig
from test_net import run as run_rig

FIRE = ControlState(fire=True)


def duel(craft, foe=DART, dist=300.0, **kw):
    """Two ships, one behind the other, in an empty arena."""
    w = World(Arena(4000), seed=1, **kw)
    a = w.add_ship("A", pos=np.array([1000.0, 300.0, 1000.0]), R=np.eye(3), craft=craft)
    b = w.add_ship("B", pos=np.array([1000.0, 300.0, 1000.0 + dist]), R=np.eye(3), craft=foe)
    a.throttle = b.throttle = 0.0
    return w, a, b


def run(w, seconds, inputs=None):
    out = []
    for _ in range(round(seconds / DT)):
        out += w.step(inputs or {}, DT)
    return out


def carrier_match(station):
    w, me, _ = build_match(MatchSetup(mode=TEAMS, capitals=True, bots=0, score_limit=0, station=station), "ME", seed=2)
    return w, me


def test_the_dart_flies_by_the_ordinary_numbers():
    t = Tuning()
    assert (t.kit(DART).ship, t.kit(DART).laser, t.kit(DART).missile) == (t.ship, t.laser, t.missile)
    assert t.kit("no such ship") == t.kit(DART)


def test_tuning_reaches_every_craft_and_survives_the_network():
    t = Tuning.from_overrides({"laser": {"speed": 3000.0}, "craft": {
        "gnat": {"ship": {"yaw_rate": 1.5, "wings": 3}, "wheels": {}}, "bus": {}}})
    assert t.kit(GNAT).ship.yaw_rate == 1.5 and t.kit(GNAT).ship.max_shields == 55
    assert t.kit(ANVIL).laser.speed == 3000.0 and t.kit(ANVIL).laser.damage == 10
    again = Tuning.from_overrides(t.to_dict())
    assert all(again.kit(c) == t.kit(c) for c in CRAFT)


@pytest.mark.parametrize("craft", list(CRAFT))
def test_missiles_outrun_every_ship_but_torpedoes_only_the_slow_ones(craft):
    t = Tuning()
    assert t.kit(craft).ship.max_speed < t.missile.max_speed
    assert t.kit(MAUL).missile.max_speed < t.missile.max_speed


@pytest.mark.parametrize("craft", list(CRAFT))
def test_speed_and_turn(craft):
    w, a, _ = duel(craft, dist=1500)
    spec = w.tuning.kit(craft).ship
    a.throttle = 1.0
    run(w, 1.0, {a.id: ControlState(yaw=1.0)})
    assert a.speed == spec.max_speed and a.shields == spec.max_shields
    assert a.ang_vel[1] == pytest.approx(spec.yaw_rate, rel=0.01)


@pytest.mark.parametrize("craft,damage", [(DART, 12), (GNAT, 8), (ANVIL, 10), (MAUL, 10)])
def test_each_ships_own_bolts(craft, damage):
    w, a, b = duel(craft)
    hits = [e for e in run(w, 0.5, {a.id: FIRE}) if isinstance(e, ev.Hit)]
    assert hits and all(h.damage == damage and h.target_id == b.id for h in hits)


def test_the_anvil_fires_twice_as_fast_from_all_four_cannons():
    def shots(craft):
        w, a, _ = duel(craft, dist=1500)
        a.full_rate = True
        return [e for e in run(w, 1.0, {a.id: FIRE}) if isinstance(e, ev.LaserFired)]
    anvil = shots(ANVIL)
    assert len(anvil) >= 1.8 * len(shots(DART))
    assert len({round(float(e.pos[0])) for e in anvil}) == 4


@pytest.mark.parametrize("foe,off,hit", [(GNAT, 26, False), (DART, 26, True), (DART, 36, False), (ANVIL, 36, True)])
def test_small_ships_are_harder_to_hit(foe, off, hit):
    w, a, b = duel(DART, foe)
    vel = np.array([0.0, 0.0, 2600.0])
    w.lasers.add(a.pos + np.array([off, 0.0, 0.0]), vel, a.id, 0)
    assert any(isinstance(e, ev.Hit) for e in run(w, 0.3)) == hit


def test_top_speeds():
    t = Tuning()
    assert [t.kit(c).ship.max_speed for c in (GNAT, ANVIL, MAUL)] == [330, 243, 255]


def test_a_gnat_can_stop_and_still_turn():
    w, a, _ = duel(GNAT, dist=1500)
    a.throttle = 0.5
    run(w, 1.0, {a.id: ControlState(throttle=-1.0)})
    here, facing = a.pos.copy(), a.forward.copy()
    run(w, 1.0, {a.id: ControlState(yaw=1.0)})
    assert a.speed == 0 and np.allclose(a.pos, here) and float(facing @ a.forward) < 0.5


def test_a_gnat_fires_five_times_as_long_as_a_dart():
    def lasts(craft):
        w, a, _ = duel(craft, dist=1500)
        for tick in range(1200):
            w.step({a.id: FIRE}, DT)
            if a.overheated:
                return (tick + 1) * DT
    assert lasts(DART) == pytest.approx(3.0, abs=0.05)
    assert lasts(GNAT) == pytest.approx(15.0, abs=0.05)


def test_only_the_maul_starts_loaded():
    for craft, n in ((DART, 0), (GNAT, 0), (ANVIL, 0), (MAUL, 2)):
        w, me, _ = build_match(MatchSetup(bots=0, station=craft), "ME", seed=1)
        assert me.craft == craft and me.missiles == n and not me.full_rate
        me.missiles = 0
        w.damage(me, 1e6, 0, me.pos, "crash", [])
        run(w, 3.2)
        assert me.alive and me.craft == craft and me.missiles == n


def test_missile_pickups_fill_the_rack_the_ship_has():
    for craft, n, left in ((MAUL, 2, 0), (ANVIL, 4, 0), (GNAT, 0, 1)):
        w, a, _ = duel(craft, dist=1500)
        a.missiles = 0
        w.powerups = [Powerup(1, "missiles", a.pos.copy())]
        run(w, 0.05)
        assert a.missiles == n and len(w.powerups) == left       # (a Gnat leaves it for someone else)


def test_a_gnat_never_locks():
    w, a, b = duel(GNAT)
    a.target_id = b.id
    run(w, 1.5)
    assert a.lock_progress == 0.0


def test_five_torpedoes_sink_a_carrier():
    w, me = carrier_match(MAUL)
    cap = w.capital_of(2)
    for t in w.turrets_of(2):
        t.alive, t.respawn_timer = False, 1e9
    events, fired = [], 0
    for n in range(5):
        assert cap.alive
        me.missiles, me.missile_cooldown, me.invulnerable = max(1, me.missiles), 0.0, 1e9
        me.pos = w.arena.wrap(cap.pos + np.array([-600.0, 100.0, 0.0]))        # off its beam, facing it
        me.R = np.array([[0.0, 0.0, -1.0], [0.0, 1.0, 0.0], [1.0, 0.0, 0.0]])
        me.throttle, me.target_id, me.lock_progress = 0.0, cap.id, 1.0
        me.missile_held = False
        ctl = ControlState(missile=True, select_target=cap.id)
        for _ in range(240):
            events += w.step({me.id: ctl}, DT)
            fired = sum(isinstance(e, ev.MissileFired) and e.ship_id == me.id for e in events)
            if sum(isinstance(e, ev.Hit) and e.kind == "missile" for e in events) > n:
                break
    assert fired == 5 and not cap.alive


def test_torpedoes_leave_from_alternate_wingtips():
    w, a, b = duel(MAUL, dist=1200)
    sides = []
    for _ in range(2):
        a.target_id, a.lock_progress, a.missile_cooldown = b.id, 1.0, 0.0
        found = []
        w._launch_missile(a, found)
        sides.append(float(w.arena.delta(a.pos, found[0].pos)[0]))
    assert sorted(sides) == [-32.0, 32.0]


def test_a_torpedo_keeps_its_punch_if_its_pilot_changes_ship():
    w, a, b = duel(MAUL, ANVIL, dist=900)
    b.shields = 200.0
    a.target_id, a.lock_progress = b.id, 1.0
    w._launch_missile(a, [])
    a.craft = DART
    hits = [e for e in run(w, 5.0) if isinstance(e, ev.Hit) and e.kind == "missile"]
    assert hits and hits[0].damage == 250


def test_even_an_anvil_dies_on_a_carriers_hull():
    w, me = carrier_match(ANVIL)
    me.invulnerable = 0.0
    me.pos = w.capital_of(2).pos.copy()
    evs = w.step({}, DT)
    assert any(isinstance(e, ev.Killed) and e.victim_id == me.id for e in evs)


def test_changing_ship_in_a_match():
    w, me, _ = build_match(MatchSetup(bots=0, station=DART), "ME", seed=1)
    w.request_station(me.id, False, craft=DART)
    assert not run(w, 0.1) and me.alive                          # that's what they fly already
    w.request_station(me.id, False, craft=ANVIL)
    evs = run(w, 0.1)
    assert [e.kind for e in evs if isinstance(e, ev.Killed)] == ["station"] and me.deaths == 0
    assert me.craft == DART                                      # (still the one that's blowing up)
    run(w, 3.2)
    assert me.alive and me.craft == ANVIL and me.shields == 200
    w.request_station(me.id, True)
    run(w, 3.4)
    assert me.gunner
    w.request_station(me.id, False, craft=GNAT)
    run(w, 3.4)
    assert me.alive and not me.gunner and me.craft == GNAT and me.shields == 55


def test_the_wire_carries_the_craft():
    w, a, b = duel(MAUL)
    assert P.ship_from_wire(P.ship_to_wire(a))["craft"] == MAUL
    a.target_id = b.id
    w._launch_missile(a, [])
    assert P.missile_from_wire(P.missile_to_wire(w.missiles[0])).craft == MAUL


def test_a_lan_player_flies_and_changes_ship():
    rig = Rig(MatchSetup(bots=0, score_limit=0))
    try:
        c = ClientSession(("127.0.0.1", rig.host.port), "PAL", station=ANVIL)
        rig.clients.append(c)
        while c.status == "connecting":
            c.poll()
            rig.host.poll()
        run_rig(rig, 30)
        real = rig.world.ships[c.own_id]
        assert real.craft == ANVIL and c.own.craft == ANVIL
        assert c.own.spec == real.spec == rig.world.tuning.kit(ANVIL).ship
        c.change_station(False, craft=GNAT)
        run_rig(rig, 230)
        assert real.alive and real.craft == GNAT and real.deaths == 0
        assert c.own.craft == GNAT and c.own.spec.yaw_rate == 2.0
    finally:
        rig.close()


def test_every_model_is_the_same_on_both_sides():
    for name, m in CRAFT_MODELS.items():
        pts = {tuple(np.round(v, 3) + 0.0) for v in m.verts}
        assert pts == {tuple(np.round(v * (-1, 1, 1), 3) + 0.0) for v in m.verts}, name
    gnat = {tuple(np.round(v, 3) + 0.0) for v in CRAFT_MODELS[GNAT].verts}
    assert gnat == {(x, -y + 0.0, z) for x, y, z in gnat}        # and the Gnat above and below, too


@pytest.mark.parametrize("craft", [GNAT, ANVIL, MAUL])
@pytest.mark.parametrize("scenario", ["dogfight", "cavern_carriers"])
def test_flying_and_dying_draw(game, craft, scenario):
    setup = scenarios.get(scenario).setup()
    setup.station = craft
    game.start_match(setup)
    assert game.player.craft == craft
    game.input.read = lambda dt: ControlState(fire=True, yaw=0.2)
    for style in ("visor", "classic"):
        game.hud = make_hud(style, game.hud)
        for chase in (False, True):
            game.chase_view = chase
            for _ in range(5):
                game.step_sim()
            game.render(0.5)
    foe = next(s for s in game.world.fighters() if s is not game.player)
    foe.craft = craft
    if craft == MAUL:
        game.player.target_id = foe.id
        game.world._launch_missile(game.player, [])
        game.render(0.5)
    foe.invulnerable = 0.0
    game.world.damage(foe, 1e6, 0, foe.pos, "laser", game.pending_events)
    game.render(0.5)


def test_choosing_a_ship_in_the_menus(game):
    menu = BriefingMenu(game, scenarios.get("carriers"))
    game.menus.push(menu)
    menu.selected = [i.label for i in menu.items].index("YOU FLY")
    seen = []
    for _ in STATIONS:
        game.render(0.0)
        seen.append((menu.setup.station, menu.picture))
        menu.act("right")
    assert [s for s, _ in seen] == STATIONS and all(s == p for s, p in seen)
    menu.act("right")
    menu.launch()
    assert game.player.craft == GNAT
    game.menus.push(StationMenu(game))
    items = game.menus.screens[-1].items
    assert items[1].label == "GNAT:  YOU ARE HERE"
    next(i for i in items if i.label == "MAUL").on_select()
    for _ in range(200):
        game.step_sim()
    assert game.player.craft == MAUL and game.setup.station == MAUL
    game.play_again()
    assert game.player.craft == MAUL


def test_an_unknown_ship_in_the_settings_is_ignored():
    assert scenarios.get("dogfight").setup({"station": "blimp"}).station == DART
    assert scenarios.get("dogfight").setup({"station": GUN}).station == GUN
