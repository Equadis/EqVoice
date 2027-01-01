"""What a double-click does, and the two app behaviours it relies on: closing the window quits, and the window's support buttons."""
import asyncio
import json
import os
import sys

import pytest

from eqvoice_client import installer, launcher
from eqvoice_client.config import Config

from scene import FakePage, Scene, run, until
from test_installer import make_addon, make_forever, make_game, put_list


RealSingleInstance = launcher.SingleInstance
REAL_GAME = launcher.Game


class NotRunning:
    already = False
    slot = 1

    def release(self):
        pass


class SecondCopy(NotRunning):
    slot = 2


class AlreadyRunning:
    already = True
    slot = 0

    def release(self):
        pass


@pytest.fixture(autouse=True)
def no_real_mutex(monkeypatch):
    """Every test gets a pretend "nobody else is running" unless it says otherwise: a real mutex would leak between tests."""
    monkeypatch.setattr(launcher, "SingleInstance", lambda: NotRunning())


class Dialogs:
    """Stands in for the native message boxes and records what the player would have read."""

    def __init__(self, monkeypatch, yes=False):
        self.messages, self.questions, self.yes = [], [], yes
        monkeypatch.setattr(installer, "message", lambda title, text, kind="info": self.messages.append((kind, text)))
        monkeypatch.setattr(installer, "ask_yes_no", lambda title, text: self.questions.append(text) or self.yes)

    def kinds(self):
        return [k for k, _ in self.messages]


@pytest.fixture
def setup_env(tmp_path, monkeypatch):
    """A fake PC: a game folder, an addon to copy, a hub.txt, and no real dialogs."""
    wow = make_game(tmp_path / "Game")
    (wow / "ClassicAPI.dll").write_bytes(b"MZ")
    (wow / "EqVoice.dll").write_bytes(b"MZ")                      # (the native extension: a game folder that has all the mods is "ready")
    (wow / "nampower.dll").write_bytes(b"MZ")
    src = make_addon(tmp_path / "src")
    monkeypatch.setenv("EQVOICE_ADDON_SRC", str(src))
    prog = tmp_path / "prog"
    prog.mkdir()
    (prog / "hub.txt").write_text("wss://voice.example/ws code123", encoding="utf-8")
    monkeypatch.setattr(installer, "app_dir", lambda: prog)
    monkeypatch.setattr(installer, "running_wow_dirs", lambda: [wow])
    monkeypatch.setattr(launcher, "Game", lambda pid=0: OpenGame(pid, wow))
    return {"wow": wow, "prog": prog, "src": src}


class OpenGame:
    """A game that is running from ``wow``."""

    def __init__(self, pid, wow, alive=True):
        self.pid, self._wow, self._alive = pid, wow, alive

    def alive(self):
        return self._alive

    def folder(self):
        return self._wow


# ------------------------------------------------------------ command-line runs

def test_command_line_runs_get_the_server_address_from_hub_txt(setup_env):
    assert launcher.with_hub(["--no-browser"]) == ["--no-browser", "--signalling", "wss://voice.example/ws", "--join-code", "code123"]
    assert launcher.with_hub(["--signalling", "ws://x/ws"]) == ["--signalling", "ws://x/ws"], "a named server is never overridden"
    assert launcher.with_hub(["--signalling=ws://x/ws"]) == ["--signalling=ws://x/ws"]
    got = launcher.with_hub(["--join-code", "mine"])
    assert got.count("--join-code") == 1 and got[got.index("--join-code") + 1] == "mine"


def test_without_hub_txt_arguments_are_left_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(installer, "app_dir", lambda: tmp_path)
    assert launcher.with_hub(["--netcheck"]) == ["--netcheck"]


