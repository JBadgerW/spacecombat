import json

import numpy as np
import pygame
import pytest

from spacecombat import config
from spacecombat.__main__ import Game
from spacecombat.match import MatchSetup
from spacecombat.scenarios import BY_ID, SCENARIOS, load_setup


def key(k):
    return pygame.event.Event(pygame.KEYDOWN, key=k, mod=0, unicode="", scancode=0)


def press(g, *keys):
    for k in keys:
        g.menus.handle_event(key(k))


def test_rebind_key_through_menus_and_save(isolated_config):
    g = Game(config.load(), seed=1, start=MatchSetup(bots=1))
    try:
        g.handle_events()
        g.open_pause_menu()
        assert g.menus.open and not g.input.mouse.active
        press(g, pygame.K_DOWN, pygame.K_RETURN)          # PAUSED -> CONTROLS
        press(g, pygame.K_RETURN)                          # CONTROLS -> KEYBOARD
        assert g.menus.screens[-1].title == "KEYBOARD"
        press(g, pygame.K_RETURN)                          # PITCH DOWN: capture
        assert g.menus.capture is not None
        press(g, pygame.K_s)                               # S was PITCH UP's key
        assert "s" in g.cfg["keyboard"]["pitch_down"]
        assert "s" not in g.cfg["keyboard"]["pitch_up"]
        # The live keyboard reader uses the new binding right away.
        assert pygame.key.key_code("s") in g.input.keyboard.codes["pitch_down"]
        press(g, pygame.K_ESCAPE, pygame.K_ESCAPE)         # back to PAUSED (saves)
        saved = json.loads(config.config_path().read_text())
        assert "s" in saved["keyboard"]["pitch_down"]
        press(g, pygame.K_ESCAPE)                          # resume
        assert not g.menus.open and g.input.mouse.active
        g.render(0.0)
    finally:
        pygame.quit()


def test_menus_render_every_screen(isolated_config):
    from spacecombat.ui.menus import (ControlsMenu, GamepadMenu, JoystickMenu,
                                      KeyboardMenu, MouseMenu, PauseMenu)
    from spacecombat.ui.menus import SingleMenu, TitleMenu
    g = Game(config.load(), seed=1, start=MatchSetup(bots=2))
    try:
        for cls in (TitleMenu, SingleMenu, PauseMenu, ControlsMenu, KeyboardMenu, MouseMenu,
                    JoystickMenu, GamepadMenu):
            g.menus.push(cls(g))
            g.render(0.0)
            for _ in range(len(g.menus.screens[-1].items)):
                press(g, pygame.K_DOWN)
            press(g, pygame.K_LEFT, pygame.K_RIGHT)
            assert isinstance(g.menus.screens[-1], cls)
            g.render(0.0)
        # Joystick capture with nothing plugged in just shows a message.
        g.menus.screens[-1].selected = 3
        press(g, pygame.K_RETURN)
        assert g.menus.capture is None and "NO GAMEPAD" in g.menus.message
    finally:
        pygame.quit()


def labels(g):
    return [it.label for it in g.menus.screens[-1].items]


def choose(g, label):
    """Select an item of the top screen by name."""
    g.menus.screens[-1].selected = labels(g).index(label)
    press(g, pygame.K_RETURN)


def pump(g, done, host=None):
    """Run a game's network (and another host's) until done() or a second has passed."""
    import time
    for _ in range(500):
        g._poll_net()
        if host is not None:
            host.poll()
        if g.menus.open:
            g.menus.update(0.0)
        if done():
            return True
        time.sleep(0.002)
    return False


