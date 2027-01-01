"""The installer, and the uninstaller. The installer asks nothing.

``EqVoice-Setup.exe`` carries the program, the addon and the game extension inside it and, in one go:

  1. finds the game folder (``--game``, a saved one, the registry, the usual places; a folder chooser opens only if none of them has it) and, if the
     game is open, waits until it is closed: the game holds the files that have to be replaced
  2. ends a running EqVoice (an upgrade) and puts the program into %LOCALAPPDATA%\\Programs\\EqVoice
  3. puts the addon and the extension (EqVoice.dll, and ClassicAPI.dll if the game has none) into the game, and switches the addon on for every character
  4. registers the program in Settings > Apps, so it can be uninstalled

It finds the "WoW: Forever" client too, and one of the two games is enough. That one gets only its addon, and EqVoice a shortcut in the Start menu,
because nothing in that game can start it.

Nothing is set to start with Windows, and an entry that an older EqVoice left there is removed. EqVoice.dll starts the program when the game starts, and
the program ends when the game does. An upgrade keeps the player's settings and deletes the logs
of earlier versions. Setup itself writes no log.

``--silent --game <folder>`` is how EqUpdater runs it: no window, and the exit code says how it went (EXIT_*). With ``--game`` (either client) no other
game is looked for, but one that an earlier setup served is kept up to date. ``EQVOICE_SETUP_*`` environment variables
point the exe's own test at scratch folders.

``EqVoice.exe --uninstall`` (what Settings > Apps runs) takes it all away again: the program, the addon, the extension, the bridge files in the game's
CustomData, the registry entries; it asks whether to keep the settings. ``--quiet`` asks nothing and keeps them.

The functions take every path and registry location as an argument so that the tests can run the whole thing in a scratch folder and a scratch registry
key without touching the real ones.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from . import __version__, browser, installer, procs
from .config import remove_old_logs

log = logging.getLogger("eqvoice.setup")

TITLE = "EqVoice"
BUILD_LABEL = "EqVoice %s" % __version__
APP_KEY = "EqVoice"
EXE_NAME = "EqVoice.exe"
MANIFEST = "install.json"
UNINSTALL_ROOT = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
RUN_ROOT = r"Software\Microsoft\Windows\CurrentVersion\Run"
MODS = ("nampower.dll", "ClassicAPI.dll", "EqVoice.dll")                  # without these the game gives EqVoice neither files nor name lookups
EXIT_OK, EXIT_FAILED, EXIT_GAME_OPEN, EXIT_NO_GAME, EXIT_DENIED = 0, 1, 2, 3, 4      # EqUpdater reads these (equpdater/core/program_mod.py)


class SetupError(Exception):
    """In words a player can read, with the exit code that says the same to EqUpdater."""

    def __init__(self, text: str, code: int = EXIT_FAILED):
        super().__init__(text)
        self.code = code


# ------------------------------------------------------------------------------------------------- where things go

def default_install_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "Programs" / "EqVoice"


def default_data_dir() -> Path:
    from .config import default_home
    return Path(default_home())


def start_menu_dir() -> Path:
    """For the shortcut that starts EqVoice for the Forever client. (1.12 starts it by itself; EqVoice 1.0 had shortcuts here too.)"""
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "EqVoice"


def missing_mods(wow: Path) -> List[str]:
    """The mods the game must start with that are missing from its folder, or are there but not listed in dlls.txt (so never loaded)."""
    wow = Path(wow)
    listed = ""
    try:
        listed = (wow / "dlls.txt").read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        pass
    out = []
    for dll in MODS:
        if dll == "ClassicAPI.dll" and (wow / "Mods" / dll).is_file() and not (wow / dll).is_file():
            continue  # launcher-owned copy: do not assume its loading configuration
        if not (wow / dll).exists():
            out.append("%s (not in the game folder)" % dll)
        elif listed and dll.lower() not in listed:
            out.append("%s (in the folder, but dlls.txt does not load it)" % dll)
    return out


def mods_text(missing: List[str]) -> str:
    return ("The game does not load everything EqVoice needs yet: %s. Start it with a launcher that brings these (EqUpdater or the OctoWoW launcher)."
            % ", ".join(missing))


# ------------------------------------------------------------------------------------------------- the manifest

@dataclass
class Manifest:
    version: str
    install_dir: str
    wow_dir: str = ""
    addon_dir: str = ""
    start_menu: str = ""                           # the folder of the shortcut, if there is one
    forever_dir: str = ""
    data_dir: str = ""
    time: float = 0.0

    def save(self, path: Path) -> None:
        path.write_text(json.dumps(self.__dict__, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> Optional["Manifest"]:
        try:
            d = json.loads(Path(path).read_text(encoding="utf-8"))
            return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})
        except (OSError, ValueError, TypeError, KeyError):
            return None


# ------------------------------------------------------------------------------------------------- windows pieces

def _winreg():
    import winreg
    return winreg


def remove_autostart(run_root: str = RUN_ROOT) -> bool:
    """Take away the "start with Windows" entry an older EqVoice made. Nothing makes one now."""
    try:
        w = _winreg()
        with w.OpenKey(w.HKEY_CURRENT_USER, run_root, 0, w.KEY_SET_VALUE) as k:
            w.DeleteValue(k, APP_KEY)
        return True
    except OSError:
        return False


def write_registration(manifest: Manifest, uninstall_root: str = UNINSTALL_ROOT) -> None:
    """The Settings > Apps entry (current user: no administrator needed). EqVoice.dll reads InstallLocation from it to start the program."""
    w = _winreg()
    exe = str(Path(manifest.install_dir) / EXE_NAME)
    with w.CreateKeyEx(w.HKEY_CURRENT_USER, uninstall_root + "\\" + APP_KEY, 0, w.KEY_WRITE) as k:
        for name, value in (("DisplayName", "EqVoice"), ("DisplayVersion", manifest.version), ("Publisher", "EqVoice"),
                            ("InstallLocation", manifest.install_dir), ("DisplayIcon", exe), ("URLInfoAbout", "https://github.com/Equadis/EqVoice"),
                            ("UninstallString", '"%s" --uninstall' % exe), ("QuietUninstallString", '"%s" --uninstall --quiet' % exe)):
            w.SetValueEx(k, name, 0, w.REG_SZ, value)
        w.SetValueEx(k, "NoModify", 0, w.REG_DWORD, 1)
        w.SetValueEx(k, "NoRepair", 0, w.REG_DWORD, 1)
        size = sum(f.stat().st_size for f in Path(manifest.install_dir).rglob("*") if f.is_file())
        w.SetValueEx(k, "EstimatedSize", 0, w.REG_DWORD, size // 1024)


def remove_registration(uninstall_root: str = UNINSTALL_ROOT, run_root: str = RUN_ROOT) -> None:
    w = _winreg()
    try:
        w.DeleteKey(w.HKEY_CURRENT_USER, uninstall_root + "\\" + APP_KEY)
    except OSError:
        pass
    remove_autostart(run_root)


def registered_manifest_dir(uninstall_root: str = UNINSTALL_ROOT) -> Optional[Path]:
    """Where an earlier install says it lives, or None."""
    w = _winreg()
    try:
        with w.OpenKey(w.HKEY_CURRENT_USER, uninstall_root + "\\" + APP_KEY) as k:
            return Path(w.QueryValueEx(k, "InstallLocation")[0])
    except OSError:
        return None


def make_shortcut(link: Path, target: Path) -> bool:
    """A .lnk through Windows' own scripting object (no extra package)."""
    link.parent.mkdir(parents=True, exist_ok=True)
    script = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut('%s'); $s.TargetPath = '%s'; $s.WorkingDirectory = '%s'; $s.Save()"
              % tuple(str(p).replace("'", "''") for p in (link, target, target.parent)))
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        log.exception("no shortcut")
    return link.exists()