def test_a_windowed_exe_can_print_without_a_console_and_without_a_file(monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    assert launcher.fix_std_streams() is False, "nobody reads along: no console logging"
    print("this would have crashed a windowed exe", flush=True)
    sys.stderr.write("so would this\n")
    assert sys.stdout.name == sys.stderr.name == os.devnull
    assert launcher.fix_std_streams() is True, "with streams of its own they are left alone"


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows mutex")
def test_each_copy_takes_the_next_slot_until_there_are_none():
    name = r"Local\EqVoice-test-%d" % id(object())
    copies = [RealSingleInstance(name) for _ in range(RealSingleInstance.MAX)]
    assert [c.slot for c in copies] == [1, 2, 3, 4] and not any(c.already for c in copies), "a second game window gets a second copy"
    full = RealSingleInstance(name)
    assert full.already is True and full.slot == 0, "the fifth finds no room"
    copies[1].release()
    again = RealSingleInstance(name)
    assert again.slot == 2 and not again.already, "a slot given back is the next one handed out"
    for c in copies + [again, full]:
        c.release()
    last = RealSingleInstance(name)
    assert last.slot == 1
    last.release()


# ----------------------------------------------------------------- game + addon

def test_the_addon_is_put_into_the_game_and_the_game_remembered(tmp_path, monkeypatch, setup_env):
    d = Dialogs(monkeypatch)
    cfg = Config.load(tmp_path / "home")
    wow, notes = launcher.ensure_game(cfg)
    assert wow == setup_env["wow"] and cfg.bridge.wow_dir == str(wow) and notes == []
    assert (wow / "Interface" / "AddOns" / "EqVoice" / "Core.lua").exists()
    assert d.messages == [] and d.questions == [], "it asks nothing"


def test_a_missing_classicapi_is_said_without_holding_anything_up(tmp_path, monkeypatch, setup_env):
    (setup_env["wow"] / "ClassicAPI.dll").unlink()
    d = Dialogs(monkeypatch)
    cfg = Config.load(tmp_path / "home")
    wow, notes = launcher.ensure_game(cfg)
    assert wow == setup_env["wow"] and "ClassicAPI.dll" in notes[0] and "OctoWoW" in notes[0]
    assert d.messages == [] and d.questions == [], "the game is starting: no message box over it"


def test_the_addon_is_switched_on_for_every_character_when_the_game_is_closed(tmp_path, monkeypatch, setup_env):
    monkeypatch.setattr(installer, "running_wow_dirs", lambda: [])
    wow = setup_env["wow"]
    nue = put_list(wow, "N'Zoth", "Nue", b"EqVoice: disabled\r\n")
    d = Dialogs(monkeypatch)
    cfg = Config.load(tmp_path / "home")
    cfg.bridge.wow_dir = str(wow)
    assert launcher.ensure_game(cfg) == (wow, [])
    assert nue.read_bytes() == b"EqVoice: enabled\r\n"
    assert d.messages == [], "done silently"


def test_with_the_game_open_the_characters_it_is_off_for_are_named(tmp_path, monkeypatch, setup_env):
    wow = setup_env["wow"]                                    # setup_env pretends the game is running
    nue = put_list(wow, "N'Zoth", "Nue", b"EqVoice: disabled\r\n")
    d = Dialogs(monkeypatch)
    got, notes = launcher.ensure_game(Config.load(tmp_path / "home"))
    assert got == wow and d.messages == []
    assert nue.read_bytes() == b"EqVoice: disabled\r\n", "the game would undo a change made under it"
    for must in ("Nue (N'Zoth)", "AddOns", "when you close the game"):
        assert must in notes[0], must


def test_a_long_list_of_characters_is_shortened_in_the_message():
    names = ["Char%d (Realm)" % i for i in range(9)]
    text = launcher.switched_off_text(names)
    assert "Char0 (Realm)" in text and "Char2 (Realm)" in text and "Char3 (Realm)" not in text and "and 6 more" in text


def test_the_window_names_the_characters_the_addon_is_off_for(tmp_path):
    from types import SimpleNamespace
    from eqvoice_client.app import App
    wow = make_game(tmp_path / "Game")
    put_list(wow, "N'Zoth", "Nue", b"EqVoice: disabled\r\n")
    t = [0.0]
    me = SimpleNamespace(clock=lambda: t[0], cfg=SimpleNamespace(bridge=SimpleNamespace(wow_dir=str(wow))), _off_checked=-100.0, _off_for=[])
    text = App._waiting_for_addon(me)
    assert "switched off in the game for Nue (N'Zoth)" in text and "AddOns" in text
    put_list(wow, "N'Zoth", "Nue", b"EqVoice: enabled\r\n")
    t[0] = 2.0
    assert "switched off" in App._waiting_for_addon(me), "re-read at most every 5 s"
    t[0] = 6.0
    assert App._waiting_for_addon(me).startswith("Waiting for the EqVoice addon"), "fixed: back to the ordinary hint"
    me.cfg.bridge.wow_dir = ""
    me._off_checked, me._off_for = -100.0, []
    assert App._waiting_for_addon(me).startswith("Waiting for the EqVoice addon"), "no game folder: nothing to read, no crash"


def test_a_game_that_cannot_be_found_is_not_guessed(tmp_path, monkeypatch, setup_env):
    monkeypatch.setattr(installer, "running_wow_dirs", lambda: [])
    monkeypatch.setattr(installer, "registry_wow_dirs", lambda: [])
    monkeypatch.setattr(installer, "common_wow_dirs", lambda: [])
    assert launcher.ensure_game(Config.load(tmp_path / "home")) == (None, [])


def test_an_addon_that_cannot_be_written_does_not_stop_the_voice(tmp_path, monkeypatch, setup_env):
    monkeypatch.setattr(installer, "install_addon", lambda wow, src=None: (_ for _ in ()).throw(installer.InstallError("The disk is full.")))
    d = Dialogs(monkeypatch)
    assert launcher.ensure_game(Config.load(tmp_path / "home")) == (setup_env["wow"], ["The disk is full."])
    assert d.messages == [] and d.questions == []


# ------------------------------------------------------------ the whole double-click

@pytest.fixture
def double_click_env(tmp_path, monkeypatch, setup_env):
    seen = {}

    async def fake_run_app(cfg, welcome, game=None, notes=()):
        seen.update(cfg=cfg, welcome=welcome, game=game, notes=notes)
        return 0

    monkeypatch.setattr(launcher, "run_app", fake_run_app)
    d = Dialogs(monkeypatch)
    return seen, d, tmp_path / "home"


def test_the_game_starts_it_and_it_belongs_to_that_game(double_click_env, setup_env):
    seen, d, home = double_click_env
    assert launcher.double_click(home, 4321) == 0
    assert seen["game"].pid == 4321 and d.messages == [] and d.questions == []
    cfg = seen["cfg"]
    assert cfg.signalling_url == "wss://voice.example/ws" and cfg.join_code == "code123", "the address from hub.txt"
    assert cfg.bridge.wow_dir == str(setup_env["wow"]) and cfg.ui.port == 0
    assert seen["welcome"] is True, "the first run says where EqVoice is"
    assert cfg.audio.mode == "open", "open mic out of the box"
    saved = json.loads((home / "config.json").read_text())
    assert saved["bridge"]["wow_dir"] == str(setup_env["wow"]) and saved["ux"]["welcomed"] is True
    assert (setup_env["wow"] / "Interface" / "AddOns" / "EqVoice" / "Core.lua").exists()


def test_the_second_start_is_quiet(double_click_env):
    seen, d, home = double_click_env
    launcher.double_click(home, 4321)
    launcher.double_click(home, 4321)
    assert seen["welcome"] is False and d.messages == []


def test_without_a_game_it_says_that_it_starts_by_itself_and_ends(double_click_env, setup_env, monkeypatch):
    seen, d, home = double_click_env
    monkeypatch.setattr(launcher, "Game", lambda pid=0: OpenGame(pid, setup_env["wow"], alive=False))
    assert launcher.double_click(home) == 0 and seen == {}
    assert d.kinds() == ["info"] and "starts by itself when you start WoW" in d.messages[0][1]
    assert launcher.double_click(home, 4321) == 0 and seen == {} and len(d.messages) == 1, "a game that ended at once: not a word"


def test_the_addon_is_switched_on_after_the_game_has_closed(double_click_env, setup_env, monkeypatch):
    seen, d, home = double_click_env
    nue = put_list(setup_env["wow"], "N'Zoth", "Nue", b"EqVoice: disabled\r\n")

    async def play(cfg, welcome, game=None, notes=()):
        assert "Nue" in notes[0] and nue.read_bytes() == b"EqVoice: disabled\r\n"
        monkeypatch.setattr(installer, "running_wow_dirs", lambda: [])                # the game closes
        return 0
    monkeypatch.setattr(launcher, "run_app", play)
    assert launcher.double_click(home, 4321) == 0
    assert nue.read_bytes() == b"EqVoice: enabled\r\n" and d.messages == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows processes")
def test_eqvoice_ends_when_its_game_ends_and_when_a_setup_asks(tmp_path):
    import subprocess
    from eqvoice_client import procs
    name = r"Local\EqVoice-test-stop-%d" % id(object())
    quits = []

    class FakeApp:
        def request_quit(self):
            quits.append(1)

    async def go():
        stop = procs.StopSignal(name)
        game = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            it = REAL_GAME(game.pid)
            assert it.alive() and it.folder() is None, "a program that is no WoW.exe has no game folder"
            task = asyncio.create_task(launcher.quit_with_game(FakeApp(), it, stop))
            await asyncio.sleep(1.3)
            assert quits == [], "it stays while the game runs"
        finally:
            game.kill()
        await asyncio.wait_for(task, 5)
        assert quits == [1], "the game is gone: so is EqVoice"
        me = REAL_GAME(__import__("os").getpid())
        task = asyncio.create_task(launcher.quit_with_game(FakeApp(), me, stop))
        other = procs.StopSignal(name)
        other.ask()
        await asyncio.wait_for(task, 5)
        assert quits == [1, 1], "a setup that has to replace the program asked it to close"
        other.close(take_back=True)
        assert not stop.asked(), "and took the request back for the next start"
        stop.close()
    asyncio.run(go())


def test_a_copy_without_a_server_address_says_so(tmp_path, monkeypatch, setup_env):
    (setup_env["prog"] / "hub.txt").unlink()
    d = Dialogs(monkeypatch)
    ran = []
    monkeypatch.setattr(launcher, "run_app", lambda *a: ran.append(1))
    assert launcher.double_click(tmp_path / "home", 4321) == 1
    assert d.kinds() == ["error"] and "voice server" in d.messages[0][1] and ran == []


def test_when_the_game_cannot_be_found_nothing_runs(tmp_path, monkeypatch, setup_env):
    monkeypatch.setattr(installer, "running_wow_dirs", lambda: [])
    for name in ("registry_wow_dirs", "common_wow_dirs"):
        monkeypatch.setattr(installer, name, lambda: [])
    monkeypatch.setattr(launcher, "Game", lambda pid=0: OpenGame(pid, None))
    d = Dialogs(monkeypatch)
    ran = []
    monkeypatch.setattr(launcher, "run_app", lambda *a: ran.append(1))
    assert launcher.double_click(tmp_path / "home", 4321) == 1 and ran == []
    assert d.kinds() == ["warn"] and "game folder" in d.messages[0][1]


def test_a_copy_already_running_is_not_started_twice(tmp_path, monkeypatch, setup_env):
    monkeypatch.setattr(launcher, "SingleInstance", lambda: AlreadyRunning())
    d = Dialogs(monkeypatch)
    ran = []
    monkeypatch.setattr(launcher, "run_app", lambda *a: ran.append(1))
    assert launcher.double_click(tmp_path / "home") == 0 and ran == []
    assert "already running" in d.messages[0][1], "every slot is taken"


def test_a_game_restarted_at_once_waits_for_the_place_of_the_copy_that_is_ending(monkeypatch):
    slots, released = [2, 2, 1], []

    class Slot(NotRunning):
        def __init__(self):
            self.slot = slots.pop(0)

        def release(self):
            released.append(self.slot)
    monkeypatch.setattr(launcher, "SingleInstance", Slot)
    monkeypatch.setattr(launcher.time, "sleep", lambda s: None)
    monkeypatch.setattr(launcher.procs, "find", lambda *names: [(1, None)])
    assert launcher.take_slot(True).slot == 1 and released == [2, 2], "one game: this is no second window"
    slots[:] = [2]
    monkeypatch.setattr(launcher.procs, "find", lambda *names: [(1, None), (2, None)])
    assert launcher.take_slot(True).slot == 2, "two games: a second copy, at once"


def test_the_logs_of_an_earlier_version_are_deleted_and_nothing_else(tmp_path):
    from eqvoice_client.config import remove_old_logs
    for folder in (tmp_path / "logs", tmp_path / "copy-2" / "logs"):
        folder.mkdir(parents=True)
        for name in ("eqvoice.log", "eqvoice.log.1", "console.txt", "console.old.txt", "crash.txt", "netcheck.txt"):
            (folder / name).write_text("0123456789", encoding="utf-8")
    (tmp_path / "copy-2" / "logs" / "my notes.txt").write_text("the player's own", encoding="utf-8")
    (tmp_path / "config.json").write_text("{}", encoding="utf-8")
    assert remove_old_logs(tmp_path) == 120
    assert sorted(f.relative_to(tmp_path).as_posix() for f in tmp_path.rglob("*") if f.is_file()) == ["config.json", "copy-2/logs/my notes.txt"]
    assert not (tmp_path / "logs").exists(), "the empty folder goes too"
    assert remove_old_logs(tmp_path) == 0 and remove_old_logs(tmp_path / "nowhere") == 0


def test_a_start_deletes_the_old_logs(tmp_path, monkeypatch, setup_env):
    home = tmp_path / "h"
    (home / "logs").mkdir(parents=True)
    (home / "logs" / "eqvoice.log").write_text("old", encoding="utf-8")
    monkeypatch.setattr(launcher, "SingleInstance", NotRunning)
    monkeypatch.setattr(launcher, "_double_click", lambda *a: 0)
    assert launcher.double_click(home) == 0 and not (home / "logs").exists()


def test_logging_stays_in_memory():
    import logging
    from eqvoice_client import logbuf
    root = logging.getLogger("eqvoice")
    before = list(root.handlers)
    try:
        logbuf.setup_logging("INFO", console=False)
        assert root.handlers == [logbuf.RING], "no file, and no console unless somebody reads it"
    finally:
        root.handlers[:] = before


def test_a_crash_is_shown_in_words_and_leaves_no_file(tmp_path, monkeypatch, setup_env):
    d = Dialogs(monkeypatch)
    monkeypatch.setenv("EQVOICE_HOME", str(tmp_path / "crash-home"))             # a test must never write into the player's real data folder
    monkeypatch.setattr(launcher, "double_click", lambda home=None, game_pid=0: 1 / 0)
    assert launcher.main([]) == 2
    assert not (tmp_path / "crash-home").exists(), "nothing is written to disk"
    assert d.kinds() and d.kinds()[-1] == "error" and "ZeroDivisionError" in d.messages[-1][1]


# ------------------------------------------------- closing the window quits (the exe)

def test_closing_the_window_quits_after_a_short_grace(tmp_path):
    async def go():
        async with Scene(tmp_path) as sc:
            a = await sc.add("Alice", page=False)
            a.quit_on_window_close, a.window_grace_s = True, 0.5
            pa = FakePage(a)
            await pa.connect(sc.session)
            await until(lambda: a.pages, 3, "window connected")
            await pa.close()
            await asyncio.wait_for(a.wait_closed(), 5)          # the window is gone and stays gone: quit
    run(go(), 60)


def test_a_window_that_comes_straight_back_does_not_quit(tmp_path):
    async def go():
        async with Scene(tmp_path) as sc:
            a = await sc.add("Alice", page=False)
            a.quit_on_window_close, a.window_grace_s = True, 0.8
            p1 = FakePage(a)
            await p1.connect(sc.session)
            await until(lambda: a.pages, 3, "window connected")
            await p1.close()
            p2 = FakePage(a)                                     # a reload
            await p2.connect(sc.session)
            await asyncio.sleep(1.4)
            assert not a._quit.is_set(), "a reload is not a quit"
            await p2.close()
            await asyncio.wait_for(a.wait_closed(), 5)
    run(go(), 60)


def test_without_the_flag_closing_the_window_changes_nothing(tmp_path):
    async def go():
        async with Scene(tmp_path) as sc:
            a = await sc.add("Alice", page=False)
            a.window_grace_s = 0.3
            pa = FakePage(a)
            await pa.connect(sc.session)
            await until(lambda: a.pages, 3, "window connected")
            await pa.close()
            await asyncio.sleep(0.8)
            assert not a._quit.is_set()
    run(go(), 60)


# ------------------------------------------------------- the window's support buttons

def test_check_my_connection_button_answers_in_the_window(tmp_path, monkeypatch):
    from eqvoice_client import netcheck

    def fake_run(url, code, show_ips, say):
        for line in ("hub OK", "STUN OK", "ready for a voice test"):
            say(line)
        return 0
    monkeypatch.setattr(netcheck, "run", fake_run)

    async def go():
        async with Scene(tmp_path) as sc:
            a = await sc.add("Alice", page=False)
            pa = FakePage(a)
            await pa.connect(sc.session)
            await pa.ws.send_json({"t": "ui", "cmd": "netcheck"})
            await until(lambda: len(pa.reports) >= 2, 10, "a progress line and then the result")
            assert "Checking" in pa.reports[0]["text"]
            assert "ready for a voice test" in pa.reports[-1]["text"]
            await pa.close()
    run(go(), 60)


# ---------------------------------------------------- one copy per game window

def test_a_second_game_window_gets_its_own_copy_with_its_own_data_folder(tmp_path, monkeypatch, setup_env):
    assert launcher.slot_home(tmp_path / "base", 1) == tmp_path / "base"
    assert launcher.slot_home(tmp_path / "base", 3) == tmp_path / "base" / "copy-3"
    monkeypatch.setattr(launcher, "SingleInstance", lambda: SecondCopy())
    monkeypatch.setattr(launcher.procs, "find", lambda *names: [(1, None), (2, None)])
    d = Dialogs(monkeypatch)
    ran = []

    async def fake_run_app(cfg, welcome, game=None, notes=()):
        ran.append((cfg.home, welcome, cfg.bridge.claim))
        return 0
    monkeypatch.setattr(launcher, "run_app", fake_run_app)
    base = tmp_path / "home"
    base.mkdir()
    (base / "config.json").write_text('{"bridge": {"wow_dir": "x"}}')
    assert launcher.double_click(base, 4321) == 0
    assert d.questions == [] and d.messages == [], "no question"
    assert ran == [(base / "copy-2", False, True)], ran
    assert (base / "copy-2" / "config.json").exists() and (base / "config.json").read_text() == '{"bridge": {"wow_dir": "x"}}', "the first copy's settings are not touched"
    assert launcher.double_click(base) == 0 and len(ran) == 1, "started by hand while EqVoice runs: it says so and ends"
    assert d.kinds() == ["info"] and "already running" in d.messages[0][1]


# ------------------------------------------------ a test setup hosts its own voice server

def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_a_local_address_nobody_answers_gets_a_hub_from_the_first_copy_and_a_second_copy_just_connects(tmp_path):
    import aiohttp
    port = _free_port()
    url = "ws://127.0.0.1:%d/ws" % port

    async def health():
        async with aiohttp.ClientSession() as s:
            async with s.get("http://127.0.0.1:%d/health" % port) as r:
                return r.status, (await r.text()).strip()

    async def go():
        a, b = launcher.LocalHub(url, "code1"), launcher.LocalHub(url, "code1")
        assert a.enabled and b.enabled
        assert await a.ensure() is True, "nobody is listening: this copy hosts"
        assert await health() == (200, "ok")
        assert await b.ensure() is False, "the second copy finds it already there and does not start another"
        await a.stop()
        for _ in range(20):                                       # the hosting copy was closed: the other takes over
            if await b.ensure():
                break
            await asyncio.sleep(0.1)
        assert b.runner is not None and await health() == (200, "ok"), "another copy hosts it now"
        await b.stop()
    run(go(), 40)


def test_a_server_somewhere_else_is_never_hosted_from_here():
    for url in ("wss://voice.example.workers.dev/ws", "ws://192.168.1.20:8787/ws", "ws://10.0.0.5:8787/ws"):
        hub = launcher.LocalHub(url)
        assert hub.enabled is False
        assert asyncio.run(hub.ensure()) is False and hub.runner is None, url


# ------------------------------------------------------------------------------ the "WoW: Forever" client

@pytest.fixture
def forever_env(tmp_path, double_click_env, monkeypatch):
    """A Forever game (process 77) and a 1.12 game (process 4321) are both open."""
    seen, d, home = double_click_env
    game = make_forever(tmp_path / "Forever")
    procs = [(4321, str(tmp_path / "Game" / "WoW.exe")), (77, str(game / "Wow.exe"))]
    monkeypatch.setattr(launcher.procs, "find", lambda *names: procs)
    names = []
    monkeypatch.setattr(launcher, "SingleInstance", lambda *name: names.append(name) or NotRunning())

    class Open(OpenGame):
        def __init__(self, pid=0):
            super().__init__(pid, game if pid == 77 else tmp_path / "Game")
    monkeypatch.setattr(launcher, "Game", Open)
    return seen, d, home, game, names, procs


@pytest.mark.parametrize("pid", [77, 0])
def test_the_forever_client_gets_its_own_eqvoice(forever_env, pid):
    seen, d, home, game, names, _ = forever_env
    assert launcher.double_click(home, pid) == 0
    assert seen["game"].forever and seen["game"].pid == 77, "also when started by hand: the other game starts its own copy"
    assert names == [("Local\\EqVoice-forever",)], "and the two do not wait for each other"
    assert seen["cfg"].home == home / "forever" and seen["cfg"].bridge.wow_dir == str(game) and seen["welcome"]
    assert (game / "Interface" / "AddOns" / "EqVoiceForever" / "Core.lua").exists() and "Restart the game" in seen["notes"][0]
    assert not (home / "config.json").exists() and d.messages == []
    launcher.double_click(home, pid)
    assert seen["notes"] == () and not seen["welcome"]


def test_beside_an_open_forever_client_the_other_game_is_served_as_ever(forever_env, setup_env):
    seen, d, home, game, names, _ = forever_env
    assert launcher.double_click(home, 4321) == 0
    assert not seen["game"].forever and seen["cfg"].home == home and seen["cfg"].bridge.wow_dir == str(setup_env["wow"]) and names == [()]
    assert not (game / "Interface" / "AddOns" / "EqVoiceForever").exists()


def test_a_second_window_is_counted_per_client(forever_env, monkeypatch):
    *_, procs = forever_env
    slots = [2, 1]
    monkeypatch.setattr(launcher, "SingleInstance", lambda *name: type("Slot", (NotRunning,), {"slot": slots.pop(0)})())
    monkeypatch.setattr(launcher.time, "sleep", lambda s: None)
    assert launcher.take_slot(True, forever=True).slot == 1, "one Forever window and one of the other game: no second Forever copy"
    procs.append((78, procs[1][1]))
    slots[:] = [2]
    assert launcher.take_slot(True, forever=True).slot == 2


def test_the_program_for_the_forever_client_has_a_window(monkeypatch, tmp_path):
    """run_app with everything real but the browser and the tray icon."""
    from types import SimpleNamespace
    from eqvoice_client.forever import ForeverApp
    opened, told = [], []

    async def window(self, url, role=None, fresh=True):
        opened.append((type(self).__name__, role, self.source.pid))
        if role == "ui":
            self.request_quit()
    monkeypatch.setattr(ForeverApp, "_launch_window", window)
    monkeypatch.setattr(launcher, "start_tray", lambda app, loop: SimpleNamespace(notify=lambda *a: told.append(a[1]), stop=lambda: None, set_tooltip=lambda t: None))
    monkeypatch.setattr(launcher.tray, "hide_windows", lambda title: (1, 0))
    for name in ("EQVOICE_HEADLESS", "EQVOICE_NO_BROWSER"):
        monkeypatch.delenv(name, raising=False)
    cfg = Config.load(tmp_path / "h")
    cfg.ui.port = 0
    game = OpenGame(77, tmp_path)
    game.forever = True
    asyncio.run(asyncio.wait_for(launcher.run_app(cfg, True, game), 20))
    assert opened == [("ForeverApp", "engine", 77), ("ForeverApp", "ui", 77)], "the engine first: starting it would end the window"
    assert "double-click" in told[0] and "in the game" not in told[0]