def test_title_to_scenario_to_match(isolated_config):
    g = Game(config.load(), seed=3)
    try:
        assert labels(g)[:3] == ["SINGLE PLAYER", "HOST LAN GAME", "JOIN LAN GAME"]
        press(g, pygame.K_RETURN)
        assert g.menus.screens[-1].title == "SINGLE PLAYER"
        press(g, pygame.K_RETURN)                          # CHOOSE SCENARIO is ready to press
        assert g.menus.screens[-1].title == "CHOOSE A SCENARIO"
        press(g, pygame.K_RIGHT, pygame.K_RETURN)          # the second tile
        scr = g.menus.screens[-1]
        assert scr.title == "TEAM DOGFIGHT" and scr.setup.mode == "team"
        scr.selected = labels(g).index("BOTS")
        press(g, pygame.K_RIGHT)                           # 3 -> 4
        g.render(0.0)
        choose(g, "LAUNCH")
        assert g.state == "playing" and not g.menus.open
        teams = sorted(s.team for s in g.world.fighters())
        assert teams == [1, 1, 2, 2, 2]     # player on red; the odd bot joins the other team
        saved = json.loads(config.config_path().read_text())
        assert saved["scenario"] == "team" and saved["scenarios"]["team"]["bots"] == 4
        assert load_setup(config.load()).bots == 4
        g.change_scenario()
        assert g.state == "title" and g.menus.screens[-1].current().label == "TEAM DOGFIGHT"
        press(g, pygame.K_ESCAPE, pygame.K_ESCAPE)
        assert g.menus.screens[-1].title == "SPACE COMBAT"
    finally:
        pygame.quit()


@pytest.mark.parametrize("size", [(1024, 576), (1280, 720), (1920, 1080)])
def test_new_screens_fit_and_every_item_can_be_reached(isolated_config, size):
    from spacecombat.ui.menus import BriefingMenu, HostMenu, JoinMenu, ScenarioMenu, SingleMenu, TitleMenu
    g = Game(config.load(), seed=1)
    window = pygame.Rect(0, 0, *size)
    g.screen = pygame.display.set_mode(size)
    try:
        screens = [TitleMenu(g), SingleMenu(g), HostMenu(g), JoinMenu(g), ScenarioMenu(g)]
        screens += [BriefingMenu(g, s) for s in SCENARIOS]
        for s in SCENARIOS:                                # (their longest form: with a turret to choose)
            screens.append(BriefingMenu(g, s))
            screens[-1].setup.station = "gun"
        g.cfg["net"]["station"] = "gun"
        for scr in screens:
            g.menus.push(scr)
            g.menus.draw(g.screen)
            rects = [r for r in scr.rects if r]
            assert len(rects) == sum(it.selectable for it in scr.items)
            assert all(window.contains(r) for r in rects)
            assert not any(a.colliderect(b) for i, a in enumerate(rects) for b in rects[i + 1:])
            if scr.spatial:
                seen, todo = set(), [scr.selected]
                while todo:
                    i = todo.pop()
                    if i in seen:
                        continue
                    seen.add(i)
                    for d in ("up", "down", "left", "right"):
                        scr.selected = i
                        scr.nav(d)
                        todo.append(scr.selected)
                assert seen == set(range(len(scr.items)))
    finally:
        g.menus.clear()
        pygame.quit()


def test_mouse_clicks_a_tile(isolated_config):
    g = Game(config.load(), seed=1)
    try:
        g.render(0.0)
        at = g.menus.screens[-1].rects[2].center
        g.menus.handle_event(pygame.event.Event(pygame.MOUSEMOTION, pos=at, rel=(0, 0), buttons=(0, 0, 0)))
        g.menus.handle_event(pygame.event.Event(pygame.MOUSEBUTTONDOWN, pos=at, button=1))
        assert g.menus.screens[-1].title == "JOIN LAN GAME"
    finally:
        g.menus.clear()
        pygame.quit()


def test_gamepad_start_selects_on_the_title_and_resumes_when_paused(isolated_config):
    g = Game(config.load(), seed=1)
    try:
        g.input.nav_events = lambda dt: ["start"]
        g.menus.update(0.0)
        assert g.menus.screens[-1].title == "SINGLE PLAYER"       # (it used to close the whole menu)
        g.start_match(MatchSetup(bots=1))
        g.open_pause_menu()
        g.menus.update(0.0)
        assert not g.menus.open and g.state == "playing"
    finally:
        pygame.quit()


