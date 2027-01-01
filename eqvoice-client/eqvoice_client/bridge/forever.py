"""The bridge from the "WoW: Forever" client: frame BF3, read off the screen.

An addon there can be told nothing from outside, so this is one way only, and there is no roster for the addon to look up. It says where the
player is and which way they face, or who shares their battleground or group instance. The Lua side is eqvoice-addon/EqVoiceForever/Frame.lua,
where the layout is documented; protocol/forever_vectors.json pins the two together.
"""
from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, replace
from typing import Callable, Optional

from .frame import (FLAG_ENABLED, FLAG_LOOKUPS, FLAG_OPTICAL, FLAG_ROSTER, R_PLAYER, R_TOGETHER, REALM_MAX, BridgeResult, BridgeState, FrameError,
                    open_frame)
from .optical import OpticalSource, window_of_process

VERSION = 3
POSITION, FACING, INSTANCE = 1, 2, 4
REALM_PREFIX = "Forever."          # the hub keeps realms apart, so the two games' players never meet, whatever their servers are called


@dataclass(frozen=True)
class ForeverState(BridgeState):
    """A BF3 frame in the shape the rest of the client knows, plus what only this game tells. ``results`` are the players of your battleground or
    instance, at 0 yards."""
    map: Optional[int] = None                # None: the position is not known (and always in an instance)
    north: float = 0.0
    west: float = 0.0
    facing: Optional[float] = None           # radians, counter-clockwise from north
    instance: bool = False


def hub_realm(realm: str) -> str:
    return (REALM_PREFIX + re.sub(r"[^A-Za-z0-9 '.\-]", "", realm))[:REALM_MAX]


def decode_bytes(data: bytes) -> ForeverState:
    p = open_frame(data, VERSION)
    try:
        flags, pos, texts = p[0], 17, []
        for _ in range(2):
            texts.append(p[pos + 1: pos + 1 + p[pos]].decode("utf-8", "replace"))
            pos += 1 + p[pos]
        count, pos = p[pos], pos + 1
        for _ in range(count):
            if pos + 1 + p[pos] > len(p):
                raise FrameError("payload")
            texts.append(p[pos + 1: pos + 1 + p[pos]].decode("utf-8", "replace"))
            pos += 1 + p[pos]
    except IndexError:
        raise FrameError("payload") from None
    return ForeverState(
        counter=int.from_bytes(data[1:3], "big"), flags=FLAG_ENABLED | FLAG_OPTICAL | FLAG_ROSTER | FLAG_LOOKUPS, login_id=int.from_bytes(p[1:5], "big"),
        wall=0, ack=0, roster_size=0, checked=0, loaded=0, misses=0, interval_ms=0, cost=0, character=texts[0], realm=hub_realm(texts[1]),
        results=tuple(BridgeResult(n, 0.0, R_PLAYER | R_TOGETHER) for n in texts[2:]),
        map=int.from_bytes(p[5:7], "big") if flags & POSITION else None,
        north=int.from_bytes(p[7:11], "big", signed=True) / 10.0, west=int.from_bytes(p[11:15], "big", signed=True) / 10.0,
        facing=int.from_bytes(p[15:17], "big") * 2.0 * math.pi / 65536.0 if flags & FACING else None,
        instance=bool(flags & INSTANCE))


class Companions:
    """Puts a long list of names together again: the addon shows it a part at a time. A name counts for ``KEEP_S`` after it was last shown,
    which is several times round the longest list."""

    KEEP_S = 10.0

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.seen: dict = {}                 # name -> when
        self.login = 0

    def gather(self, st: ForeverState) -> ForeverState:
        now = self.clock()
        if not st.instance or st.login_id != self.login:
            self.seen, self.login = {}, st.login_id
        self.seen.update((r.name, now) for r in st.results)
        self.seen = {n: t for n, t in self.seen.items() if now - t <= self.KEEP_S}
        return replace(st, results=tuple(BridgeResult(n, 0.0, R_PLAYER | R_TOGETHER) for n in self.seen))


class ForeverSource(OpticalSource):
    frame = {"decode": decode_bytes, "version": VERSION}

    def __init__(self, cfg_bridge, pid: int = 0):
        super().__init__(cfg_bridge)
        self.pid = pid
        self.region = (512, 128)             # the strip is 24 pixels in and 128 by 40
        self.companions = Companions()

    def find(self) -> Optional[int]:
        return window_of_process(self.pid)

    def capture_once(self) -> Optional[BridgeState]:
        st = super().capture_once()
        return None if st is None else self.companions.gather(st)
