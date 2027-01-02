"""The HUD styles a player can pick in Options. They all show the same things and
share their messages, so you can switch at any time. Only the one in use is drawn."""
from __future__ import annotations

from .deck import DeckHud
from .eagle import EagleHud
from .halo import HaloHud
from .hud import Hud
from .visor import VisorHud

STYLES = {"visor": VisorHud, "eagle": EagleHud, "halo": HaloHud, "deck": DeckHud, "classic": Hud}
HINTS = {
    "visor": "A framed gunsight with everything around it",
    "eagle": "A fighter jet's gunsight: speed, range and heading on moving tapes",
    "halo": "Everything circles the crosshair, with an outer ring that points at enemies you can't see",
    "deck": "A full cockpit: warning lights, your ship and your target on a wide dashboard",
    "classic": "The original: bars beside the crosshair and a small console",
}


def make_hud(style: str, old: Hud | None = None) -> Hud:
    """The HUD for a style. Messages on the old one carry over."""
    cls = STYLES.get(style, Hud)
    if type(old) is cls:
        return old
    new = cls()
    if old is not None:
        for name in ("clock", "carrier_alert", "toasts", "feed", "damage_flash", "hit_confirm", "killed_by", "leaving"):
            setattr(new, name, getattr(old, name))
    return new
