"""Decides which sounds to play for game events, with distance and stereo pan."""
from __future__ import annotations

import numpy as np

from ..sim.events import Hit, Killed, LaserFired, Respawned
from .synth import Sounds


class AudioDirector:
    def __init__(self, sounds: Sounds):
        self.sounds = sounds
        self._last_target = 0

    def _spatial(self, world, listener, pos) -> tuple[float, float]:
        rel = world.arena.delta(listener.pos, np.asarray(pos, float))
        dist = float(np.linalg.norm(rel))
        vol = max(0.0, 1.0 - dist / world.view_range) ** 1.5
        pan = float(np.clip((rel @ listener.R[0]) / max(dist, 1.0), -1, 1)) * 0.7
        return vol, pan

    def handle(self, events, world, player) -> None:
        for e in events:
            if isinstance(e, LaserFired):
                if e.ship_id == player.id:
                    self.sounds.play("laser", 0.55)
                else:
                    v, p = self._spatial(world, player, e.pos)
                    self.sounds.play("laser", 0.4 * v, p)
            elif isinstance(e, Hit):
                if e.target_id == player.id:
                    self.sounds.play("shield_hit", 0.9)
                elif e.attacker_id == player.id:
                    self.sounds.play("hit", 0.6)
            elif isinstance(e, Killed):
                if e.victim_id == player.id:
                    self.sounds.play("explosion", 1.0)
                else:
                    v, p = self._spatial(world, player, e.pos)
                    self.sounds.play("explosion", max(v, 0.15), p)
            elif isinstance(e, Respawned) and e.ship_id == player.id:
                self.sounds.play("respawn", 0.7)
        if player.alive and player.target_id != self._last_target and player.target_id:
            self.sounds.play("blip")
        self._last_target = player.target_id
