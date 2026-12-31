"""Run a small page of JavaScript in a real (headless) Edge or Chrome and get its answer back as JSON.

The page is served, and its result posted back, by a tiny local web server, so nothing needs a debugging protocol or an extra package.
It is served over http (not opened from disk) because a page from disk has no origin: browsers refuse an audio worklet from it.
Scripts are embedded in the page, which is what ``page()`` does.
"""
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from eqvoice_client import browser

UI = Path(__file__).resolve().parents[1] / "eqvoice_client" / "ui"


def available() -> bool:
    return browser.find_browser() is not None


def page(script: str, scripts=("voicemodel.js",)) -> str:
    """An HTML page that runs ``script`` after the named UI files. ``script`` calls ``done(value)`` with something JSON-able."""
    embedded = "\n".join("<script>\n%s\n</script>" % (UI / s).read_text(encoding="utf-8") for s in scripts)
    return ("<!doctype html><meta charset='utf-8'><title>harness</title>\n" + embedded + "\n<script>\n"
            "const done = (v) => fetch('http://127.0.0.1:' + location.hash.slice(1) + '/r', {method: 'POST', mode: 'no-cors', body: JSON.stringify(v)});\n"
            "window.addEventListener('error', (e) => done({error: String(e.message)}));\n"
            "window.addEventListener('unhandledrejection', (e) => done({error: String(e.reason)}));\n"
            + script + "\n</script>")


class HiddenDesktop:
    """A Windows desktop of its own, for a browser with a real window that is kept hidden, as the program keeps its voice engine: a page in such a window
    is treated differently from one in a headless browser. Nothing shows up, or takes the focus, on the screen of whoever runs the tests."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w
        self.ct, self.w, self.user = ctypes, w, ctypes.WinDLL("user32", use_last_error=True)
        self.name = "eqvoice-test-%d" % os.getpid()
        self.user.CreateDesktopW.restype = w.HANDLE
        self.user.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.c_void_p]
        self.handle = self.user.CreateDesktopW(self.name, None, None, 0, 0x10000000, None)            # GENERIC_ALL
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())

    def start(self, args) -> None:
        ct, w = self.ct, self.w

        class Startup(ct.Structure):
            _fields_ = [("cb", w.DWORD), ("r1", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR), ("n", w.DWORD * 8), ("show", w.WORD), ("r2", w.WORD),
                        ("r3", ct.c_void_p), ("std", w.HANDLE * 3)]

        class Process(ct.Structure):
            _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]

        si, pi, kernel = Startup(), Process(), ct.WinDLL("kernel32", use_last_error=True)
        si.cb, si.desktop = ct.sizeof(si), "WinSta0\\" + self.name
        line = ct.create_unicode_buffer(subprocess.list2cmdline([str(a) for a in args]))
        if not kernel.CreateProcessW(None, line, None, None, False, 0, None, None, ct.byref(si), ct.byref(pi)):
            raise ct.WinError(ct.get_last_error())
        for h in (pi.thread, pi.process):
            kernel.CloseHandle(w.HANDLE(h))

    def hide_windows(self) -> None:
        proto = self.ct.WINFUNCTYPE(self.w.BOOL, self.w.HWND, self.w.LPARAM)

        def each(hwnd, _):
            if self.user.IsWindowVisible(self.w.HWND(hwnd)):
                self.user.ShowWindow(self.w.HWND(hwnd), 0)
            return True
        self.user.EnumDesktopWindows(self.w.HANDLE(self.handle), proto(each), 0)

    def close(self) -> None:
        self.user.CloseDesktop(self.w.HANDLE(self.handle))


def run_hidden(html: str, timeout: float = 60.0):
    """``run``, in a window that is hidden the way the program hides its voice engine's (Windows only)."""
    desk = HiddenDesktop()
    try:
        return run(html, timeout, desk=desk)
    finally:
        desk.close()


def run(html: str, timeout: float = 90.0, args=(), desk=None):
    got = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            got["r"] = json.loads(self.rfile.read(n) or b"null")
            self.send_response(204)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tmp = Path(tempfile.mkdtemp(prefix="eqvoice-edge-"))
    url = "http://127.0.0.1:%d/#%d" % (srv.server_address[1], srv.server_address[1])
    if desk is not None:
        (tmp / "profile").mkdir()
        desk.start(browser.build_args(browser.find_browser(), url, tmp / "profile", fake_media=True, mute=True))
        try:
            end = time.time() + timeout
            while "r" not in got and time.time() < end:
                desk.hide_windows()
                time.sleep(0.05)
        finally:
            browser.stop_profile(tmp / "profile")
            srv.shutdown()
            shutil.rmtree(tmp, ignore_errors=True)
        return answer(got)
    proc = subprocess.Popen([str(browser.find_browser()), "--headless=new", "--disable-gpu", "--no-first-run", "--autoplay-policy=no-user-gesture-required",
                             "--user-data-dir=%s" % (tmp / "profile"), *args, url],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + timeout
        while "r" not in got and time.time() < end:
            time.sleep(0.2)
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
        srv.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)         # the browser profile: tens of megabytes, and a test run makes hundreds
    return answer(got)


def answer(got: dict):
    if "r" not in got:
        raise TimeoutError("the page never answered")
    if isinstance(got["r"], dict) and "error" in got["r"] and len(got["r"]) == 1:
        raise RuntimeError("the page failed: %s" % got["r"]["error"])
    return got["r"]