def remove_shortcuts(menu_dir: Path) -> bool:
    """EqVoice's folder in the Start menu, if it is that."""
    if not (Path(menu_dir) / "EqVoice.lnk").is_file():
        return False
    shutil.rmtree(menu_dir, ignore_errors=True)
    return True


# ------------------------------------------------------------------------------------------------- processes

def stop_running(install_dir: Path, wait_s: float = 8.0, signal_name: str = procs.STOP_EVENT) -> int:
    """End every EqVoice.exe that runs from ``install_dir``: a program that is running cannot be replaced or removed. It is asked first, so that it
    leaves the voice properly; one that does not answer (1.0 cannot) is ended with its hidden browser. Returns how many were running."""
    here = os.path.normcase(os.path.abspath(str(install_dir)))
    running = [procs.Process(pid) for pid, path in procs.find(EXE_NAME)
               if pid not in (os.getpid(), os.getppid()) and path and os.path.normcase(os.path.dirname(path)) == here]
    if not running:
        return 0
    ask = procs.StopSignal(signal_name)
    try:
        ask.ask()
        end = time.monotonic() + wait_s
        while time.monotonic() < end and any(p.alive() for p in running):
            time.sleep(0.1)
        for p in running:
            if p.alive():
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                p.alive(5.0)
    finally:
        ask.close(take_back=True)
        for p in running:
            p.close()
    return len(running)


