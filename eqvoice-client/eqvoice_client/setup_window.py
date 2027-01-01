"""The installer's window, the same one EqUpdater's installer has (its Bubbles skin): the sea, rising bubbles that pop under the pointer, a yellow
percentage and a pill-shaped bar. Plain Tk. The work runs in its own thread and talks to the window through a queue; the window asks nothing."""
from __future__ import annotations

import logging
import queue
import random
import threading
import tkinter as tk
from pathlib import Path
from typing import Optional

from . import installer, setup_app

log = logging.getLogger("eqvoice.setup")

WIDTH, HEIGHT = 480, 270
BACKGROUND = Path(__file__).resolve().parent / "setup_art" / "setup-bg.png"          # cut from the Bubbles skin by tools/make_app_art.py
ICON = Path(__file__).resolve().parent / "ui" / "eqvoice.ico"
SEA, YELLOW, YELLOW_LIGHT, INK, TEXT = "#081a35", "#eec626", "#f5d650", "#1d1400", "#f6f3ea"
TRACK, TRACK_EDGE, BUBBLE, SHADOW = "#0d2a55", "#3f6ea8", "#8fc4ee", "#020a1a"
BAR_LEFT, BAR_RIGHT, BAR_Y, BAR_HEIGHT = 60, 420, 196, 26
FRAME_MS, BUBBLES = 30, 22


def pill(left: float, right: float, height: float) -> tuple:
    """The end points of a round-capped line that draws a stadium from ``left`` to ``right``."""
    r = height / 2
    return left + r, max(left + r, right - r)


def eased(shown: float, target: float) -> float:
    """The next value on screen: it glides to what is really done, and creeps on while a step takes long, never reaching 100% before the work has."""
    if target < 1:
        target = max(target, min(0.97, shown + 0.0015))
    return min(target, shown + max((target - shown) * 0.12, 0.004)) if target > shown else shown


