"""The Forever client's bridge: the addon's own frames (vectors, and the addon itself running under luajit) read by the client's decoder."""
import json
import math
import sys
import time
from pathlib import Path

import pytest

from eqvoice_client.bridge import forever, frame, optical
from eqvoice_client.bridge.forever import Companions, ForeverSource, decode_bytes, hub_realm
from eqvoice_client.config import Config
from forever_game import LUAJIT, ForeverGame
from helpers import render, sample_state

ROOT = Path(__file__).resolve().parents[2]
VECTORS = json.loads((ROOT / "protocol" / "forever_vectors.json").read_text(encoding="utf-8"))["vectors"]
needs_lua = pytest.mark.skipif(LUAJIT is None, reason="luajit not found")


@pytest.mark.parametrize("v", VECTORS, ids=[v["name"] for v in VECTORS])
def test_every_frame_the_addon_makes_is_read_back(v):
    data = bytes.fromhex(v["bytes_hex"])
    assert frame.cells_to_bytes(v["cells"]) == data
    st = decode_bytes(data)
    assert (st.counter, st.login_id, st.realm) == (v["counter"], v["loginId"], "Forever.Y'Shaarj")
    assert st.character == bytes.fromhex(v["character_hex"]).decode("utf-8")
    if v["flags"] & 1:
        assert st.map == v["map"]
        assert abs(st.north - v["north"]) <= 0.051 and abs(st.west - v["west"]) <= 0.051
    else:
        assert st.map is None
    assert st.facing is None if not v["flags"] & 2 else abs(math.remainder(st.facing - v["facing"], 2 * math.pi)) < 1e-4
    assert st.instance == bool(v["flags"] & 4)
    names = [bytes.fromhex(n).decode("utf-8") for n in v["names_hex"]]
    shown = [r.name for r in st.results]
    assert shown == [names[(v["first"] - 1 + i) % len(names)] for i in range(len(shown))]
    assert (len(shown) == len(names)) == (v["next"] == 1)


def test_the_two_games_frames_are_not_taken_for_each_other():
    with pytest.raises(frame.FrameError) as e:
        decode_bytes(frame.encode_state(sample_state()))
    assert e.value.code == "version"
    with pytest.raises(frame.FrameError):
        frame.decode_bytes(bytes.fromhex(VECTORS[0]["bytes_hex"]))


def test_a_damaged_frame_is_refused():
    good = bytes.fromhex(VECTORS[4]["bytes_hex"])
    for i in range(len(good)):
        with pytest.raises(frame.FrameError):
            decode_bytes(good[:i] + bytes([good[i] ^ 1]) + good[i + 1:])
    for n in range(len(good)):                        # a short payload with a right checksum: an encoder gone wrong
        head = bytes([3, 0, 0]) + n.to_bytes(2, "big") + good[5: 5 + n]
        try:
            decode_bytes(head + frame.crc16(head).to_bytes(2, "big"))
        except frame.FrameError:
            pass


def test_realm_names_the_hub_takes():
    from eqvoice_signalling.hub import REALM_RE
    for realm in ("Y'Shaarj", "", "Азурегос", "x" * 60, "Azjol-Nerub 2"):
        assert REALM_RE.match(hub_realm(realm)), realm


@needs_lua
def test_the_addon_through_the_screen():
    g = ForeverGame("Alice")
    try:
        st = g.see("game.pos = {-10.1, -936.8, 0} game.facing = 2.8689")
        assert (st.character, st.map, round(st.north, 1), round(st.west, 1), st.results) == ("Alice", 0, -10.1, -936.8, ())
        first = st.counter
        assert g.see("game.pos = {-12, -936.8, 0}").counter == first + 1
        for look in ({"cell": 4.4}, {"cell": 5, "x0": 24, "y0": 3}, {"cell": 8}, {"gamma": 0.9}, {"drift": -25}, {"noise_seed": 4}):
            g.grid = None
            assert g.see("", **look).north == -12.0, look
        # a raid of forty: a part of the names in each frame, all of them within two seconds
        g.play("game.raid = {} for i = 1, 40 do game.raid[i] = 'Raider' .. string.char(96 + math.ceil(i / 26), 97 + i % 26) end game.instance = 'raid'")
        for _ in range(20):
            st = g.see()
        assert st.map is None and len({r.name for r in st.results}) == 40
        assert all(r.flags == frame.R_PLAYER | frame.R_TOGETHER and r.dist == 0 for r in st.results)
        st = g.see("game.instance = nil")
        assert st.results == () and st.map == 0, "outside again: nobody by name, and a position"
    finally:
        g.close()


def test_companions_are_forgotten_when_no_longer_shown():
    now = [0.0]
    c = Companions(lambda: now[0])
    st = decode_bytes(bytes.fromhex(VECTORS[5]["bytes_hex"]))
    n = len(c.gather(st).results)
    now[0] = 9
    later = decode_bytes(bytes.fromhex(VECTORS[6]["bytes_hex"]))
    assert len(c.gather(later).results) > n
    now[0] = 11
    assert len(c.gather(later).results) == len(later.results)
    assert c.gather(decode_bytes(bytes.fromhex(VECTORS[0]["bytes_hex"]))).results == ()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows screen capture")
def test_the_window_of_one_process_is_captured(tmp_path):
    tk = pytest.importorskip("tkinter")
    import os
    from test_optical import draw_grid
    optical.make_dpi_aware()
    root = tk.Tk()
    try:
        root.geometry("900x500+140+140")
        root.attributes("-topmost", True)
        canvas = tk.Canvas(root, width=900, height=500, bg="#203040", highlightthickness=0, bd=0)
        canvas.pack()
        draw_grid(canvas, VECTORS[4]["cells"], 24, 0, 4)
        for _ in range(30):
            root.update()
            time.sleep(0.03)
        src = ForeverSource(Config.load(tmp_path).bridge, os.getpid())
        st = src.capture_once()
        if st is None and not any(optical.grab(*src.status["region"])[:4000]):
            pytest.skip("screen capture returned black: no interactive desktop here")
        assert st is not None, src.status
        assert [r.name for r in st.results] == ["Bobby", "Carol", "Zoë"]
        assert ForeverSource(Config.load(tmp_path).bridge, 4).capture_once() is None
    finally:
        root.destroy()
