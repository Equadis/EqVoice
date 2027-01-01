"""The installer: the whole install and uninstall in a scratch folder and a scratch registry key (nothing real is touched)."""
import json
import sys
import uuid
from pathlib import Path

import pytest

from eqvoice_client import setup_app

from test_installer import make_forever

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows registry and shortcuts")

ROOT = Path(__file__).resolve().parents[2]
ADDON = ROOT / "eqvoice-addon" / "EqVoice"


@pytest.fixture
def world(tmp_path):
    """A fake game folder with the two mods, a fake payload, scratch places for everything, and a scratch registry key that is removed after."""
    wow = tmp_path / "Game"
    (wow / "Interface" / "AddOns").mkdir(parents=True)
    (wow / "CustomData").mkdir()
    (wow / "WoW.exe").write_bytes(b"MZ")
    for dll in setup_app.MODS:
        (wow / dll).write_bytes(b"MZ")
    (wow / "dlls.txt").write_text("nampower.dll\nClassicAPI.dll\nEqVoice.dll\n", encoding="utf-8")
    payload = tmp_path / "payload"
    (payload / "_internal").mkdir(parents=True)
    (payload / "EqVoice.exe").write_bytes(b"MZ build-one")
    (payload / "_internal" / "part.pyd").write_bytes(b"part")
    dlls = tmp_path / "classicapi"
    dlls.mkdir()
    (dlls / "EqVoice.dll").write_bytes(b"MZ native")
    (dlls / "ClassicAPI.dll").write_bytes(b"MZ official")
    base = r"Software\EqVoiceSetupTest-" + uuid.uuid4().hex[:8]
    w = {"wow": wow, "payload": payload, "dlls": dlls, "install": tmp_path / "Programs" / "EqVoice", "menu": tmp_path / "Menu" / "EqVoice",
         "data": tmp_path / "AppData" / "EqVoice", "uninst": base + r"\Uninstall", "run": base + r"\Run", "base": base}
    yield w
    import winreg
    for sub in (r"\Uninstall\EqVoice", r"\Uninstall", r"\Run", ""):
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, base + sub)
        except OSError:
            pass


def do_install(w, **kw):
    args = dict(addon_src=ADDON, extension_src=w["dlls"], uninstall_root=w["uninst"], run_root=w["run"], menu_dir=w["menu"], data_dir=w["data"], stop=lambda d: 0)
    args.update(kw)
    return setup_app.install(w["payload"], w["install"], w["wow"], **args)


def reg_value(root, name, key=None):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root + ("\\" + key if key else "")) as k:
        return winreg.QueryValueEx(k, name)[0]


def test_a_fresh_install_puts_everything_where_it_belongs(world):
    w = world
    steps = []
    rep = do_install(w, step=lambda f, text: steps.append(f))
    assert not rep.upgraded and steps == sorted(steps) and steps[-1] == 1.0
    assert (w["install"] / "EqVoice.exe").read_bytes() == b"MZ build-one" and (w["install"] / "_internal" / "part.pyd").exists(), "the program"
    assert (w["install"] / "VERSION").read_text().startswith("EqVoice "), "which build this is, on disk"
    addon = w["wow"] / "Interface" / "AddOns" / "EqVoice"
    assert (addon / "EqVoice.toc").exists() and (addon / "Wizard.lua").exists(), "the addon, all of it"
    assert (w["wow"] / "EqVoice.dll").read_bytes() == b"MZ native", "the extension that starts it with the game"
    assert (w["wow"] / "ClassicAPI.dll").read_bytes() == b"MZ", "the game's own ClassicAPI.dll is not replaced"
    m = setup_app.Manifest.load(w["install"] / setup_app.MANIFEST)
    assert m.wow_dir == str(w["wow"]) and m.addon_dir == str(addon) and m.version, "what an uninstall needs to know"
    cfg = json.loads((w["data"] / "config.json").read_text(encoding="utf-8"))
    assert cfg["bridge"]["wow_dir"] == str(w["wow"]), "the game folder is saved: the program never has to look for it"
    assert reg_value(w["uninst"], "DisplayName", "EqVoice") == "EqVoice", "Settings > Apps lists it"
    assert reg_value(w["uninst"], "InstallLocation", "EqVoice") == str(w["install"]), "where EqVoice.dll finds the program"
    assert reg_value(w["uninst"], "UninstallString", "EqVoice") == '"%s" --uninstall' % (w["install"] / "EqVoice.exe")
    with pytest.raises(OSError):
        reg_value(w["run"], "EqVoice")
    assert not w["menu"].exists() and rep.warnings == []
    assert not list(w["install"].parent.glob("EqVoice.*")), "no leftovers of the copying"


