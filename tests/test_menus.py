import json

import pygame

from spacecombat import config
from spacecombat.__main__ import Game
from spacecombat.match import MatchSetup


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
    from spacecombat.ui.menus import MatchOverMenu, SetupMenu, TitleMenu
    g = Game(config.load(), seed=1, start=MatchSetup(bots=2))
    try:
        for cls in (TitleMenu, SetupMenu, PauseMenu, ControlsMenu, KeyboardMenu, MouseMenu,
                    JoystickMenu, GamepadMenu):
            g.menus.push(cls(g))
            g.render(0.0)
            for _ in range(len(g.menus.screens[-1].items)):
                press(g, pygame.K_DOWN)
            press(g, pygame.K_LEFT, pygame.K_RIGHT)
            g.render(0.0)
        # Joystick capture with nothing plugged in just shows a message.
        g.menus.screens[-1].selected = 3
        press(g, pygame.K_RETURN)
        assert g.menus.capture is None and "NO GAMEPAD" in g.menus.message
    finally:
        pygame.quit()


def test_title_to_setup_to_match(isolated_config):
    g = Game(config.load(), seed=3)
    try:
        press(g, pygame.K_RETURN)                          # SINGLE PLAYER
        assert g.menus.screens[-1].title == "SINGLE PLAYER"
        press(g, pygame.K_RIGHT)                           # MODE -> TEAMS
        press(g, pygame.K_DOWN, pygame.K_DOWN, pygame.K_RIGHT)   # BOTS 3 -> 4
        scr = g.menus.screens[-1]
        assert scr.setup.mode == "team" and scr.setup.bots == 4
        for _ in range(10):
            if scr.current().label == "START MATCH":
                break
            press(g, pygame.K_DOWN)
        press(g, pygame.K_RETURN)
        assert g.state == "playing" and not g.menus.open
        teams = sorted(s.team for s in g.world.fighters())
        assert teams == [1, 1, 2, 2, 2]     # player on red; the odd bot joins the other team
        assert json.loads(config.config_path().read_text())["match"]["mode"] == "team"
        g.render(0.0)
    finally:
        pygame.quit()


def test_pilot_name_entry(isolated_config):
    g = Game(config.load(), seed=3)
    try:
        while g.menus.screens[-1].current().label != "PILOT NAME":
            press(g, pygame.K_DOWN)
        press(g, pygame.K_RETURN)
        assert g.menus.capture and g.menus.capture.kind == "text"
        for _ in range(10):
            press(g, pygame.K_BACKSPACE)
        for ch in "ace7":
            g.menus.handle_event(pygame.event.Event(pygame.KEYDOWN, key=ord(ch), mod=0, unicode=ch, scancode=0))
        press(g, pygame.K_RETURN)
        assert g.cfg["player_name"] == "ACE7"
    finally:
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
