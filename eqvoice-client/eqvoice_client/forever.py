"""EqVoice for the "WoW: Forever" client, where the game cannot say how far away anyone else is, only where you are yourself.

    your game (addon) --pixels--> ForeverSource --> where you are and which way you face
                                      |                         |
                     the 110-yard square you are in             | your exact position, over the voice connection's data channel
                                      v                         v
                                     hub  --introduces-->  the players in your square and the eight around it, connected peer to peer
                                                                |
                                          their position and yours --> distance and direction --> PeerManager, as in the other game

The hub learns the square, when it changes, and nothing finer. In a battleground or a group instance there are no positions: the addon names who
shares it, and those are linked and heard exactly as in the 1.12 game ("together").

You are connected to everyone the hub introduces, heard or not, because only the connection says how far away they are; to more than
``MAX_OPEN`` of them in turns.
"""
from __future__ import annotations

import math
from typing import Optional

from .app import App
from .bridge.forever import ForeverSource, ForeverState
from .peers import PS, Peer, PeerManager

SQUARE = 110.0                 # yards. Wider than a voice carries (85, and 3 before it is dropped) by twice the slack, so that two players who can
SLACK = 10.0                   # hear each other are never two squares apart. The slack keeps a player on a border from being sent back and forth
MAX_OPEN = 16                  # connections to players in the open world
NOWHERE = 999.0                # the distance to someone who has not said where they are (or is on another map)


def square(st: Optional[ForeverState], was: Optional[tuple]) -> Optional[tuple]:
    """(map, x, y) of the square a player is in, staying with ``was`` until they are well out of it."""
    if st is None or st.map is None:
        return None
    if was is not None and was[0] == st.map and all(-SLACK <= v - i * SQUARE <= SQUARE + SLACK for v, i in zip((st.north, st.west), was[1:])):
        return was
    return (st.map, math.floor(st.north / SQUARE), math.floor(st.west / SQUARE))


class ForeverPeers(PeerManager):
    SAID_S = 5.0                # a position older than this is no longer where they are (they repeat it every second)
    PROBE_S = 3.0               # a new connection gets this long to say a position before it may have to make room
    FAINT = 40.0                # yards: someone you can hear makes room only from here on, and one at most every FAINT_S
    FAINT_S = 10.0
    REST_S = 45.0               # who made room is left alone for so long
    SWAPS, SWAPS_PER_S = 60.0, 0.1       # a new crowd is gone through at once, then slowly: every connection is a dozen messages to the hub

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.cfg.max_peers = max(self.cfg.max_peers, MAX_OPEN)
        self.me: Optional[ForeverState] = None                 # your own position, while it is known
        self.said: dict = {}                                   # sid -> (map, north, west, when)
        self.swaps, self.swaps_t = self.SWAPS, self.clock()
        self.faint_at = -100.0

    # ------------------------------------------------------------ where they are

    def on_media(self, sid: str, ep: int, evt: dict) -> None:
        if evt.get("type") != "pos":
            return super().on_media(sid, ep, evt)
        key = self.by_sid.get(sid)
        if key is None or self.peers[key].ep != ep:
            return
        at = (evt.get("map"), evt.get("n"), evt.get("w"))
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in at):
            self.said[sid] = (*at, self.clock())
        else:
            self.said.pop(sid, None)

    def _offset(self, sid: str) -> Optional[tuple]:
        """(yards north, yards west) from you to them, if both positions are known."""
        s, me = self.said.get(sid), self.me
        if s is None or me is None or s[0] != me.map or self.clock() - s[3] > self.SAID_S:
            return None
        return s[1] - me.north, s[2] - me.west

    def distance_to(self, sid: str) -> float:
        d = self._offset(sid)
        return NOWHERE if d is None else min(NOWHERE, math.hypot(*d))

    def bearings(self, facing: Optional[float]) -> dict:
        """lower-case name -> degrees from straight ahead, clockwise. (Angles on the map, and ``facing``, run counter-clockwise from north.)"""
        out = {}
        for key, p in self.peers.items():
            d = self._offset(p.sid) if facing is not None else None
            if d is not None:
                out[key] = math.degrees(math.remainder(facing - math.atan2(d[1], d[0]), 2 * math.pi))
        return out

    # ------------------------------------------------------- connected is not heard

    def _audible(self, p: Peer) -> bool:
        return p.flat or super()._in_reach(p)

    def _in_reach(self, p: Peer) -> bool:
        return p.dist is not None                              # worth a connection: the hub introduced them

    def _presence(self, p: Peer, dist: Optional[float], now: float) -> None:
        super()._presence(p, None if dist is None else 0.0, now)
        p.dist = dist

    def _send_gain(self, p: Peer, value: float, ms: int, gate: bool = True) -> None:
        super()._send_gain(p, value, ms, gate and self._audible(p))         # your voice is not sent to someone who could not hear it either

    def heard_count(self) -> int:
        return sum(1 for p in self.peers.values() if p.state == PS.CONNECTED and self._audible(p))

    def nearby_count(self) -> int:
        return sum(1 for p in self.peers.values() if p.inside and self._audible(p))

    def snapshot(self) -> list:
        rows = super().snapshot()
        for r in rows:
            if r["dist"] == NOWHERE:
                r["dist"] = None
        return rows

    # ---------------------------------------------------------------- taking turns

    def tick(self) -> None:
        super().tick()
        self.said = {sid: s for sid, s in self.said.items() if sid in self.by_sid}
        now = self.clock()
        self.swaps, self.swaps_t = min(self.SWAPS, self.swaps + (now - self.swaps_t) * self.SWAPS_PER_S), now
        self._make_room(now, sum(p.capped and not p.flat and p.state == PS.NEARBY_PENDING for p in self.peers.values()))

    def _turn(self, p: Peer):
        return super()._turn(p), p.open_t                      # of those nobody knows the distance to, the one that has waited longest

    def _make_room(self, now: float, waiting: int) -> None:
        """Players the hub introduced are waiting, and may be standing next to you: the farthest ones give up their places. Those you cannot
        hear anyway first; then, one at a time, those you hardly hear."""
        open_ = [p for p in self.peers.values() if p.state == PS.CONNECTED and not p.flat and (p.dist != NOWHERE or now - p.since >= self.PROBE_S)]
        for p in sorted(open_, key=lambda q: -(q.dist or 0.0))[:waiting]:
            if self.swaps < 1 or not p.dist:
                return
            if self._audible(p):
                if p.dist < self.FAINT or now - self.faint_at < self.FAINT_S:
                    return
                self.faint_at = now
            self.swaps -= 1
            self._to_disconnected(p, "making room for someone who may be nearer", self.REST_S)

    def _on_offer(self, p: Optional[Peer], frm: str, ep: int, data: dict) -> None:
        if p is not None and p.state == PS.DISCONNECTED and p.cooldown_until - self.clock() > self.cfg.short_cooldown_s:
            self.host.signal(frm, "bye", ep, {})
            return
        super()._on_offer(p, frm, ep, data)