def _retry(what: Callable[[], object], seconds: float = 8.0) -> None:
    """An antivirus that is still reading a new file holds it for a moment."""
    end = time.monotonic() + seconds
    while True:
        try:
            what()
            return
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.4)


def _put_program(payload: Path, install_dir: Path, extra: dict) -> None:
    """The new program folder in place of the old one: it is complete before the old one is moved away, and the old one comes back if that fails."""
    new, old = install_dir.with_name(install_dir.name + ".new"), install_dir.with_name(install_dir.name + ".old")
    for d in (new, old):
        shutil.rmtree(d, ignore_errors=True)
    install_dir.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(payload, new, copy_function=shutil.copyfile)
    for name, data in extra.items():
        (new / name).write_bytes(data)
    had = install_dir.exists()
    if had:
        _retry(lambda: os.replace(install_dir, old))
    try:
        _retry(lambda: os.replace(new, install_dir))
    except OSError:
        if had:
            os.replace(old, install_dir)
        raise
    shutil.rmtree(old, ignore_errors=True)


# ------------------------------------------------------------------------------------------------- install

@dataclass
class InstallReport:
    manifest: Manifest
    upgraded: bool = False
    addon: str = ""
    enabled: str = ""
    extension: List[str] = field(default_factory=list)
    autostart_removed: bool = False
    warnings: List[str] = field(default_factory=list)

    def words(self) -> str:
        return "; ".join(["EqVoice %s %s" % (self.manifest.version, "updated" if self.upgraded else "installed"), self.addon, self.enabled,
                          "game files written: %s" % (", ".join(self.extension) or "none")]
                         + (["the old start-with-Windows entry removed"] if self.autostart_removed else []) + self.warnings)


def tidy_data(data: Path) -> None:
    """Give back the disk space EqVoice does not need: the logs earlier versions wrote and the hidden browser's caches. The settings stay."""
    remove_old_logs(data)
    browser.trim_home(data)


def _save_game(data: Path, folder: Path) -> None:
    """The game's folder is the one thing the program would otherwise have to look for."""
    try:
        data.mkdir(parents=True, exist_ok=True)
        cfgfile = data / "config.json"
        cfg = json.loads(cfgfile.read_text(encoding="utf-8")) if cfgfile.exists() else {}
        cfg.setdefault("bridge", {})["wow_dir"] = str(folder)
        cfgfile.write_text(json.dumps(cfg, indent=2, sort_keys=True), encoding="utf-8")
    except (OSError, ValueError, TypeError) as e:
        log.warning("could not save the game folder in the settings: %s", e)


