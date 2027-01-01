"""Voice on the Forever client: positions go from player to player, the hub only learns the square."""
import asyncio
import math
import random
from dataclasses import replace

import pytest

from eqvoice_client.bridge import forever as bridge
from eqvoice_client.bridge.frame import BridgeResult, make_state
from eqvoice_client.forever import MAX_OPEN, NOWHERE, SQUARE, ForeverPeers, square
from eqvoice_client.peers import PS, PeerConfig, voice_gain
from eqvoice_client.roster import Roster
from forever_scene import ForeverScene
from forever_game import LUAJIT
from scene import pstate, run, until

REACH = 85.0
CURVE = dict(peak_radius=REACH, full_radius=30.0, loud_full_radius=45.0, natural=True)
needs_lua = pytest.mark.skipif(LUAJIT is None, reason="luajit not found")


def me(north=0.0, west=0.0, map=0, facing=0.0):
    return bridge.ForeverState(**{**make_state().__dict__, "map": map, "north": north, "west": west, "facing": facing})


# ------------------------------------------------------------------------------------------------- the square

def test_two_players_who_can_hear_each_other_are_never_two_squares_apart():
    rnd = random.Random(5)
    for _ in range(300):
        a, b = [rnd.uniform(-400, 400), rnd.uniform(-400, 400)], [0.0, 0.0]
        sa = sb = None
        turn = rnd.uniform(0, 2 * math.pi)
        for _ in range(40):                                      # wander about, staying in earshot of each other: 85 yards and the 3 of slack
            a[0] += rnd.uniform(-30, 30)
            a[1] += rnd.uniform(-30, 30)
            turn += rnd.uniform(-1, 1)
            r = rnd.uniform(0, 88)
            b = [a[0] + r * math.cos(turn), a[1] + r * math.sin(turn)]
            sa, sb = square(me(*a), sa), square(me(*b), sb)
            assert abs(sa[1] - sb[1]) <= 1 and abs(sa[2] - sb[2]) <= 1, (a, b, sa, sb)


def test_a_player_on_a_border_stays_in_one_square():
    s = square(me(SQUARE - 1), None)
    assert s == (0, 0, 0)
    for north in (SQUARE + 1, SQUARE - 1, SQUARE + 9):
        s = square(me(north), s)
    assert s == (0, 0, 0)
    assert square(me(SQUARE + 11), s) == (0, 1, 0)
    assert square(me(50, map=1), s) == (1, 0, 0), "another continent"
    assert square(None, s) is None


# ------------------------------------------------------------------------------------------- distance, direction

class Host:
    tx_enabled = True

    def __init__(self):
        self.cmds, self.signals = [], []

    def media(self, cmd):
        self.cmds.append(cmd)

    def signal(self, *a):
        self.signals.append(a)
        return True

    def emit(self, *a, **kw):
        pass

    def last(self, kind, sid):
        return next((c for c in reversed(self.cmds) if c["cmd"] == kind and c["sid"] == sid), None)


class Crowd:
    """One player's ForeverPeers among others who stand still at known places; every connection works."""

    def __init__(self, places: dict, **cfg):
        self.now, self.host = 100.0, Host()
        self.pm = ForeverPeers(self.host, PeerConfig(**{**CURVE, **cfg}), lambda: self.now, rng=random.Random(1))
        self.places, self.roster, self.done = places, Roster(), 0
        self.pm.set_self("A")
        self.pm.on_signalling(True)
        self.roster.add([[n, "b" + n] for n in places])
        for n in places:
            self.pm.on_link("b" + n, True)
        self.pm.me = me()
        self.silent = set()

    def step(self, seconds=0.25):
        for _ in range(round(seconds / 0.25)):
            self.now += 0.25
            self.pm.update_readings({n: self.pm.distance_to("b" + n) for n in self.places if "b" + n in self.pm.linked}, self.roster)
            self.pm.tick()
            for c in self.host.cmds[self.done:]:
                if c["cmd"] == "open":
                    self.pm.on_media(c["sid"], c["ep"], {"type": "state", "ice": "connected", "conn": "connected"})
            self.done = len(self.host.cmds)
            for p in list(self.pm.peers.values()):
                if p.state == PS.CONNECTED and p.name not in self.silent:
                    m, n, w = self.places[p.name]
                    self.pm.on_media(p.sid, p.ep, {"type": "pos", "map": m, "n": n, "w": w})