def type_text(g, text, erase=0):
    press(g, *[pygame.K_BACKSPACE] * erase)
    for ch in text:
        g.menus.handle_event(pygame.event.Event(pygame.KEYDOWN, key=ord(ch), mod=0, unicode=ch, scancode=0))
    press(g, pygame.K_RETURN)


def test_pilot_name_entry(isolated_config):
    from spacecombat.ui.menus import SingleMenu
    g = Game(config.load(), seed=3)
    try:
        g.menus.push(SingleMenu(g))
        choose(g, "PILOT NAME")
        assert g.menus.capture and g.menus.capture.kind == "text"
        type_text(g, "ace7", erase=10)
        assert g.cfg["player_name"] == "ACE7"
    finally:
        pygame.quit()


def test_join_screen_takes_an_address_and_port(isolated_config):
    from spacecombat.ui.menus import JoinMenu
    g = Game(config.load(), seed=3)
    try:
        g.menus.push(JoinMenu(g))
        choose(g, "CONNECT")
        assert g.net is None and "ADDRESS" in g.menus.message
        choose(g, "ADDRESS")
        type_text(g, "127.0.0.1:50123")
        assert g.cfg["net"]["last_address"] == "127.0.0.1" and g.cfg["net"]["join_port"] == 50123
        choose(g, "PORT")
        type_text(g, "50124", erase=5)
        assert g.cfg["net"]["port"] == 47800                # the one for hosting is separate
        choose(g, "CONNECT")
        assert g.net.address == ("127.0.0.1", 50124)
        assert g.menus.screens[-1].title == "CONNECTING"
    finally:
        g._close_net()
        g.menus.clear()
        pygame.quit()


def test_friends_wait_while_the_host_chooses(isolated_config):
    """Join before there's a match, play, wait again while the host changes scenario, play that."""
    from spacecombat.net.host import HostSession
    from spacecombat.match import build_match
    host = HostSession("HOSTY", port=0, discovery_port=0, bind="127.0.0.1")
    g = Game(config.load(), seed=1)

    def host_plays(scenario):
        setup = BY_ID[scenario].setup()
        world, me, bots = build_match(setup, "HOSTY", seed=5)
        host.attach(world, bots, setup, me.id)
        return world
    try:
        g.join(("127.0.0.1", host.port))
        assert pump(g, lambda: g.menus.screens[-1].title == "WAITING FOR THE HOST", host)
        assert host.waiting() == ["PLAYER"]
        g.render(0.0)
        world = host_plays("strike")
        assert pump(g, lambda: g.state == "playing", host)      # co-op: no team question
        assert g.player.team == 1 and world.ships[g.player.id].name == "PLAYER"
        assert host.waiting() == []
        host.open_lobby()
        assert pump(g, lambda: g.state == "title" and g.net.status == "waiting", host)
        assert g.menus.screens[-1].title == "WAITING FOR THE HOST"
        host_plays("dogfight")
        assert pump(g, lambda: g.state == "playing", host)
        assert g.player.team == 0
    finally:
        g._close_net()
        host.close()
        pygame.quit()


