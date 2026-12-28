"""The slow-motion replay when a carrier's destruction ends the match."""
import time

import numpy as np
import pygame
import pytest

from spacecombat import config
from spacecombat.__main__ import FINALE, OVER, PLAYING, Game
from spacecombat.input.controls import ControlState
from spacecombat.match import MatchSetup, build_match
from spacecombat.math3d import look_rotation
from spacecombat.sim.rules import MatchOver
from spacecombat.sim.weapons import Missile
from spacecombat.sim.world import DT

SETUP = dict(mode="team", bots=3, difficulty="drones", score_limit=0, capitals=True)


@pytest.fixture
def carrier_game():
    g = Game(config.load(), seed=4, start=MatchSetup(**SETUP))
    g.input.read = lambda dt: ControlState()
    yield g
    g._close_net()
    pygame.quit()


def final_shot(g):
    """The player's missile, on its way to an almost dead enemy carrier."""
    w, me = g.world, g.player
    cap = w.capital_of(3 - me.team)
    cap.shields = 10.0
    start = w.arena.wrap(cap.pos + cap.R[0] * 700 + cap.R[2] * 250 + np.array([0.0, 200.0, 0.0]))
    d = w.arena.delta(start, cap.pos)
    me.pos, me.R = start.copy(), look_rotation(d)
    me.snap()
    w.missiles.append(Missile(500, me.id, me.team, cap.id, start, d / np.linalg.norm(d), 500.0))
    return cap


def run_until(g, state, limit):
    """Frames until the game reaches a state."""
    for i in range(limit):
        if g.state == state:
            return i
        g.frame(1 / 60)
    raise AssertionError(f"still {g.state} after {limit} frames")


def test_carrier_kill_replays_the_shot_in_slow_motion_then_opens_the_menu(carrier_game):
    g = carrier_game
    cap = final_shot(g)
    run_until(g, FINALE, 200)
    fin = g.finale
    assert not g.menus.open and not fin.exploded
    assert fin.t < fin.end - 0.7                          # backed up before the blast
    assert "CARRIER DESTROYED" in fin.title and g.player.name in fin.credit
    shown = fin.frames[max(0, fin.next - 1)]
    assert cap.id in shown.ships and 500 in shown.missiles     # whole again, missile inbound
    # From outside, with the whole carrier and the pilot who fired in the scene.
    assert 400 < g.world.arena.distance(g.camera.pos, cap.pos) < 800
    assert g.camera.pos[1] > 100 and g.player.id in shown.ships
    before = 0
    while not fin.exploded:
        g.frame(1 / 60)
        before += 1
    assert 90 < before < 200                              # 0.8 s of play takes over 2 s
    after = run_until(g, OVER, 400)
    assert 260 < after < 310                              # and the explosion nearly 5
    assert "VICTORY" in g.menus.screens[-1].subtitle
    for _ in range(30):
        g.frame(1 / 60)                                   # it keeps playing behind the menu
    g.play_again()
    assert g.state == PLAYING and g.finale is None and not g.recorder.frames


def test_the_carrier_goes_up_in_a_chain_reaction(carrier_game):
    g = carrier_game
    final_shot(g)
    run_until(g, FINALE, 200)
    fin = g.finale
    went_off = []                                         # (real seconds, distance from the hit)
    real = fin.effects.hull_blast

    def note(pos, R, color, z):
        went_off.append((fin.since_blast, z))
        assert not fin.broken
        real(pos, R, color, z)
    fin.effects.hull_blast = note
    while not fin.broken:
        g.frame(1 / 60)
    g.frame(1 / 60)
    times = [t for t, _ in went_off]
    assert np.allclose(times, [0, 0.5, 0.75, 0.75, 0.75], atol=0.02)
    assert len({z for _, z in went_off}) == 5
    along = float(g.world.arena.delta(fin.wreck, fin.hit) @ fin.killed.R[2])
    reach = [abs(z - along) for _, z in went_off]
    assert reach == sorted(reach)                         # it spreads from where the shot landed


def test_escape_skips_the_replay(carrier_game):
    g = carrier_game
    final_shot(g)
    run_until(g, FINALE, 200)
    pygame.event.post(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_ESCAPE, mod=0, unicode=""))
    g.frame(1 / 60)
    assert g.state == OVER and g.menus.screens[-1].title == "MATCH OVER"


def test_carrier_lost_on_the_first_frame_to_nobody(carrier_game):
    g = carrier_game
    cap = g.world.capital_of(g.player.team)
    g.world.damage(cap, 1e6, 0, cap.pos, "crash", g.pending_events)
    g.frame(1 / 60)
    assert g.state == FINALE and g.finale.credit == ""
    run_until(g, OVER, 500)
    assert "DEFEAT" in g.menus.screens[-1].subtitle


def test_score_limit_ends_without_a_replay():
    g = Game(config.load(), seed=4, start=MatchSetup(**{**SETUP, "score_limit": 1}))
    try:
        foe = next(s for s in g.world.fighters() if s.team != g.player.team)
        g.world.damage(foe, 500, g.player.id, foe.pos, "laser", g.pending_events)
        g.frame(1 / 60)
        assert g.state == OVER and g.finale is None
    finally:
        pygame.quit()


@pytest.mark.parametrize("fps", [30, 60, 144, 240])
def test_lan_guest_gets_the_replay_at_any_frame_rate(fps):
    from spacecombat.net.host import HostSession
    setup = MatchSetup(**SETUP)
    world, me, bots = build_match(setup, "HOSTY", seed=2)
    host = HostSession("HOSTY", port=0, discovery_port=0, bind="127.0.0.1")
    g = Game(config.load(), seed=1)
    g.input.read = lambda dt: ControlState()
    try:
        host.attach(world, bots, setup, me.id)
        g.join(("127.0.0.1", host.port))
        g.net.team = 0                                     # either side: skip the question
        acc = 0.0
        for _ in range(fps * 3):
            host.poll()
            acc += 1 / fps
            while acc >= DT:
                acc -= DT
                events = []
                if world.time > 0.7 and not world.over:
                    cap = world.capital_of(2)
                    world.damage(cap, 1e6, me.id, cap.pos, "laser", events)
                host.after_step(events + world.step({}, DT))
            time.sleep(0.0005)
            g.frame(1 / fps)
            if g.state == FINALE:
                break
        assert g.state == FINALE and isinstance(g.world.over, MatchOver)
        assert g.finale.credit == "FINAL SHOT: HOSTY"
        g.frame(1 / fps)
    finally:
        g._close_net()
        host.close()
        pygame.quit()


def test_carriers_and_turrets_are_drawn_moving_smoothly(carrier_game):
    g = carrier_game
    w, cap = g.world, g.world.capital_of(1)
    tur = w.turrets_of(1)[0]
    g.step_sim()
    seen = [w.arena.delta(cap.prev_pos, g.interp(cap, a)[0]) @ cap.forward for a in (0.0, 0.5, 1.0)]
    assert np.allclose(seen, [0.0, cap.speed * DT / 2, cap.speed * DT])
    for a in (0.0, 0.5, 1.0):
        assert np.allclose(w.arena.delta(g.interp(cap, a)[0], g.interp(tur, a)[0]), tur.mount @ cap.R)