def install(payload: Path, install_dir: Path, wow: Optional[Path], forever: Optional[Path] = None, *, addon_src: Optional[Path] = None, extension_src: Optional[Path] = None,
            forever_src: Optional[Path] = None, hub_txt: Optional[Path] = None, uninstall_root: str = UNINSTALL_ROOT, run_root: str = RUN_ROOT, menu_dir: Optional[Path] = None,
            data_dir: Optional[Path] = None, registry: bool = True, stop: Callable[[Path], int] = stop_running,
            step: Callable[[float, str], None] = lambda fraction, text: None) -> InstallReport:
    """Put EqVoice in place, for the 1.12 game in ``wow``, the Forever client in ``forever``, or both. ``payload`` is the folder of the program to
    install. Raises SetupError if it cannot. ``step`` hears how far it is."""
    install_dir, payload = Path(install_dir), Path(payload)
    if not (payload / EXE_NAME).is_file():
        raise SetupError("The setup file is damaged: EqVoice.exe is missing from it. Download it again.")
    if wow is not None and installer.game_is_open(wow):
        raise SetupError("Close WoW first: it is using the files that have to be replaced.", EXIT_GAME_OPEN)
    data = Path(data_dir or default_data_dir())
    rep = InstallReport(Manifest(__version__, str(install_dir), wow_dir=str(wow or ""), forever_dir=str(forever or ""), data_dir=str(data), time=time.time()),
                        upgraded=(install_dir / EXE_NAME).exists())
    step(0.05, "Getting ready…")
    stop(install_dir)
    step(0.15, "Copying EqVoice…")
    extra = {"VERSION": ("%s\n" % BUILD_LABEL).encode()}
    if hub_txt is not None and Path(hub_txt).exists():
        extra["hub.txt"] = Path(hub_txt).read_bytes()
    try:
        _put_program(payload, install_dir, extra)
    except OSError as e:
        raise SetupError("EqVoice could not be copied to %s: %s." % (install_dir, e.strerror or e), EXIT_DENIED if isinstance(e, PermissionError) else EXIT_FAILED) from e
    tidy_data(data)
    try:
        step(0.65, "Adding it to the game…")
        if wow is not None:
            rep.extension = installer.install_extension(wow, extension_src)
            res = installer.install_addon(wow, addon_src)
            rep.addon, rep.manifest.addon_dir = res.words(), str(res.folder)
        if forever is not None:
            res = installer.install_addon(forever, forever_src, installer.FOREVER_ADDON)
            rep.addon = "; ".join(filter(None, (rep.addon, res.words())))
    except installer.InstallError as e:
        raise SetupError(str(e), EXIT_GAME_OPEN if e.in_use else EXIT_DENIED if e.permission else EXIT_FAILED) from e
    step(0.9, "Finishing…")
    if wow is not None:
        rep.enabled = installer.enable_addon(wow).words()
        missing = missing_mods(wow)
        if missing:
            rep.warnings.append(mods_text(missing))
        _save_game(data, wow)
    if forever is not None:
        _save_game(data / "forever", forever)
    if not browser.find_browser(None):
        rep.warnings.append("EqVoice needs Microsoft Edge or Google Chrome to carry the voice, and neither was found. Install Edge.")
    if menu_dir is not None:
        remove_shortcuts(Path(menu_dir))
        if forever is not None and make_shortcut(Path(menu_dir) / "EqVoice.lnk", install_dir / EXE_NAME):
            rep.manifest.start_menu = str(menu_dir)
    rep.manifest.save(install_dir / MANIFEST)
    if registry:
        write_registration(rep.manifest, uninstall_root)
        rep.autostart_removed = remove_autostart(run_root)
    step(1.0, "Done.")
    return rep


READY = ("Start WoW the way you always do. EqVoice starts with it and closes with it.\n"
         "The first time, a short setup in the game helps you with your microphone.")
READY_FOREVER = ("For WoW: Forever, start the game and then EqVoice, from the Start menu. It closes with the game.\n"
                 "If the game is open now, restart it once.")


def ready_text(m: Manifest) -> str:
    return "\n\n".join(text for text, folder in ((READY, m.wow_dir), (READY_FOREVER, m.forever_dir)) if folder)


# ------------------------------------------------------------------------------------------------- uninstall

