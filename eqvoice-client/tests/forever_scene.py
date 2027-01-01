"""Forever clients in one process: for each player the real addon (Lua) in a pretend game, its strip as pixels, the real client, one hub."""
from __future__ import annotations

import asyncio

import aiohttp
from aiohttp.test_utils import TestServer

from eqvoice_client.bridge.source import BridgeSource
from eqvoice_client.forever import ForeverApp
from eqvoice_signalling.hub import Hub, Limits
from eqvoice_signalling.server import make_app
from forever_game import ForeverGame
from scene import FakePage, make_cfg


class Player:
    def __init__(self, name: str):
        self.game, self.facing, self.hidden, self.lua = ForeverGame(name), 0.0, False, ""

    def at(self, north, west, map=0):
        self.lua += " game.pos = {%f, %f, %d}" % (north, west, map)

    def enter(self, kind, *others):
        self.lua += " game.instance = '%s' game.party = {%s}" % (kind, ",".join("'%s'" % o for o in others))

    def leave(self, north, west):
        self.lua += " game.instance = nil"
        self.at(north, west)


class ScreenSource(BridgeSource):
    """Looks at the pretend game's screen ten times a second, like the real reader."""
    kind = "screen"

    def __init__(self, player: Player):
        super().__init__()
        self.player = player

    async def run(self, emit):
        while True:
            if not self.player.hidden:
                lua, self.player.lua = self.player.lua, ""
                emit(self.player.game.see("%s game.facing = %f" % (lua, self.player.facing)))
            await asyncio.sleep(0.1)


class ForeverPage(FakePage):
    """The scripted page, with a data channel between the pages of one scene for the positions."""
    everyone: list = []

    async def _auto(self, c):
        await super()._auto(c)
        if c["cmd"] == "pos" and self.app.ident is not None:
            for other in self.everyone:
                p = other.app.peers.peers.get(self.app.ident.character.lower()) if other is not self else None
                if p is not None and p.conn == "connected" and p.sid not in c["skip"] and other.app.ident.sid not in c["skip"]:
                    await other.ws.send_json({"t": "peer", "sid": p.sid, "ep": p.ep, "type": "pos", **(c["at"] or {})})


class ForeverScene:
    def __init__(self, tmp_path):
        self.tmp, self.hub = tmp_path, Hub(limits=Limits(leave_grace=1.0), ice_servers=[])
        self.apps, self.pages, self.world = {}, {}, {}

    async def __aenter__(self):
        self.server = TestServer(make_app(self.hub))
        await self.server.start_server()
        self.session = aiohttp.ClientSession()
        ForeverPage.everyone = []
        return self

    async def add(self, name, north, west, map=0, real_browser=False, cfg=None):
        player = self.world[name] = Player(name)
        player.at(north, west, map)
        config = make_cfg(self.tmp / name, "ws://127.0.0.1:%d/ws" % self.server.port, name)
        for k, v in (cfg or {}).items():
            config[k].update(v) if isinstance(v, dict) else config.__setitem__(k, v)
        real = dict(launch_browser=True, headless=True, fake_media=True, mute_audio=True) if real_browser else dict(launch_browser=False)
        app = self.apps[name] = ForeverApp(config, ScreenSource(player), **real)
        await app.start()
        if not real_browser:
            page = self.pages[name] = ForeverPage(app)
            ForeverPage.everyone.append(page)
            await page.connect(self.session)
        return app

    async def __aexit__(self, *exc):
        for page in self.pages.values():
            await page.close()
        for app in self.apps.values():
            await app.stop()
        for player in self.world.values():
            player.game.close()
        await self.session.close()
        await self.server.close()