def test_an_older_eqvoice_no_longer_starts_with_windows_and_loses_its_shortcuts(world):
    import winreg
    w = world
    w["install"].mkdir(parents=True)
    (w["install"] / "EqVoice.exe").write_bytes(b"MZ 1.0.1, one file")
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, w["run"], 0, winreg.KEY_WRITE) as k:
        winreg.SetValueEx(k, "EqVoice", 0, winreg.REG_SZ, "x")
        winreg.SetValueEx(k, "Another", 0, winreg.REG_SZ, "y")
    w["menu"].mkdir(parents=True)
    (w["menu"] / "EqVoice.lnk").write_bytes(b"link")
    rep = do_install(w)
    assert rep.upgraded and rep.autostart_removed
    with pytest.raises(OSError):
        reg_value(w["run"], "EqVoice")
    assert reg_value(w["run"], "Another") == "y", "nobody else's entry is touched"
    assert not w["menu"].exists()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, w["run"], 0, winreg.KEY_SET_VALUE) as k:
        winreg.DeleteValue(k, "Another")


def test_setup_asks_nothing(world, monkeypatch):
    for name in ("ask_yes_no", "message", "pick_folder"):
        monkeypatch.setattr(setup_app.installer, name, lambda *a, **k: pytest.fail("setup asked something"))
    do_install(world)


def test_an_upgrade_keeps_the_settings_stops_the_old_program_and_replaces_it(world):
    w = world
    do_install(w)
    (w["install"] / "gone-in-the-new-version.txt").write_text("x")
    (w["data"] / "config.json").write_text(json.dumps({"audio": {"mode": "ptt"}, "bridge": {"wow_dir": "old"}}), encoding="utf-8")
    (w["data"] / "logs").mkdir(exist_ok=True)
    (w["data"] / "logs" / "eqvoice.log.2").write_text("1.0 wrote this", encoding="utf-8")
    (w["payload"] / "EqVoice.exe").write_bytes(b"MZ build-two")
    stopped = []
    rep = do_install(w, stop=lambda d: stopped.append(d) or 1)
    assert rep.upgraded, "it knows it is an upgrade"
    assert stopped == [w["install"]], "a running copy in that folder was stopped first"
    assert (w["install"] / "EqVoice.exe").read_bytes() == b"MZ build-two", "the new program"
    assert not (w["install"] / "gone-in-the-new-version.txt").exists(), "and nothing of the old one"
    cfg = json.loads((w["data"] / "config.json").read_text(encoding="utf-8"))
    assert cfg["audio"]["mode"] == "ptt", "the player's settings are kept"
    assert not (w["data"] / "logs").exists(), "the logs of the old version are not"
    assert cfg["bridge"]["wow_dir"] == str(w["wow"]), "and the game folder is brought up to date"


def test_a_new_program_that_cannot_be_put_in_place_leaves_the_old_one_working(world, monkeypatch):
    w = world
    do_install(w)
    (w["payload"] / "EqVoice.exe").write_bytes(b"MZ build-two")
    real = setup_app.os.replace

    def refuse(src, dst):
        if str(src).endswith("EqVoice.new"):
            raise PermissionError(13, "Permission denied", str(dst))
        return real(src, dst)
    monkeypatch.setattr(setup_app.os, "replace", refuse)
    monkeypatch.setattr(setup_app, "_retry", lambda what, seconds=0: what())
    with pytest.raises(setup_app.SetupError) as e:
        do_install(w)
    assert e.value.code == setup_app.EXIT_DENIED and (w["install"] / "EqVoice.exe").read_bytes() == b"MZ build-one"