def uninstall(install_dir: Path, *, keep_data: bool = True, uninstall_root: str = UNINSTALL_ROOT, run_root: str = RUN_ROOT,
              menu_dir: Optional[Path] = None, data_dir: Optional[Path] = None, stop: Callable[[Path], int] = stop_running,
              delete_install_dir: bool = True) -> List[str]:
    """Take EqVoice away. Returns what was done, as lines. Raises SetupError, with nothing changed, while the game holds EqVoice's file. The install
    folder is removed last and, if it holds the running uninstaller, after this program has ended (``delete_install_dir`` False leaves it to the
    caller). A folder without EqVoice's own install record is never removed: it is somebody's download or build folder."""
    install_dir = Path(install_dir)
    done: List[str] = []
    m = Manifest.load(install_dir / MANIFEST)
    if m and m.wow_dir:
        if installer.game_is_open(Path(m.wow_dir)):
            raise SetupError("Close WoW first: it is using EqVoice's files.", EXIT_GAME_OPEN)
        try:
            if installer.remove_extension(Path(m.wow_dir)):
                done.append("EqVoice.dll removed from the game")
        except OSError as e:
            raise SetupError("EqVoice.dll could not be removed from your game folder: %s." % (e.strerror or e), EXIT_DENIED) from e
    stop(install_dir)
    remove_registration(uninstall_root, run_root)
    done.append("registry entries removed")
    menu = Path(menu_dir) if menu_dir is not None else (Path(m.start_menu) if m and m.start_menu else None)
    if menu is not None and remove_shortcuts(menu):
        done.append("Start menu folder removed")
    if m and m.addon_dir and Path(m.addon_dir).exists():
        shutil.rmtree(m.addon_dir, ignore_errors=True)
        done.append("addon removed from the game: %s" % m.addon_dir)
    if m and m.forever_dir:
        addon = Path(m.forever_dir) / "Interface" / "AddOns" / installer.FOREVER_ADDON
        if addon.exists():
            shutil.rmtree(addon, ignore_errors=True)
            done.append("addon removed from the game: %s" % addon)
    if m and m.wow_dir:
        custom = Path(m.wow_dir) / "CustomData"
        n = 0
        if custom.is_dir():
            for f in custom.glob("eqvoice*.txt"):
                try:
                    f.unlink()
                    n += 1
                except OSError:
                    pass
        if n:
            done.append("%d bridge file(s) removed from the game's CustomData" % n)
    data = Path(data_dir) if data_dir is not None else (Path(m.data_dir) if m and m.data_dir else default_data_dir())
    if not keep_data and data.exists():
        shutil.rmtree(data, ignore_errors=True)
        done.append("settings removed")
    else:
        tidy_data(data)
    if delete_install_dir and m is not None:
        shutil.rmtree(install_dir, ignore_errors=True)
        if install_dir.exists():
            _delete_later(install_dir)
            done.append("program folder will be removed in a moment")
        else:
            done.append("program removed")
    return done


def _delete_later(path: Path) -> None:
    """A running program cannot delete its own folder: a small command waits for it to end and does it."""
    cmd = 'for /l %%i in (1,1,20) do (ping -n 2 127.0.0.1 >nul & rmdir /s /q "%s" 2>nul & if not exist "%s" exit)' % (path, path)
    try:
        subprocess.Popen("cmd /d /c " + cmd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), cwd=os.environ.get("TEMP") or None,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    except OSError:
        log.exception("could not schedule the removal of %s", path)


# ------------------------------------------------------------------------------------------------- the programs

def bundled(name: str) -> Optional[Path]:
    """Something that setup carries inside itself (PyInstaller's folder), or that a build left in dist/ (a source run)."""
    for base in (installer.bundle_dir(), Path(__file__).resolve().parent.parent.parent / "dist"):
        if base is not None and (Path(base) / name).exists():
            return Path(base) / name
    return None


def _games(argv: list) -> list:
    """The folders named with ``--game``, which may be there twice."""
    return [folder for name, folder in zip(argv, argv[1:]) if name == "--game" and folder]