def test_heard_by_distance_and_only_once_the_distance_is_known():
    r = Crowd({"Near": (0, 12.0, 16.0), "Edge": (0, 0.0, 87.0), "Far": (0, 150.0, 0.0), "Other": (1, 0.0, 0.0)})
    r.silent = {"Near"}
    r.step(3)
    near = r.pm.peers["near"]
    assert near.state == PS.CONNECTED and near.dist == NOWHERE
    g = r.host.last("gain", "bNear")
    assert g["value"] == 0 and not g["gate"] and not g["send"], "not a sound either way before they have said where they are"
    assert next(x for x in r.pm.snapshot() if x["name"] == "Near")["dist"] is None
    r.silent = set()
    r.step(1)
    g = r.host.last("gain", "bNear")
    assert near.dist == 20.0 and g["gate"] and g["send"] and g["dist"] == 20.0 and g["value"] == round(voice_gain(20.0, r.pm.cfg.curve), 3)
    for name in ("Far", "Other"):
        p, g = r.pm.peers[name.lower()], r.host.last("gain", "b" + name)
        assert p.state == PS.CONNECTED and g["value"] == 0 and not g["send"], "%s stays connected, in silence both ways" % name
    assert r.host.last("gain", "bEdge")["send"], "the same margin as in the other game"
    assert (r.pm.nearby_count(), r.pm.heard_count()) == (2, 2)
    # they stop saying where they are: silence, five seconds later
    r.silent = {"Near"}
    r.step(6)
    assert near.dist == NOWHERE and not r.host.last("gain", "bNear")["send"]


def test_direction_from_two_positions():
    r = Crowd({"North": (0, 10.0, 0.0), "West": (0, 0.0, 10.0), "South": (0, -10.0, 0.0), "East": (0, 0.0, -10.0)})
    r.step(3)
    def at(facing):
        return {k: round(v) % 360 for k, v in r.pm.bearings(facing).items()}
    assert at(0.0) == {"north": 0, "west": 270, "south": 180, "east": 90}, "facing north, clockwise from straight ahead"
    assert at(math.pi / 2) == {"north": 90, "west": 0, "south": 270, "east": 180}, "facing west"
    assert r.pm.bearings(None) == {}
    r.pm.me = None
    assert r.pm.bearings(0.0) == {}


@pytest.mark.parametrize("bad", [None, "x", True, float("nan"), float("inf"), [1]])
def test_a_position_that_is_not_one_is_no_position(bad):
    r = Crowd({"Near": (0, 10.0, 0.0)})
    r.step(3)
    p = r.pm.peers["near"]
    r.pm.on_media(p.sid, p.ep, {"type": "pos", "map": 0, "n": bad, "w": 0.0})
    assert r.pm.distance_to(p.sid) == NOWHERE