class ForeverApp(App):
    peer_manager = ForeverPeers
    game_panel = False
    SAY_EVERY_S = 1.0

    def __init__(self, cfg, source: Optional[ForeverSource] = None, *, game_pid: int = 0, **kw):
        super().__init__(cfg, source or ForeverSource(cfg.bridge, game_pid), **kw)
        self.square: Optional[tuple] = None
        self._said: tuple = (None, -100.0)

    def inbox_target(self) -> None:
        return None                                             # this game reads nothing

    def _readings(self, view) -> dict:
        out = super()._readings(view)                           # who shares your battleground or dungeon, by name
        st = view.state if self.gate[0] else None
        self.peers.me = st if st is not None and st.map is not None else None
        if self.peers.me is not None:
            for sid in self.peers.linked:
                name = self.roster.name_of(sid)
                if name and name not in out:
                    out[name] = self.peers.distance_to(sid)
        return out

    def _report(self) -> None:
        self.signalling.report_proximity([(n, 0.0) for n in self.readings if n in self.together])
        self.square = square(self.peers.me, self.square)
        self.signalling.report_area(self.square)
        self._say_position()

    def _say_position(self) -> None:
        """Tell the players you are connected to where you are, four times a second while you move. Not the ones you blocked."""
        me, now = self.peers.me, self.clock()
        at = None if me is None else (me.map, me.north, me.west)
        if at == self._said[0] and (at is None or now - self._said[1] < self.SAY_EVERY_S):
            return
        self._said = (at, now)
        blocked = [p.sid for p in self.peers.peers.values() if self.peers.is_blocked(p.name)]
        self.media({"cmd": "pos", "at": None if at is None else dict(zip(("map", "n", "w"), at)), "skip": blocked})

    def _poll_direction(self) -> None:
        me = self.peers.me
        self.peers.update_bearings(self.peers.bearings(me.facing if me is not None else None))

    def status_summary(self, view=None) -> dict:
        s = super().status_summary(view)
        if self.signalling.registered and "area_links" not in self.signalling.limits:
            return {"level": "warn", "text": "The voice server is not ready for WoW: Forever yet. Only your battleground and dungeon groups can hear you.",
                    "more": [s["text"]] + s["more"]}
        return s

    def bridge_hint(self, view, src: dict) -> str:
        if view.status == "lost":
            return "The game has been out of sight for too long, so voice is off. EqVoice reads the strip at the top of the game's window: keep it visible."
        if view.status == "stale":
            return "The game has been out of sight for %.0f s (minimised or covered?)." % view.age
        if src.get("window") in ("not found", "minimised"):
            return "The game window is %s. EqVoice can only hear from the game while it is on the screen." % src["window"]
        if view.status == "none":
            return "Log in to a character. If EqVoice stays here, tick EqVoice under AddOns on the character screen."
        return ""
