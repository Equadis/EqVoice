"""The real Forever addon (Lua, under luajit) in a pretend client, and its screen as the client's screen reader would capture it."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from eqvoice_client.bridge import forever
from eqvoice_client.bridge.frame import decode_pixels
from helpers import render

LUAJIT = shutil.which("luajit")
GAME = Path(__file__).resolve().parents[2] / "eqvoice-addon" / "tests" / "forever_game.lua"


class ForeverGame:
    def __init__(self, character: str, realm: str = "Y'Shaarj"):
        self.p = subprocess.Popen([LUAJIT, str(GAME), character, realm], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.companions = forever.Companions()
        self.grid = None

    def play(self, lua: str = "") -> list:
        """Change the game with a line of Lua (``game.pos = {north, west, map}``), let 0.1 s pass, and see the strip's cells."""
        self.p.stdin.write(lua + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline().strip()
        assert line, "the addon raised"
        return list(bytes.fromhex(line))

    def see(self, lua: str = "", **look):
        """... through the screen: drawn as pixels at the strip's place, found there and read."""
        cells = self.play(lua)
        img = render(cells, **{"width": 512, "height": 128, "cell": 4, "x0": 24, **look})
        r = decode_pixels(img, 512, 128, hint=self.grid, decode=forever.decode_bytes, version=forever.VERSION)
        assert r.ok, r.error
        self.grid = r.grid
        return self.companions.gather(r.state)

    def close(self) -> None:
        self.p.stdin.close()
        self.p.wait(5)
        self.p.stdout.close()
