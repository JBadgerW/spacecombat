import json

import pygame

from spacecombat import config
from spacecombat.__main__ import Game


def key(k):
    return pygame.event.Event(pygame.KEYDOWN, key=k, mod=0, unicode="", scancode=0)


def press(g, *keys):
    for k in keys:
        g.menus.handle_event(key(k))


def test_rebind_key_through_menus_and_save(isolated_config):
    g = Game(config.load(), drones=0, seed=1)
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
    g = Game(config.load(), drones=2, seed=1)
    try:
        for cls in (PauseMenu, ControlsMenu, KeyboardMenu, MouseMenu, JoystickMenu, GamepadMenu):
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
