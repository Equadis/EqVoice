"""Battlegrounds and dungeons: everyone who shares one is heard at full volume, wherever they stand, with no direction.

The game side (who is in there with you) is eqvoice-addon/EqVoice/Together.lua, tested in eqvoice-addon/tests/run.lua.
"""
import json
import random
from collections import deque

from eqvoice_client.peers import PS, PeerConfig, PeerManager
from eqvoice_client.roster import Roster
from eqvoice_signalling.hub import Hub
from scene import PhantomConn, Scene, phantoms, pstate, run, until
from test_peers import HIGH, HIGHN, LOW, LOWN, Clock, Rig

BOOSTED = dict(near_gain=2.0, boost_fade_radius=10.0, natural=True, peak_radius=85.0)


class TogetherRig(Rig):
    together = frozenset()

    def feed(self):
        self.m.update_readings(self.readings, self.roster, self.together)


def last_gain(r):
    return r.host.cmds("gain")[-1]


def test_full_volume_is_exactly_one_with_no_distance_and_no_direction():
    r = TogetherRig(**BOOSTED)
    r.together = frozenset({HIGHN})
    r.connect_as_initiator(dist=0.0)
    r.m.update_bearings({HIGHN.lower(): 90.0})
    r.tick(3)
    g = last_gain(r)
    assert g["value"] == 1.0, "not the doubled volume of someone standing at 0 yards"
    assert g["flat"] is True and g["dist"] is None and g["send"] is True and g["gate"] is True
    assert [c["az"] for c in r.host.cmds("dir")] in ([], [None]), "and the voice stays in the middle"
    assert r.host.cmds("open")[0]["flat"] is True


def test_volume_mute_and_block_still_apply():
    r = TogetherRig(**BOOSTED)
    r.together = frozenset({HIGHN})
    r.connect_as_initiator(dist=0.0)
    r.m.set_volume(HIGHN, 0.5)
    assert r.host.cmds("volume")[-1]["value"] == 0.5
    r.m.set_muted(HIGHN, True)
    assert r.host.cmds("peer_mute")[-1]["value"] is True
    r.m.set_blocked(HIGHN, True)
    assert last_gain(r)["send"] is False, "a blocked player in your battleground still hears nothing from you"


def test_distance_decides_again_outside():
    r = TogetherRig(**BOOSTED)
    r.together = frozenset({HIGHN})
    r.connect_as_initiator(dist=0.0)
    r.together = frozenset()
    r.see(**{HIGHN: 40.0})
    r.tick(1)
    g = last_gain(r)
    assert g["flat"] is False and g["dist"] == 40.0 and 0.1 < g["value"] < 0.2
    r.m.update_bearings({HIGHN.lower(): 90.0})
    assert r.host.cmds("dir")[-1]["az"] == 90.0
    r.together = frozenset({HIGHN})
    r.see(**{HIGHN: 0.0})
    r.tick(1)
    assert last_gain(r)["flat"] is True and last_gain(r)["value"] == 1.0


def test_a_missed_report_does_not_dip_the_volume():
    r = TogetherRig(**BOOSTED)
    r.together = frozenset({HIGHN})
    r.connect_as_initiator(dist=0.0)
    n = len(r.host.cmds("gain"))
    r.lose(HIGHN)
    r.tick(1.0)
    assert len(r.host.cmds("gain")) == n and r.state(HIGHN) == PS.CONNECTED


def test_your_battleground_does_not_take_the_slots_of_the_world():
    r = TogetherRig(max_peers=1)
    r.together = frozenset({HIGHN})
    r.connect_as_initiator(dist=0.0)
    r.connect_as_answerer(dist=5.0)
    assert r.state(LOWN) == PS.CONNECTED and r.state(HIGHN) == PS.CONNECTED


def test_a_whole_battleground_hears_each_other_and_nobody_outside(tmp_path):
    names = ["Ann", "Bobby", "Cyrus", "Dina", "Edda"]

    async def go():
        async with Scene(tmp_path) as sc:
            apps = {n: await sc.add(n) for n in names + ["Outsider"]}                       # 300 yards from one to the next
            await until(lambda: sc.hub.stats()["sessions"] == 6, 20, "everyone online")
            sc.world.enter(*names)
            await until(lambda: all(pstate(apps[a], b) == "CONNECTED" for a in names for b in names if a != b), 40, "the whole battleground")
            for n in names:
                await until(lambda: len({c["sid"] for c in sc.pages[n].named("gain") if c["value"] == 1.0 and c["flat"] and c["send"]}) == 4,
                            5, "%s hears all four at full volume" % n)
            assert pstate(apps["Ann"], "Outsider") is None and pstate(apps["Outsider"], "Ann") is None
            assert apps["Ann"].build_state()["peers"][0]["together"] is True
            # Edda leaves: nobody hears her, and the others are undisturbed
            opens = len(sc.pages["Ann"].named("open"))
            sc.world.leave("Edda")
            await until(lambda: all(pstate(apps[n], "Edda") != "CONNECTED" for n in names[:4]), 15, "Edda faded out")
            await until(lambda: pstate(apps["Edda"], "Ann") != "CONNECTED", 5, "and for her too")
            assert all(pstate(apps[a], b) == "CONNECTED" for a in names[:4] for b in names[:4] if a != b)
            assert len(sc.pages["Ann"].named("open")) == opens
    run(go(), 120)