def test_an_open_game_is_left_alone(world, monkeypatch):
    w = world
    monkeypatch.setattr(setup_app.installer, "game_is_open", lambda _: True)
    with pytest.raises(setup_app.SetupError) as e:
        do_install(w)
    assert e.value.code == setup_app.EXIT_GAME_OPEN and not w["install"].exists()


def test_a_game_that_does_not_load_the_two_mods_is_said_so_in_words(world):
    w = world
    (w["wow"] / "dlls.txt").write_text("VanillaFixes.dll\n", encoding="utf-8")
    rep = do_install(w)
    assert len(rep.warnings) >= 1 and "nampower.dll" in rep.warnings[0] and "OctoWoW launcher" in rep.warnings[0]
    (w["wow"] / "ClassicAPI.dll").unlink()
    assert any("not in the game folder" in x for x in setup_app.missing_mods(w["wow"]))


def test_a_payload_that_is_missing_is_a_clean_error_not_a_crash(world):
    w = world
    (w["payload"] / "EqVoice.exe").unlink()
    with pytest.raises(setup_app.SetupError) as e:
        do_install(w)
    assert "damaged" in str(e.value) and not (w["install"] / "EqVoice.exe").exists()


def test_uninstall_takes_everything_away_and_keeps_or_deletes_the_settings_as_asked(world):
    w = world
    do_install(w)
    (w["wow"] / "CustomData" / "eqvoice-Me.txt").write_text("x", encoding="utf-8")
    (w["wow"] / "CustomData" / "eqvoice-st-Me.txt").write_text("x", encoding="utf-8")
    (w["wow"] / "CustomData" / "other-addon.txt").write_text("keep me", encoding="utf-8")
    for d in ("logs", "browser-profile/Default/Cache", "browser-profile/Default"):
        (w["data"] / d).mkdir(parents=True, exist_ok=True)
    (w["data"] / "logs" / "eqvoice.log").write_text("log", encoding="utf-8")
    (w["data"] / "browser-profile" / "Default" / "Cache" / "data_0").write_text("cache", encoding="utf-8")
    (w["data"] / "browser-profile" / "Default" / "Preferences").write_text("{}", encoding="utf-8")
    done = setup_app.uninstall(w["install"], keep_data=True, uninstall_root=w["uninst"], run_root=w["run"], menu_dir=w["menu"], data_dir=w["data"],
                               stop=lambda d: 0)
    assert not (w["wow"] / "Interface" / "AddOns" / "EqVoice").exists(), "the addon is out of the game"
    assert not list((w["wow"] / "CustomData").glob("eqvoice*")) and (w["wow"] / "CustomData" / "other-addon.txt").exists(), "its bridge files, and only those"
    assert not w["install"].exists(), "the program"
    assert not (w["wow"] / "EqVoice.dll").exists() and (w["wow"] / "dlls.txt").read_text().split() == ["nampower.dll", "ClassicAPI.dll"], "the extension and its line"
    import winreg
    for root, name in ((w["uninst"] + "\\EqVoice", None), (w["run"], "EqVoice")):
        with pytest.raises(OSError):
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root) as k:
                if name:
                    winreg.QueryValueEx(k, name)
    assert (w["data"] / "config.json").exists() and (w["data"] / "browser-profile" / "Default" / "Preferences").exists(), "the settings are kept when asked"
    assert not (w["data"] / "logs").exists() and not (w["data"] / "browser-profile" / "Default" / "Cache").exists(), "old logs and caches are not settings"
    assert "program removed" in done
    do_install(w)
    setup_app.uninstall(w["install"], keep_data=False, uninstall_root=w["uninst"], run_root=w["run"], menu_dir=w["menu"], data_dir=w["data"], stop=lambda d: 0)
    assert not w["data"].exists(), "and deleted when asked"


def test_uninstalling_something_that_was_never_installed_is_harmless(world):
    w = world
    done = setup_app.uninstall(w["install"], uninstall_root=w["uninst"], run_root=w["run"], menu_dir=w["menu"], data_dir=w["data"], stop=lambda d: 0)
    assert isinstance(done, list)


