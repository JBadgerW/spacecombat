"""Sound effects generated with NumPy at startup (no audio files needed).

If there is no audio device, everything quietly becomes a no-op.
"""
from __future__ import annotations

import numpy as np
import pygame

RATE = 44100


def _env(n: int, attack: float, decay_power: float) -> np.ndarray:
    t = np.linspace(0, 1, n, endpoint=False)
    a = max(1, int(n * attack))
    env = (1 - t) ** decay_power
    env[:a] *= np.linspace(0, 1, a)
    return env


def _noise(n: int, rng, smooth: int = 1) -> np.ndarray:
    x = rng.uniform(-1, 1, n)
    if smooth > 1:
        x = np.convolve(x, np.ones(smooth) / smooth, mode="same") * np.sqrt(smooth)
    return x


def _sweep(f0: float, f1: float, dur: float, shape: str = "square") -> np.ndarray:
    n = int(RATE * dur)
    f = np.geomspace(f0, f1, n)
    phase = np.cumsum(f) / RATE
    if shape == "square":
        return np.sign(np.sin(2 * np.pi * phase)) * 0.6
    if shape == "saw":
        return 2 * (phase % 1.0) - 1
    return np.sin(2 * np.pi * phase)


def make_waves(seed: int = 9) -> dict[str, np.ndarray]:
    """All sounds as float arrays in -1..1 (mono)."""
    rng = np.random.default_rng(seed)
    w = {}
    # Laser: fast falling square sweep with a little noise.
    s = _sweep(1900, 260, 0.16, "square") + _noise(int(RATE * 0.16), rng) * 0.08
    w["laser"] = s * _env(len(s), 0.02, 2.0) * 0.45
    # Hit on someone else: short bright tick.
    s = _sweep(2400, 1600, 0.05, "sine")
    w["hit"] = s * _env(len(s), 0.01, 1.5) * 0.5
    # Your shields taking a hit: crunchy low buzz.
    n = int(RATE * 0.22)
    s = _sweep(180, 90, 0.22, "saw") * 0.6 + _noise(n, rng, 8) * 0.5
    w["shield_hit"] = s * _env(n, 0.005, 1.8) * 0.6
    # Explosion: long rumbling filtered noise with a falling tone underneath.
    n = int(RATE * 1.6)
    s = _noise(n, rng, 40) * 0.9 + _sweep(110, 30, 1.6, "sine") * 0.5
    w["explosion"] = s * _env(n, 0.003, 2.6) * 0.9
    # Respawn: rising arpeggio.
    parts = [_sweep(f, f * 1.01, 0.08, "sine") for f in (440, 554, 659, 880)]
    s = np.concatenate(parts)
    w["respawn"] = s * _env(len(s), 0.02, 0.7) * 0.4
    # Target change: tiny blip.
    s = _sweep(1200, 1250, 0.035, "sine")
    w["blip"] = s * _env(len(s), 0.05, 1.0) * 0.25
    # Missile launch: rising whoosh.
    n = int(RATE * 0.7)
    s = _noise(n, rng, 12) * np.linspace(0.3, 1.0, n) + _sweep(200, 700, 0.7, "saw") * 0.25
    w["launch"] = s * _env(n, 0.05, 1.4) * 0.6
    # Locking: short beep (repeated faster as the lock builds).
    s = _sweep(880, 880, 0.05, "sine")
    w["lock_beep"] = s * _env(len(s), 0.05, 0.5) * 0.35
    # Locked: steady high tone (repeated while the lock holds).
    s = _sweep(1320, 1320, 0.30, "sine")
    w["lock_tone"] = s * _env(len(s), 0.02, 0.15) * 0.25
    # Incoming missile: two-tone warble.
    s = np.concatenate([_sweep(700, 700, 0.12, "square"), _sweep(520, 520, 0.12, "square")])
    w["alarm"] = s * _env(len(s), 0.02, 0.3) * 0.3
    # Power-up: quick bright upward chirp, two notes.
    s = np.concatenate([_sweep(660, 990, 0.07, "square"), _sweep(990, 1760, 0.10, "sine")])
    w["pickup"] = s * _env(len(s), 0.02, 0.9) * 0.4
    # A carrier going up in slow motion: like the explosion, but
    # much longer and deeper.
    n = int(RATE * 4.0)
    s = _noise(n, rng, 90) * 0.9 + _sweep(70, 22, 4.0, "sine") * 0.6
    w["big_explosion"] = s * _env(n, 0.003, 2.2) * 0.9
    return w


class Sounds:
    def __init__(self, volume: float = 0.7):
        self.ok = False
        self.volume = volume
        self.sounds: dict[str, pygame.mixer.Sound] = {}
        try:
            if not pygame.mixer.get_init():
                pygame.mixer.init(RATE, -16, 2, 512)
            pygame.mixer.set_num_channels(32)
            for name, wave in make_waves().items():
                data = (np.clip(wave, -1, 1) * 32000).astype(np.int16)
                self.sounds[name] = pygame.sndarray.make_sound(np.column_stack((data, data)).copy())
            self.ok = True
        except (pygame.error, ValueError) as e:
            print(f"sound disabled: {e}")

    def play(self, name: str, volume: float = 1.0, pan: float = 0.0) -> None:
        """pan: -1 (left) .. +1 (right)."""
        if not self.ok or volume <= 0.01:
            return
        snd = self.sounds.get(name)
        if snd is None:
            return
        ch = snd.play()
        if ch is not None:
            v = volume * self.volume
            ch.set_volume(v * min(1.0, 1 - pan), v * min(1.0, 1 + pan))