# ------------------------------------------------------------ 40 against 40

class Player:
    """A PeerManager on a real hub session, its signals paced like SignallingClient._drain, its page answering like WebRTC."""

    CANDIDATES = 6

    everyone: dict = {}                    # sid -> Player

    def __init__(self, hub, conn, clock, sid, name, seed):
        self.hub, self.conn, self.clock, self.sid, self.name = hub, conn, clock, sid, name
        self.roster, self.out, self.tokens = Roster(), deque(), 60.0
        self.m = PeerManager(self, PeerConfig(peak_radius=85.0), clock=clock, rng=random.Random(seed))
        self.m.set_self(sid)

    def signal(self, to, kind, ep, data):
        assert len(self.out) < 500, "the client's queue holds 500 messages"
        self.out.append({"t": kind, "to": to, "ep": ep, "data": data})
        return True

    def emit(self, *a, **k):
        pass

    def media(self, c):
        if c["cmd"] == "open" and c["initiator"]:
            self._describe(c, "offer")
        elif c["cmd"] == "remote":
            if c["type"] == "offer":
                self._describe(c, "answer")
            else:                                                # the answer has arrived: both ends connect
                up = {"type": "state", "ice": "connected", "conn": "connected"}
                self.m.on_media(c["sid"], c["ep"], up)
                self.everyone[c["sid"]].m.on_media(self.sid, c["ep"], up)

    def _describe(self, c, kind):
        self.m.on_media(c["sid"], c["ep"], {"type": "description", "sdp_type": kind, "sdp": "x" * 900})
        for i in range(self.CANDIDATES):
            self.m.on_media(c["sid"], c["ep"], {"type": "candidate", "candidate": {"candidate": "c%d" % i}})

    def step(self, dt):
        self.tokens = min(60.0, self.tokens + 40.0 * dt)
        while self.out and self.tokens >= 1:
            self.tokens -= 1
            self.hub.handle(self.conn, json.dumps(self.out.popleft()))
        inbox, self.conn.out = self.conn.out, []
        for d in inbox:
            if d["t"] == "peer_available":
                self.m.on_link(d["sid"], True, d["distance"])
            elif d["t"] == "peer_out_of_range":
                self.m.on_link(d["sid"], False)
            elif d["t"] in ("offer", "answer", "ice", "bye"):
                self.m.on_signal(d["from"], d["t"], d["ep"], d["data"])
            elif d["t"] == "error":
                assert d["code"] == "not_linked", d


def test_forty_against_forty_all_connect_within_every_limit():
    size = 80
    clock = Clock()
    hub = Hub(clock=clock, wall_clock=clock)
    conns = phantoms(hub, size)
    sessions = [hub.states[id(c)] for c in conns]
    everyone = [[s.character, s.sid] for s in sessions]
    players = []
    for i, (c, s) in enumerate(zip(conns, sessions)):
        p = Player(hub, c, clock, s.sid, s.character, i)
        p.roster.sync(everyone)
        p.m.on_signalling(True)
        p.names = {n for n, _ in everyone if n != s.character}
        players.append(p)
    Player.everyone = {p.sid: p for p in players}
    done = None
    for tick in range(4 * 60):
        for p in players:
            if tick % 16 == 0:                                     # the client repeats an unchanged report every 4 s
                hub.handle(p.conn, json.dumps({"t": "proximity", "peers": [[n, 0.0, 0] for n in sorted(p.names)]}))
            p.m.update_readings({n: 0.0 for n in p.names}, p.roster, p.names)
            p.m.tick()
            opening = sum(1 for q in p.m.peers.values() if q.state == PS.CONNECTING and q.initiator)
            assert opening <= p.m.cfg.together_opens
            p.step(0.25)
        hub.tick()
        clock.advance(0.25)
        if all(p.m.aggregate()["connected"] == size - 1 for p in players):
            done = tick * 0.25
            break
    assert done is not None, "not connected after a minute: %r" % sorted(p.m.aggregate()["connected"] for p in players)
    assert hub.counters["rate_limited"] == 0 and len(hub.states) == size, "nobody tripped a limit or was disconnected"
    assert hub.stats()["links"] == size * (size - 1) // 2
    print("\n%d players: everyone hears everyone after %.1f s; %d signalling messages" % (size, done, hub.counters["signals"]))