def _saved_game(data: Path) -> str:
    try:
        return str(json.loads((data / "config.json").read_text(encoding="utf-8")).get("bridge", {}).get("wow_dir", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def _named_games(games: Sequence[str], root: Path) -> tuple:
    """(1.12 folder, Forever folder) for the folders given, and for the other client the one that the EqVoice in ``root`` was installed for."""
    wow = next((Path(g) for g in games if installer.is_wow_dir(g)), None)
    forever = next(filter(None, map(installer.forever_dir, games)), None)
    if len([g for g in (wow, forever) if g]) < len(games):
        return None, None
    before = Manifest.load(root / MANIFEST)
    if before is not None:
        wow = wow or (Path(before.wow_dir) if before.wow_dir and installer.is_wow_dir(before.wow_dir) else None)
        forever = forever or installer.forever_dir(before.forever_dir)
    return wow, forever


def do_setup(games: Sequence[str] = (), ask: Optional[Callable[[], Optional[Path]]] = None, step: Callable[[float, str], None] = lambda f, t: None,
             wait_for_close: Optional[Callable[[Path], None]] = None) -> InstallReport:
    """The whole installation, for the window and for the silent run. ``ask`` chooses the game folder when it cannot be found; ``wait_for_close``
    returns once the game is closed (a silent run has neither: it says so with its exit code)."""
    env = os.environ
    reg_base = env.get("EQVOICE_SETUP_REGBASE")                                       # tests: a scratch key instead of the real ones
    data = Path(env.get("EQVOICE_SETUP_DATA") or default_data_dir())
    payload = bundled("payload/EqVoice") or bundled("EqVoice")
    if payload is None:
        raise SetupError("This setup file is damaged: EqVoice is missing from it. Please download it again.")
    root = Path(env.get("EQVOICE_SETUP_ROOT") or default_install_dir())
    if games:
        wow, forever = _named_games(games, root)
    else:
        step(0.0, "Looking for your game…")
        forever = installer.find_forever_dir(_saved_game(data / "forever"))

        def choose() -> Optional[Path]:
            nonlocal forever
            folder = ask()
            forever = installer.forever_dir(folder)
            return None if forever else folder
        wow = installer.find_wow_dir(_saved_game(data), ask=choose if ask is not None and forever is None else None)
    if wow is None and forever is None:
        raise SetupError("EqVoice needs your game folder, the one with WoW.exe. Nothing was installed.", EXIT_NO_GAME)
    if wow is not None and wait_for_close is not None:
        wait_for_close(wow)
    served = [folder for folder in (wow, forever) if folder is not None]
    for folder in served:
        if not installer.writable(folder):
            if ask is not None and not installer.is_admin() and installer.relaunch_as_admin(          # Windows asks; EqVoice does not
                    [arg for g in served for arg in ("--game", str(g))]):
                raise SystemExit(EXIT_OK)
            raise SetupError("Windows does not let EqVoice write into your game folder:\n%s" % folder, EXIT_DENIED)
    rep = install(payload, root, wow, forever, hub_txt=bundled("payload/hub.txt"), addon_src=bundled("addon/EqVoice"),
                  forever_src=bundled("addon/" + installer.FOREVER_ADDON), registry=not env.get("EQVOICE_SETUP_NO_REGISTRY"),
                  uninstall_root=(reg_base + r"\Uninstall") if reg_base else UNINSTALL_ROOT, run_root=(reg_base + r"\Run") if reg_base else RUN_ROOT,
                  menu_dir=None if env.get("EQVOICE_SETUP_NO_SHORTCUTS") else start_menu_dir(), data_dir=data, step=step)
    log.info("%s", rep.words())
    return rep


def run_setup(argv: Optional[list] = None) -> int:
    """What a double-click on EqVoice-Setup.exe does; ``--silent`` does the same without a window."""
    argv = list(argv or [])
    games = _games(argv) or list(filter(None, [os.environ.get("EQVOICE_SETUP_WOW")]))
    if "--silent" not in argv and not os.environ.get("EQVOICE_SETUP_SILENT"):
        from .setup_window import run
        return run(games)
    try:
        do_setup(games)
        return EXIT_OK
    except SetupError as e:
        log.error("%s", e)
        return e.code


def run_uninstall(argv: Optional[list] = None) -> int:
    """What Settings > Apps (``EqVoice.exe --uninstall``) runs. ``--quiet`` asks nothing; ``--keep-folder`` leaves the program's folder to the caller,
    who can delete it as soon as this program has ended (EqUpdater does)."""
    argv = list(argv or [])
    quiet = "--quiet" in argv or bool(os.environ.get("EQVOICE_SETUP_SILENT"))
    me = Path(sys.executable).resolve().parent if installer.frozen() else None
    root = Path(os.environ.get("EQVOICE_SETUP_ROOT") or me or default_install_dir())
    reg_base = os.environ.get("EQVOICE_SETUP_REGBASE")
    if not quiet and not installer.ask_yes_no(TITLE, "Remove %s from this PC?\n\nThe addon is taken out of your game and the program stops." % BUILD_LABEL):
        return EXIT_OK
    keep = quiet or installer.ask_yes_no(TITLE, "Keep your EqVoice settings?\n\nChoose No to delete them too.")
    try:
        done = uninstall(root, keep_data=keep, uninstall_root=(reg_base + r"\Uninstall") if reg_base else UNINSTALL_ROOT,
                         run_root=(reg_base + r"\Run") if reg_base else RUN_ROOT, delete_install_dir="--keep-folder" not in argv,
                         data_dir=Path(os.environ["EQVOICE_SETUP_DATA"]) if os.environ.get("EQVOICE_SETUP_DATA") else None)
    except SetupError as e:
        log.error("%s", e)
        if not quiet:
            installer.message(TITLE, "%s\n\nEqVoice was not removed." % e, "warn")
        return e.code
    log.info("uninstalled: %s", "; ".join(done))
    if not quiet:
        installer.message(TITLE, "EqVoice has been removed.", "info")
    return EXIT_OK
