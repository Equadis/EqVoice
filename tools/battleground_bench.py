"""What a full battleground costs one player: one real media engine holding N voice connections at once (40 against 40 is 79).

    python tools/battleground_bench.py [--peers 20,39,79] [--window 15] [--talkers 3]

Two headless engines, one on each end of all N connections. For every N it prints how long all N took to set up, and then, with nobody
talking, with the player talking, and with ``--talkers`` of the others talking at once, the engine's processor use and the traffic both ways.
The traffic is counted from the page's own byte and packet counters, with 62 bytes of headers (IPv4, UDP, SRTP) added to every packet for
the line. The engine's fake microphone beeps once a second. For the cost of real speech give it a recording, as a WAV file named in the
environment variable EQVOICE_FAKE_AUDIO_FILE.
Nothing here goes to the internet.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in ("eqvoice-client/tests", "eqvoice-client", "eqvoice-signalling"):
    sys.path.insert(0, str(ROOT / p))

from scene import Scene, until  # noqa: E402
from eqvoice_client.peers import PeerConfig  # noqa: E402

CFG = {"ice_servers": [], "audio": {"mode": "ptt", "processing": False}}


class End:
    """One engine's side of all the connections."""

    def __init__(self, app):
        self.app, self.up, self.stats, self.other = app, set(), {}, None
        app.peers.on_media = self.on_media
        app.peers.tick = lambda: None

    def on_media(self, sid, ep, evt):
        t = evt.get("type")
        if t == "description":
            self.other.app.media({"cmd": "remote", "sid": sid, "ep": ep, "type": evt["sdp_type"], "sdp": evt["sdp"]})
        elif t == "candidate":
            self.other.app.media({"cmd": "candidate", "sid": sid, "ep": ep, "candidate": evt["candidate"]})
        elif t == "state" and evt.get("conn") == "connected":
            self.up.add(sid)
        elif t == "stats":
            self.stats[sid] = evt

    def open(self, sid, initiator):
        self.app.media({"cmd": "open", "sid": sid, "ep": 1, "initiator": initiator, "ice": [], "mute": False, "flat": True})

    def gain(self, sid, send):
        self.app.media({"cmd": "gain", "sid": sid, "ep": 1, "value": 1.0, "ms": 300, "gate": True, "flat": True, "dist": None, "send": send})

    def talk(self, on):
        self.app.ptt.virtual = on
        self.app.ptt.sample()

    def total(self, key):
        return sum(float(s.get(key) or 0) for s in self.stats.values())


async def measure(me: End, others: End, n: int, window: float, talkers: int) -> None:
    sids = ["peer%018d" % i for i in range(n)]
    at_once = PeerConfig().together_opens
    t0 = time.monotonic()
    for i, sid in enumerate(sids):
        await until(lambda: i - len(me.up) < at_once, 60, "a free slot")
        others.open(sid, False)
        me.open(sid, True)
    await until(lambda: len(me.up) == n and len(others.up) == n, 60, "%d connections (%d up)" % (n, len(me.up)))
    setup = time.monotonic() - t0
    for i, sid in enumerate(sids):
        me.gain(sid, True)
        others.gain(sid, i < talkers)
    for name, mine, theirs in (("nobody talks", False, False), ("you talk", True, False), ("%d others talk" % talkers, False, True)):
        me.talk(mine)
        others.talk(theirs)
        await asyncio.sleep(3)
        me.app.read_resources()
        tx, rx, sent, got, t = me.total("tx"), me.total("rx"), others.total("pr"), me.total("pr"), time.monotonic()
        await asyncio.sleep(window)
        dt = time.monotonic() - t
        res = me.app.read_resources()["engine"]
        up, down = (me.total("tx") - tx) * 8 / dt / 1000, (me.total("rx") - rx) * 8 / dt / 1000
        pps_up, pps_down = (others.total("pr") - sent) / dt, (me.total("pr") - got) / dt
        line_up, line_down = up + pps_up * 62 * 8 / 1000, down + pps_down * 62 * 8 / 1000
        print("%3d peers  %-16s engine %5.0f %% of one core, %4.0f MB   voice up %6.0f down %5.0f kbit/s   on the line about %5.2f up %5.2f down Mbit/s   %4.0f packets/s up   page %s Hz"
              % (n, name, res["cpu_pct"] or 0, res["private_mb"], up, down, line_up / 1000, line_down / 1000, pps_up, me.app.mic.get("hz")), flush=True)
    print("%3d peers  all connected in %.1f s" % (n, setup), flush=True)
    for end in (me, others):
        end.talk(False)
        for sid in sids:
            end.app.media({"cmd": "close", "sid": sid, "ep": 1})
        end.up.clear()
        end.stats.clear()
    await asyncio.sleep(2)


async def main(a) -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        async with Scene(Path(tmp), ice_servers=[]) as sc:
            ends = []
            for i, name in enumerate(("Ann", "Bobby")):
                app = await sc.add(name, at=(i * 2000, 0), real_browser=True, cfg=CFG)
                ends.append(End(app))
            ends[0].other, ends[1].other = ends[1], ends[0]
            await until(lambda: all(e.app.mic.get("state") == "ok" for e in ends), 60, "both microphones")
            for n in a.peers:
                await measure(ends[0], ends[1], n, a.window, a.talkers)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--peers", type=lambda s: [int(x) for x in s.split(",")], default=[20, 39, 79])
    ap.add_argument("--window", type=float, default=15.0)
    ap.add_argument("--talkers", type=int, default=3)
    asyncio.run(main(ap.parse_args()))