def test_uninstall_waits_for_the_game_and_never_deletes_a_folder_that_is_not_an_install(world, monkeypatch):
    w = world
    args = dict(uninstall_root=w["uninst"], run_root=w["run"], data_dir=w["data"], stop=lambda d: 0)
    do_install(w)
    monkeypatch.setattr(setup_app.installer, "game_is_open", lambda _: True)
    with pytest.raises(setup_app.SetupError) as e:
        setup_app.uninstall(w["install"], **args)
    assert e.value.code == setup_app.EXIT_GAME_OPEN and (w["install"] / "EqVoice.exe").exists() and (w["wow"] / "EqVoice.dll").exists(), "nothing was changed"
    monkeypatch.undo()
    (w["install"] / setup_app.MANIFEST).unlink()
    setup_app.uninstall(w["install"], **args)
    assert (w["install"] / "EqVoice.exe").exists(), "no install record: somebody's download or build folder"


def test_a_running_program_is_asked_to_close_and_ended_if_it_does_not(tmp_path):
    """A real program called EqVoice.exe in the install folder; another one elsewhere is not touched."""
    import shutil
    import subprocess
    ping = Path(r"C:\Windows\System32\PING.EXE")
    copies = []
    for d in ("install", "elsewhere"):
        (tmp_path / d).mkdir()
        shutil.copyfile(ping, tmp_path / d / "EqVoice.exe")
        copies.append(subprocess.Popen([str(tmp_path / d / "EqVoice.exe"), "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL))
    try:
        assert setup_app.stop_running(tmp_path / "install", wait_s=0.5, signal_name="Local\\EqVoice-test-%d" % id(copies)) == 1
        assert copies[0].wait(10) is not None and copies[1].poll() is None
    finally:
        for c in copies:
            c.kill()


def test_stop_running_leaves_this_process_and_other_folders_alone(tmp_path):
    assert setup_app.stop_running(tmp_path / "nowhere", wait_s=0.5) == 0


def test_the_silent_run_and_its_exit_codes(world, monkeypatch):
    """How EqUpdater runs it (equpdater/core/program_mod.py), against a scratch world."""
    w = world
    monkeypatch.setenv("EQVOICE_SETUP_ROOT", str(w["install"]))
    monkeypatch.setenv("EQVOICE_SETUP_REGBASE", w["base"])
    monkeypatch.setenv("EQVOICE_SETUP_NO_SHORTCUTS", "1")
    monkeypatch.setenv("EQVOICE_SETUP_DATA", str(w["data"]))
    monkeypatch.setattr(setup_app, "bundled", lambda name: {"payload/EqVoice": w["payload"], "addon/EqVoice": ADDON}.get(name))
    monkeypatch.setattr(setup_app.installer, "extension_source", lambda: w["dlls"])
    run = ["--silent", "--game", str(w["wow"])]
    assert setup_app.run_setup(run) == 0
    assert (w["install"] / "EqVoice.exe").exists() and (w["wow"] / "Interface" / "AddOns" / "EqVoice" / "EqVoice.toc").exists()
    assert (w["wow"] / "EqVoice.dll").exists() and reg_value(w["uninst"], "DisplayVersion", "EqVoice")
    assert setup_app.run_setup(["--silent", "--game", str(w["wow"] / "nowhere")]) == 3, "not a game folder"
    with monkeypatch.context() as m:
        m.setattr(setup_app.installer, "game_is_open", lambda _: True)
        assert setup_app.run_setup(run) == 2 and setup_app.run_uninstall(["--quiet"]) == 2
    with monkeypatch.context() as m:
        m.setattr(setup_app.installer, "writable", lambda _: False)
        m.setattr(setup_app.installer, "relaunch_as_admin", lambda *a: pytest.fail("a silent run never asks for administrator rights"))
        assert setup_app.run_setup(run) == 4
    assert setup_app.run_uninstall(["--quiet", "--keep-folder"]) == 0
    assert (w["install"] / "EqVoice.exe").exists(), "the caller deletes the folder"
    assert not (w["wow"] / "EqVoice.dll").exists() and not (w["wow"] / "Interface" / "AddOns" / "EqVoice").exists()


# ------------------------------------------------------------------------------ the "WoW: Forever" client

def test_both_games_are_served_and_both_are_left_clean(world, tmp_path):
    w, forever = world, make_forever(tmp_path / "Forever")
    rep = do_install(w, forever=forever)
    addon = forever / "Interface" / "AddOns" / "EqVoiceForever"
    assert (addon / "EqVoiceForever.toc").exists() and (w["wow"] / "Interface" / "AddOns" / "EqVoice" / "EqVoice.toc").exists()
    assert sorted(f.name for f in forever.iterdir()) == ["Interface", "Wow.exe"], "nothing but the addon goes into this client"
    assert json.loads((w["data"] / "forever" / "config.json").read_text())["bridge"]["wow_dir"] == str(forever)
    assert json.loads((w["data"] / "config.json").read_text())["bridge"]["wow_dir"] == str(w["wow"])
    assert (w["menu"] / "EqVoice.lnk").is_file(), "a way to start it: nothing in that game can"
    text = setup_app.ready_text(rep.manifest)
    assert "the way you always do" in text and "Start menu" in text
    do_install(w, forever=forever)
    assert (w["menu"] / "EqVoice.lnk").is_file()
    setup_app.uninstall(w["install"], uninstall_root=w["uninst"], run_root=w["run"], data_dir=w["data"], stop=lambda d: 0)
    assert not addon.exists() and not w["menu"].exists() and not w["install"].exists() and not (w["wow"] / "EqVoice.dll").exists()


def test_the_forever_client_alone_is_enough(world, tmp_path):
    w, forever = world, make_forever(tmp_path / "Forever")
    w["wow"] = None
    rep = do_install(w, forever=forever)
    assert rep.warnings == [] and rep.extension == [] and rep.manifest.wow_dir == "" and not (w["data"] / "config.json").exists()
    assert "the way you always do" not in setup_app.ready_text(rep.manifest)
    done = setup_app.uninstall(w["install"], uninstall_root=w["uninst"], run_root=w["run"], data_dir=w["data"], stop=lambda d: 0)
    assert "program removed" in done


def test_which_games_a_run_serves(world, tmp_path, monkeypatch):
    w, forever = world, make_forever(tmp_path / "Forever")
    for name, value in (("ROOT", w["install"]), ("REGBASE", w["base"]), ("NO_SHORTCUTS", "1"), ("DATA", w["data"])):
        monkeypatch.setenv("EQVOICE_SETUP_" + name, str(value))
    monkeypatch.setattr(setup_app, "bundled", lambda name: {"payload/EqVoice": w["payload"], "addon/EqVoice": ADDON}.get(name))
    monkeypatch.setattr(setup_app.installer, "extension_source", lambda: w["dlls"])
    for name in ("registry_wow_dirs", "common_wow_dirs"):
        monkeypatch.setattr(setup_app.installer, name, lambda: [])

    def served():
        m = setup_app.Manifest.load(w["install"] / setup_app.MANIFEST)
        return m.wow_dir, m.forever_dir
    classic = str(w["wow"])
    monkeypatch.setattr(setup_app.installer, "find_forever_dir", lambda saved="": forever)
    assert setup_app.run_setup(["--silent", "--game", classic]) == 0 and served() == (classic, ""), "a named game is the only one"
    assert setup_app.run_setup(["--silent", "--game", str(forever)]) == 0 and served() == (classic, str(forever)), "and the one it served before"
    assert setup_app.run_setup(["--silent", "--game", classic]) == 0 and served() == (classic, str(forever))
    assert setup_app.run_setup(["--silent", "--game", classic, "--game", str(tmp_path / "nowhere")]) == 3
    (w["data"] / "config.json").unlink()
    assert setup_app.run_setup(["--silent"]) == 0 and served() == ("", str(forever)), "none named: what is found, and one is enough"
    monkeypatch.setattr(setup_app.installer, "find_forever_dir", lambda saved="": None)
    assert setup_app.run_setup(["--silent"]) == 3
    setup_app.do_setup(ask=lambda: forever)
    assert served() == ("", str(forever)), "either game can be picked by hand"
    setup_app.do_setup(ask=lambda: w["wow"])
    assert served() == (classic, "")