def test_hosting_opens_before_the_match_and_survives_a_change_of_scenario(isolated_config):
    from spacecombat.net.client import ClientSession
    cfg = config.load()
    cfg["net"]["port"] = 0                                  # any free port
    g = Game(cfg, seed=1)
    c = None

    def pump_client(done):
        return pump(g, lambda: (c.poll(), done())[1])
    try:
        choose(g, "HOST LAN GAME")
        press(g, pygame.K_RETURN)
        assert g.net_mode == "host" and g.menus.screens[-1].title == "CHOOSE A SCENARIO"
        c = ClientSession(("127.0.0.1", g.net.port), "GUEST")
        assert pump_client(lambda: c.status == "waiting") and c.pilots == ["PLAYER", "GUEST"]
        g.frame(0.05)                                       # the demo goes on behind the menu
        g.menus.screens[-1].selected = 3                    # CARRIER STRIKE
        press(g, pygame.K_RETURN, pygame.K_RETURN)
        assert g.state == "playing" and pump_client(lambda: c.status == "connected")
        g.change_scenario()
        assert g.menus.screens[-1].title == "CHOOSE A SCENARIO"
        assert pump_client(lambda: c.status == "waiting")
        g.frame(0.05)
        press(g, pygame.K_ESCAPE)                           # back out: the game closes
        assert g.net is None and g.menus.screens[-1].title == "HOST LAN GAME"
        for _ in range(100):
            c.poll()
        assert c.status == "closed"
    finally:
        g._close_net()
        if c is not None:
            c.close()
        pygame.quit()


def test_joining_a_team_game_asks_for_a_team(isolated_config):
    import time

    from spacecombat.match import build_match
    from spacecombat.net.host import HostSession
    from spacecombat.ui.menus import TeamMenu
    setup = MatchSetup(mode="team", bots=2, score_limit=0)
    host = HostSession("HOSTY", port=0, discovery_port=0, bind="127.0.0.1")
    world, me, bots = build_match(setup, "HOSTY", seed=5)
    host.attach(world, bots, setup, me.id)
    g = Game(config.load(), seed=1)

    def pump(done):
        for _ in range(200):
            g._poll_net()
            host.poll()
            if done():
                return True
            time.sleep(0.002)
        return False
    try:
        g.join(("127.0.0.1", host.port))
        assert pump(lambda: isinstance(g.menus.screens[-1], TeamMenu))
        g.render(0.0)
        press(g, pygame.K_DOWN, pygame.K_RETURN)           # BLUE TEAM
        assert pump(lambda: g.state == "playing")
        assert not g.menus.open and g.player.team == 2
        g.to_title()
        g.join(("127.0.0.1", host.port))
        assert pump(lambda: isinstance(g.menus.screens[-1], TeamMenu))
        press(g, pygame.K_ESCAPE)
        assert g.net is None and g.menus.screens[-1].title == "SPACE COMBAT"
    finally:
        g._close_net()
        host.close()
        pygame.quit()


def test_a_host_always_sees_the_address_to_call_out(isolated_config, monkeypatch):
    from spacecombat.net import discovery
    monkeypatch.setattr(discovery, "local_addresses", lambda: ["192.168.1.20"])
    cfg = config.load()
    cfg["net"]["port"] = 0
    g = Game(cfg, seed=1)
    try:
        seen = []
        text = g.hud.text
        monkeypatch.setattr(g.hud, "text", lambda surf, s, *a, **k: (seen.append(s), text(surf, s, *a, **k)))

        def shown():
            seen.clear()
            g.render(0.5)
            return "HOST 192.168.1.20" in seen and f"PORT {g.net.port if g.net else 0}" in seen
        assert not shown()                                  # nothing to join yet
        g.open_lobby()
        assert shown()
        g.start_match(MatchSetup(bots=1, difficulty="drones"))
        assert shown()
        g.change_scenario()
        assert shown()
        g.close_lobby()
        assert not shown()
    finally:
        g._close_net()
        pygame.quit()


def test_the_dogfight_tiles_darts_fly_nose_first():
    from spacecombat.render import art
    from spacecombat.render.models import DART
    nose, tail = DART.verts[:, 2].argmax(), DART.verts[:, 2].argmin()
    for verts, _, _ in art.PICTURES["dogfight"]:
        x, _, z = verts.mean(axis=0)
        moving = (z, -x)                                    # as draw() turns the picture, angle increasing
        ahead = verts[nose] - verts[tail]
        assert ahead[0] * moving[0] + ahead[2] * moving[1] > 0.9 * np.hypot(*moving) * np.hypot(ahead[0], ahead[2])
