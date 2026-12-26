import numpy as np

from spacecombat import config
from spacecombat.input.controls import ControlState
from spacecombat.match import MatchSetup, build_match
from spacecombat.math3d import look_rotation
from spacecombat.sim.events import Hit
from spacecombat.sim.tuning import AIM_ASSIST, Tuning
from spacecombat.sim.world import World


def test_defaults_are_the_slower_smaller_game():
    t = Tuning()
    assert t.arena_size == 4000 and t.ship.max_speed == 380
    # Lasers can't reach past what you can see, so nothing is shot "around" the wrap.
    assert t.laser.life * (t.laser.speed + t.ship.max_speed) <= t.view_range * 1.05
    assert t.missile.lock_range <= t.view_range


def test_overrides_change_only_what_is_listed():
    t = Tuning.from_overrides({"arena_size": 5000, "ship": {"max_speed": 500},
                               "laser": {"hit_radius": 35}, "bogus": 1})
    assert t.arena_size == 5000 and t.ship.max_speed == 500 and t.ship.min_speed == 85
    assert t.laser.hit_radius == 35 and t.laser.damage == Tuning().laser.damage


def test_world_and_every_ship_use_the_same_tuning():
    t = Tuning.from_overrides({"arena_size": 3000, "ship": {"max_speed": 300}})
    w, p, bots = build_match(MatchSetup(bots=3), "ME", tuning=t, seed=1)
    assert w.arena.size == 3000 and w.view_range == 3000 * t.view_range_fraction
    assert all(s.spec.max_speed == 300 for s in w.fighters())


def test_settings_file_tuning_reaches_the_game(isolated_config):
    cfg = config.load()
    cfg["tuning"] = {"ship": {"max_speed": 400}}
    config.save(cfg)
    assert Tuning.from_overrides(config.load()["tuning"]).ship.max_speed == 400


def offset_shot(assist: str) -> bool:
    """Fire one bolt with the target ~3 deg off the nose. Does it hit?"""
    w = World(seed=1)
    a = w.add_ship("A", pos=[1000, 300, 2000], R=look_rotation([1, 0, 0]))
    b = w.add_ship("B", pos=[1600, 300 + 600 * np.tan(0.05), 2000], R=look_rotation([0, 0, 1]))
    a.throttle = b.throttle = 0.0
    a.aim_assist = AIM_ASSIST[assist]
    events = w.step({a.id: ControlState(fire=True)})
    for _ in range(40):
        events += w.step({})
    return any(isinstance(e, Hit) and e.target_id == b.id for e in events)


def test_aim_assist_bends_close_shots_onto_the_target():
    assert not offset_shot("off")
    assert not offset_shot("low")       # 3 deg is outside the low cone (2.6 deg)
    assert offset_shot("high")


def test_bots_get_no_aim_assist_and_players_get_their_setting():
    w, p, bots = build_match(MatchSetup(bots=2), "ME", seed=1, aim_assist=AIM_ASSIST["high"])
    assert p.aim_assist == AIM_ASSIST["high"]
    assert all(w.ships[b.ship_id].aim_assist == 0 for b in bots)


def test_aim_assist_halves_from_slowest_to_fastest():
    import dataclasses
    import math

    import numpy as np

    from spacecombat.math3d import IDENTITY
    from spacecombat.sim.world import World

    def bends(throttle, fraction):
        """Is a shot this fraction of the assist cone off the target steered onto it?"""
        w = World(seed=1)
        me = w.add_ship("ME", pos=[1000, 300, 1000], R=IDENTITY)
        me.aim_assist, me.throttle = 0.09, throttle
        a = 0.09 * fraction
        foe = w.add_ship("FOE", pos=me.pos + 600 * np.array([math.sin(a), 0, math.cos(a)]), R=IDENTITY)
        foe.spec = dataclasses.replace(foe.spec, min_speed=0.0, max_speed=0.0)
        return not np.allclose(w._assisted_aim(me, me.pos, 2600.0), me.forward)

    for throttle, cone in ((0.0, 1.0), (0.5, 0.75), (1.0, 0.5)):
        assert bends(throttle, cone - 0.03) and not bends(throttle, cone + 0.03)