class SetupWindow:
    def __init__(self, root: tk.Tk):
        self.root, self.events = root, queue.Queue()
        self.target, self.shown, self.code, self.finished = 0.0, 0.0, setup_app.EXIT_FAILED, False
        self.pending: Optional[tuple] = None
        root.title("EqVoice")
        root.resizable(False, False)
        root.configure(bg=SEA)
        try:
            root.iconbitmap(default=str(ICON))
        except tk.TclError:
            log.debug("no window icon", exc_info=True)
        root.geometry("%dx%d+%d+%d" % (WIDTH, HEIGHT, (root.winfo_screenwidth() - WIDTH) // 2, (root.winfo_screenheight() - HEIGHT) // 2))
        c = self.canvas = tk.Canvas(root, width=WIDTH, height=HEIGHT, bg=SEA, highlightthickness=0, bd=0)
        c.pack()
        if BACKGROUND.is_file():
            self._image = tk.PhotoImage(master=root, file=str(BACKGROUND))          # kept: Tk drops an unreferenced image
            c.create_image(0, 0, image=self._image, anchor="nw")
        self.bubbles = [self._bubble(random.uniform(0, HEIGHT)) for _ in range(BUBBLES)]
        self.title = self._shadowed(WIDTH / 2, 56, "Installing EqVoice", ("Segoe UI", 17, "bold"), TEXT)
        self.percent = self._shadowed(WIDTH / 2, 138, "0%", ("Segoe UI", 38, "bold"), YELLOW)
        for height, colour in ((BAR_HEIGHT, TRACK_EDGE), (BAR_HEIGHT - 4, TRACK)):
            inset = (BAR_HEIGHT - height) / 2
            x0, x1 = pill(BAR_LEFT + inset, BAR_RIGHT - inset, height)
            c.create_line(x0, BAR_Y, x1, BAR_Y, width=height, capstyle="round", fill=colour, tags="bar")
        self.fill = c.create_line(0, 0, 0, 0, width=BAR_HEIGHT - 8, capstyle="round", fill=YELLOW, state="hidden", tags="bar")
        self.status = self._shadowed(WIDTH / 2, 236, "Starting…", ("Segoe UI", 10), TEXT)
        c.bind("<Motion>", self._pop)
        self._tick()

    def _shadowed(self, x, y, text, font, colour) -> tuple:
        return tuple(self.canvas.create_text(x + dx, y + dy, text=text, font=font, fill=fill, width=WIDTH - 60, justify="center")
                     for dx, dy, fill in ((1, 2, SHADOW), (0, 0, colour)))

    def _say(self, items: tuple, text: str) -> None:
        for item in items:
            self.canvas.itemconfigure(item, text=text)

    def _bubble(self, y) -> list:
        x, r = random.uniform(0, WIDTH), random.uniform(2.5, 9)
        return [self.canvas.create_oval(x - r, y - r, x + r, y + r, outline=BUBBLE, width=1), x, y, r, random.uniform(0.35, 1.3)]

    def _place(self, b: list) -> None:
        item, x, y, r, _speed = b
        self.canvas.coords(item, x - r, y - r, x + r, y + r)

    def _pop(self, event) -> None:
        for b in self.bubbles:
            if (b[1] - event.x) ** 2 + (b[2] - event.y) ** 2 <= (b[3] + 6) ** 2:
                b[1], b[2] = random.uniform(0, WIDTH), HEIGHT + random.uniform(10, 80)
                self._place(b)

    def _tick(self) -> None:
        while not self.events.empty():
            kind, *rest = self.events.get()
            if kind == "step":
                self.target = max(self.target, min(1.0, rest[0]))
                self._say(self.status, rest[1])
            elif kind == "quit":
                self.code = setup_app.EXIT_OK
                self.root.destroy()
                return
            else:
                self.target, self.pending = 1.0, tuple(rest)
        for b in self.bubbles:
            b[2] -= b[4]
            if b[2] + b[3] < 0:
                b[1], b[2] = random.uniform(0, WIDTH), HEIGHT + random.uniform(0, 40)
            self._place(b)
        if not self.finished:
            self.shown = eased(self.shown, self.target)
            self._say(self.percent, "%d%%" % int(self.shown * 100 + 1e-6))
            if self.shown > 0:
                x0, x1 = pill(BAR_LEFT + 4, BAR_LEFT + 4 + (BAR_RIGHT - BAR_LEFT - 8) * self.shown, BAR_HEIGHT - 8)
                self.canvas.coords(self.fill, x0, BAR_Y, max(x1, x0 + 0.1), BAR_Y)
                self.canvas.itemconfigure(self.fill, state="normal")
            if self.pending and (self.shown >= 1 or self.pending[0] != setup_app.EXIT_OK):
                self._finish(*self.pending)
        self.root.after(FRAME_MS, self._tick)

    def _finish(self, code: int, title: str, text: str) -> None:
        """The last page: what happened, in words, and one yellow button."""
        self.finished, self.code = True, code
        c = self.canvas
        for item in self.percent + self.status + tuple(c.find_withtag("bar")):
            c.itemconfigure(item, state="hidden")
        self._say(self.title, title)
        self._shadowed(WIDTH / 2, 128, text, ("Segoe UI", 11), TEXT)
        x0, x1 = pill(180, 300, 40)
        c.create_line(x0, 222, x1, 222, width=40, capstyle="round", fill=YELLOW_LIGHT, tags="done")
        face = c.create_line(x0, 222, x1, 222, width=38, capstyle="round", fill=YELLOW, activefill=YELLOW_LIGHT, tags="done")
        c.create_text(240, 222, text="Done", font=("Segoe UI", 11, "bold"), fill=INK, tags="done")
        c.tag_bind("done", "<Enter>", lambda _e: (c.itemconfigure(face, fill=YELLOW_LIGHT), c.configure(cursor="hand2")))
        c.tag_bind("done", "<Leave>", lambda _e: (c.itemconfigure(face, fill=YELLOW), c.configure(cursor="")))
        c.tag_bind("done", "<Button-1>", lambda _e: self.root.destroy())
        self.root.bind("<Return>", lambda _e: self.root.destroy())
        self.root.bind("<Escape>", lambda _e: self.root.destroy())


def _work(events: queue.Queue, stopped: threading.Event, games: list) -> None:
    def step(fraction: float, text: str) -> None:
        events.put(("step", fraction, text))

    def wait_for_close(wow: Path) -> None:
        while installer.game_is_open(wow):
            step(0.02, "Close WoW, and this goes on by itself.")
            if stopped.wait(1.0):
                raise SystemExit(setup_app.EXIT_GAME_OPEN)

    try:
        rep = setup_app.do_setup(games, ask=lambda: installer.pick_folder("Choose the folder that contains WoW.exe"), step=step, wait_for_close=wait_for_close)
        events.put(("end", setup_app.EXIT_OK, "EqVoice is ready", "\n\n".join(rep.warnings) or setup_app.ready_text(rep.manifest)))
    except setup_app.SetupError as e:
        log.error("%s", e)
        events.put(("end", e.code, "EqVoice was not installed", str(e)))
    except SystemExit:                                        # a copy with administrator rights goes on instead of this one
        events.put(("quit",))
    except Exception as e:                                                                          # noqa: BLE001
        log.exception("setup failed")
        events.put(("end", setup_app.EXIT_FAILED, "EqVoice was not installed", "%s: %s" % (type(e).__name__, e)))


def run(games: list = ()) -> int:
    root = tk.Tk()
    window, stopped = SetupWindow(root), threading.Event()
    worker = threading.Thread(target=_work, args=(window.events, stopped, games), name="setup")
    worker.start()
    root.mainloop()
    stopped.set()                                             # closed early: a copy in progress is finished, not cut off
    worker.join()
    return window.code