def test_in_a_crowd_everyone_near_is_found_and_kept():
    rnd = random.Random(3)
    places = {"P%s%s" % (chr(97 + i // 26), chr(97 + i % 26)): (0, rnd.uniform(100, 200), rnd.uniform(-200, 200)) for i in range(70)}
    near = list(places)[-6:]                                    # the last to be introduced are the ones who stand next to you
    for i, n in enumerate(near):
        places[n] = (0, 5.0 + 4 * i, 0.0)
    r = Crowd(places)
    worst = 0
    for _ in range(4 * 150):
        r.step()
        worst = max(worst, sum(p.state in (PS.CONNECTED, PS.CONNECTING) for p in r.pm.peers.values()))
        if all(r.pm.peers[n.lower()].state == PS.CONNECTED for n in near):
            break
    assert worst == MAX_OPEN
    assert all(r.pm.peers[n.lower()].state == PS.CONNECTED for n in near), "found"
    took = r.now - 100
    assert took < 30, took
    opened = len([c for c in r.host.cmds if c["cmd"] == "open"])
    r.step(600)
    assert len([c for c in r.host.cmds if c["cmd"] == "open"]) - opened <= 60 + 60, "after the first round, a few a minute"
    assert all(r.pm.peers[n.lower()].state == PS.CONNECTED and r.pm.peers[n.lower()].dist < 30 for n in near), "and never sent away"
    print("the six nearest of 70 are all connected after %.0f s" % took)


def test_someone_sent_away_is_refused_for_a_while():
    r = Crowd({"Near": (0, 10.0, 0.0)})
    r.step(3)
    p = r.pm.peers["near"]
    r.pm.set_self("z")                                          # now they are the one who calls
    r.pm.on_link("bNear", True)
    r.pm.update_readings({"Near": 10.0}, r.roster)
    p = r.pm.peers["near"]
    r.pm._to_disconnected(p, "making room for someone who may be nearer", r.pm.REST_S)
    r.host.signals.clear()
    r.pm.on_signal("bNear", "offer", 9, {"sdp": "x"})
    assert r.host.signals == [("bNear", "bye", 9, {})] and p.state == PS.DISCONNECTED
    r.now += r.pm.REST_S
    r.pm.on_signal("bNear", "offer", 10, {"sdp": "x"})
    assert p.state == PS.CONNECTING


# ------------------------------------------------------------------- whole clients: the Lua addon, its pixels, the hub, the peers

@needs_lua
def test_two_players_meet_walk_apart_and_enter_a_dungeon(tmp_path):
    async def go():
        async with ForeverScene(tmp_path) as sc:
            a = await sc.add("Alice", 0, 0)
            b = await sc.add("Bobby", 20, 0)
            c = await sc.add("Carol", 250, 0)
            x = await sc.add("Xenia", 5, 5, map=1)
            await until(lambda: pstate(a, "Bobby") == pstate(b, "Alice") == "CONNECTED", 10, "the two connected")
            want = round(voice_gain(20, a.peers.cfg.curve), 3)
            await until(lambda: sc.pages["Alice"].last_gain()["value"] == want and sc.pages["Alice"].last_gain()["send"], 5, "the volume for 20 yards")
            await until(lambda: (sc.pages["Alice"].named("dir") or [{}])[-1].get("az") == 0, 5, "straight ahead: Alice faces north")
            assert pstate(a, "Carol") is None and pstate(a, "Xenia") is None
            assert a.square == (0, 0, 0) and sc.hub.by_sid[a.ident.sid].area == (0, 0, 0)
            assert sc.hub.by_sid[a.ident.sid].reports == {}, "no distance is ever told to the server"
            sent = a.signalling.sent
            sc.world["Alice"].facing = math.pi / 2
            await until(lambda: sc.pages["Alice"].named("dir")[-1]["az"] == 90, 5, "on the right once Alice faces west")
            sc.world["Bobby"].at(100, 0)                         # out of earshot, still in the next square: silent, connected
            await until(lambda: not sc.pages["Alice"].last_gain()["send"], 5, "silence")
            assert pstate(a, "Bobby") == "CONNECTED" and a.signalling.sent - sent <= 1, "and the server heard nothing of it from Alice"
            sc.world["Bobby"].at(400, 0)
            await until(lambda: pstate(a, "Bobby") in (None, "DISCONNECTED"), 10, "closed when two squares away")
            # a dungeon, as a group, far from each other: no position exists, everyone in it is heard at full volume
            sc.world["Alice"].enter("party", "Bobby", "Carol")
            sc.world["Bobby"].enter("party", "Alice", "Carol")
            await until(lambda: pstate(a, "Bobby") == pstate(b, "Alice") == "CONNECTED", 10, "the group is connected")
            await until(lambda: sc.pages["Alice"].last_gain()["value"] == 1.0, 5, "full volume")
            g = sc.pages["Alice"].last_gain()
            assert g["flat"] and g["dist"] is None and g["send"]
            assert pstate(a, "Carol") != "CONNECTED", "Carol is still on the way: she does not name them"
            assert sc.hub.by_sid[a.ident.sid].area is None
            assert x.peers.peers == {}
            sc.world["Alice"].leave(0, 0)
            sc.world["Bobby"].leave(10, 0)
            await until(lambda: sc.pages["Alice"].last_gain()["value"] == round(voice_gain(10, a.peers.cfg.curve), 3), 15, "outside again: distance decides")
            assert not any(c.peers.peers[k].state == PS.CONNECTED for k in c.peers.peers)
    run(go())


@needs_lua
def test_a_game_that_goes_out_of_sight_is_silent_and_off_the_map(tmp_path):
    async def go():
        async with ForeverScene(tmp_path) as sc:
            a = await sc.add("Alice", 0, 0)
            b = await sc.add("Bobby", 20, 0)
            await until(lambda: pstate(a, "Bobby") == pstate(b, "Alice") == "CONNECTED", 10, "connected")
            sc.world["Alice"].hidden = True                      # minimised: no frames
            await until(lambda: not sc.pages["Alice"].last_gain()["send"], 8, "Alice's microphone goes to nobody")
            await until(lambda: sc.hub.by_sid.get(a.ident.sid if a.ident else "") is None or sc.hub.by_sid[a.ident.sid].area is None, 5, "area withdrawn")
            await until(lambda: not sc.pages["Bobby"].last_gain()["send"], 8, "and Bobby's no longer to her")
            sc.world["Alice"].hidden = False
            await until(lambda: sc.pages["Alice"].last_gain()["send"] and sc.pages["Bobby"].last_gain()["send"], 15, "back")
    run(go())


@needs_lua
def test_blocked_players_are_not_told_where_you_are(tmp_path):
    async def go():
        async with ForeverScene(tmp_path) as sc:
            a = await sc.add("Alice", 0, 0)
            await sc.add("Bobby", 20, 0)
            await until(lambda: pstate(a, "Bobby") == "CONNECTED", 10, "connected")
            a.peers.set_blocked("Bobby", True)
            sid = a.peers.peers["bobby"].sid
            await until(lambda: (sc.pages["Alice"].named("pos") or [{}])[-1].get("skip") == [sid], 5, "left out")
            await until(lambda: not sc.pages["Bobby"].last_gain()["send"], 8, "Bobby no longer knows where Alice is")
    run(go())


@needs_lua
def test_an_older_voice_server_is_named_as_the_reason(tmp_path):
    async def go():
        async with ForeverScene(tmp_path) as sc:
            a = await sc.add("Alice", 0, 0)
            await until(lambda: a.signalling.registered, 10, "registered")
            assert "not ready" not in a.status_summary()["text"]
            del a.signalling.limits["area_links"]
            assert "not ready" in a.status_summary()["text"]
            a.signalling.report_area((0, 5, 5))
            await asyncio.sleep(0.5)
            assert sc.hub.by_sid[a.ident.sid].area == (0, 0, 0), "and it is not sent messages it does not know"
    run(go())
