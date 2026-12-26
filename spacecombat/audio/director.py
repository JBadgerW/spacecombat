"""Decides which sounds to play for game events, with distance and stereo pan."""
from __future__ import annotations

import numpy as np

from ..sim.events import (Hit, Impact, Killed, LaserFired, MissileFired, MissileGone, PowerupTaken,
                          Respawned)
from .synth import Sounds


class AudioDirector:
    def __init__(self, sounds: Sounds):
        self.sounds = sounds
        self.master = 1.0
        self._last_target = 0
        self._lock_timer = 0.0
        self._alarm_timer = 0.0
        self._terrain_timer = 0.0

    def _spatial(self, world, listener, pos) -> tuple[float, float]:
        rel = world.arena.delta(listener.pos, np.asarray(pos, float))
        dist = float(np.linalg.norm(rel))
        vol = max(0.0, 1.0 - dist / world.view_range) ** 1.5
        pan = float(np.clip((rel @ listener.R[0]) / max(dist, 1.0), -1, 1)) * 0.7
        return vol, pan

    def _play(self, name: str, volume: float = 1.0, pan: float = 0.0) -> None:
        self.sounds.play(name, volume * self.master, pan)

    def handle(self, events, world, player) -> None:
        """`player` is the listener: the ship the camera is riding."""
        for e in events:
            if isinstance(e, LaserFired):
                if e.ship_id == player.id:
                    self._play("laser", 0.55)
                else:
                    v, p = self._spatial(world, player, e.pos)
                    self._play("laser", 0.4 * v, p)
            elif isinstance(e, Hit):
                if e.target_id == player.id:
                    self._play("shield_hit", 0.9)
                    if e.kind == "crash":
                        self._play("explosion", 0.45)
                elif e.attacker_id == player.id:
                    self._play("hit", 0.6)
            elif isinstance(e, Killed):
                if e.victim_id == player.id:
                    self._play("explosion", 1.0)
                else:
                    v, p = self._spatial(world, player, e.pos)
                    self._play("explosion", max(v, 0.15), p)
            elif isinstance(e, MissileFired):
                if e.ship_id == player.id:
                    self._play("launch", 0.8)
                else:
                    v, p = self._spatial(world, player, e.pos)
                    self._play("launch", 0.5 * v, p)
            elif isinstance(e, MissileGone):
                v, p = self._spatial(world, player, e.pos)
                self._play("hit", 0.4 * v, p)
            elif isinstance(e, Impact):
                v, p = self._spatial(world, player, e.pos)
                self._play("hit", 0.2 * v, p)
            elif isinstance(e, PowerupTaken):
                if e.ship_id == player.id:
                    self._play("pickup", 0.8)
                else:
                    v, p = self._spatial(world, player, e.pos)
                    self._play("pickup", 0.35 * v, p)
            elif isinstance(e, Respawned) and e.ship_id == player.id:
                self._play("respawn", 0.7)
        if player.alive and player.target_id != self._last_target and player.target_id:
            self._play("blip")
        self._last_target = player.target_id

    def explosion(self) -> None:
        self._play("explosion", 1.0)

    def finale_blast(self) -> None:
        """A carrier breaking up in the slow-motion replay."""
        self._play("big_explosion", 1.0)

    def update(self, dt: float, player, pull_up: bool = False) -> None:
        """Repeating cues: lock-on beeps/tone, the incoming-missile alarm and
        the terrain warning (pull_up: the ground or a structure is coming)."""
        self._lock_timer -= dt
        self._alarm_timer -= dt
        self._terrain_timer -= dt
        if not player.alive:
            return
        if pull_up and self._terrain_timer <= 0:
            self._play("blip", 0.9)
            self._terrain_timer = 0.22
        p = player.lock_progress
        if p >= 1.0 and player.missiles > 0:
            if self._lock_timer <= 0:
                self._play("lock_tone", 0.8)
                self._lock_timer = 0.3
        elif p > 0.0:
            if self._lock_timer <= 0:
                self._play("lock_beep", 0.8)
                self._lock_timer = 0.06 + 0.3 * (1.0 - p)
        if player.incoming and self._alarm_timer <= 0:
            self._play("alarm", 1.0)
            self._alarm_timer = 0.3
