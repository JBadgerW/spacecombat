"""Finding games on the LAN.

Hosts listen on DISCOVERY_PORT. A player looking for games broadcasts a
DISCOVER packet there (and also sends one to 127.0.0.1, so a game hosted on
the same computer shows up); every host answers with its name, port and
player count.
"""
from __future__ import annotations

import socket
import time

from . import protocol as P


def _udp(bind_port: int = 0, broadcast: bool = False) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    if broadcast:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.bind(("", bind_port))
    s.setblocking(False)
    return s


class DiscoveryResponder:
    """Host side: answer "who's hosting?" broadcasts."""

    def __init__(self, info_fn, port: int = P.DISCOVERY_PORT):
        self.info_fn = info_fn                # () -> dict describing the game
        self.error = ""
        try:
            self.sock = _udp(port)
        except OSError as e:                  # e.g. another host on this machine
            self.sock = None
            self.error = f"LAN discovery unavailable ({e.strerror or e})"

    def poll(self) -> None:
        if self.sock is None:
            return
        while True:
            try:
                data, addr = self.sock.recvfrom(2048)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                return
            try:
                kind, _ = P.decode(data)
            except P.ProtocolError:
                continue
            if kind == P.DISCOVER:
                try:
                    self.sock.sendto(P.encode(P.DISCOVER_REPLY, self.info_fn()), addr)
                except OSError:
                    pass

    def close(self) -> None:
        if self.sock is not None:
            self.sock.close()
            self.sock = None


class LanScanner:
    """Client side: broadcast for games and collect the answers."""

    EXPIRE = 4.0

    def __init__(self, port: int = P.DISCOVERY_PORT):
        self.port = port
        self.found: dict[tuple, dict] = {}     # (host ip, game port) -> info (+ "seen")
        self.sock = _udp(0, broadcast=True)

    def scan(self) -> None:
        pkt = P.encode(P.DISCOVER, {})
        for target in ("<broadcast>", "127.0.0.1"):
            try:
                self.sock.sendto(pkt, (target, self.port))
            except OSError:
                pass

    def poll(self) -> bool:
        """Collect replies. Returns True if the list changed."""
        changed = False
        now = time.monotonic()
        while True:
            try:
                data, addr = self.sock.recvfrom(4096)
            except (BlockingIOError, InterruptedError, OSError):
                break
            try:
                kind, info = P.decode(data)
            except P.ProtocolError:
                continue
            if kind != P.DISCOVER_REPLY:
                continue
            key = (addr[0], int(info.get("port", P.GAME_PORT)))
            changed |= key not in self.found
            info["seen"] = now
            self.found[key] = info
        for key in [k for k, v in self.found.items() if now - v["seen"] > self.EXPIRE]:
            del self.found[key]
            changed = True
        return changed

    def games(self) -> list[tuple[tuple, dict]]:
        return sorted(self.found.items(), key=lambda kv: (kv[1].get("name", ""), kv[0]))

    def close(self) -> None:
        self.sock.close()
