# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""FHDH View: check the weekly schedule and make the file for the live server.

Drop a ScreenWriter XML: it is loaded into a local copy of the display, posters
and stills are looked up, and films without an image are listed. Then save one
file to upload on the live server.

The local server starts and stops with this app; its log is in server.log.

Run with the project's virtual environment:
    .venv\\Scripts\\pythonw.exe beta_tester\\fhdh_beta.py
"""

from __future__ import annotations

import base64
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import tkinter as tk
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
os.chdir(REPO)
sys.path.insert(0, str(REPO))

from PIL import Image

from fhdhview.core.config import settings
from fhdhview.services.posters.keys import film_key
from fhdhview.services.screenwriter.parser import parse_screenwriter_xml

PORT = 8000
BASE = f"http://127.0.0.1:{PORT}"
VENV_PY = REPO / ".venv" / "Scripts" / "python.exe"
PROFILE = HERE / ".browser-profiles" / "display-1920x1080"
LOG = HERE / "server.log"
TZ = ZoneInfo(settings.timezone)
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DISPLAY_POLL_S = 5     # the display window picks up a new schedule this fast

BG, INK, MUTED = "#dfe2e9", "#111318", "#5f6673"
IDLE, BUSY, GOOD, WARN, BAD = (
    ("#ffffff", INK), ("#fef3c7", "#78350f"), ("#dcfce7", "#166534"),
    ("#fef3c7", "#92400e"), ("#fee2e2", "#b91c1c"))
IMAGE_TYPES = (".jpg", ".jpeg", ".png", ".webp")
DROP_HINT = "Drop the ScreenWriter XML here\n\nor click to choose a file"


# ---------------------------------------------------------------- http

def request(path: str, data: bytes | None = None, content_type: str = "", timeout: float = 30):
    """Call the local server with the admin login; returns (body, headers)."""
    auth = base64.b64encode(f"app:{settings.api_password}".encode()).decode()
    headers = {"Authorization": f"Basic {auth}"}
    if content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(BASE + path, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers
    except urllib.error.HTTPError as e:
        body = e.read()
        try:
            detail = json.loads(body)["detail"]
        except (ValueError, KeyError, TypeError):
            detail = f"error {e.code}"
        raise RuntimeError(str(detail)) from e


def upload_xml(filename: str, data: bytes) -> None:
    boundary = uuid.uuid4().hex
    name = filename.replace('"', "")
    body = (f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/xml\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
    request("/admin/upload", body, f"multipart/form-data; boundary={boundary}")


def healthy() -> bool:
    try:
        with urllib.request.urlopen(BASE + "/health/", timeout=1) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- file drop

_drop_callbacks: list[object] = []


def enable_file_drop(widget: tk.Misc, on_drop) -> bool:
    """Call on_drop(list[Path]) when files are dropped from Explorer onto widget.

    Tk has no drag and drop of its own; on Windows the widget is a real window,
    so it can accept the shell's WM_DROPFILES directly. Returns False elsewhere.

    on_drop runs inside Tk's message handling and must not call tkinter (that
    corrupts tkinter's thread state and crashes Python): hand the paths to the
    UI through a queue instead.
    """
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32
    WM_DROPFILES, GWLP_WNDPROC = 0x0233, -4
    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                 wintypes.WPARAM, wintypes.LPARAM)
    user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    user32.CallWindowProcW.restype = ctypes.c_ssize_t
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT,
                                       wintypes.WPARAM, wintypes.LPARAM]
    shell32.DragQueryFileW.restype = wintypes.UINT
    shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_wchar_p, wintypes.UINT]
    shell32.DragFinish.argtypes = [ctypes.c_void_p]
    shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]

    widget.update_idletasks()
    hwnd = widget.winfo_id()
    old_proc = None

    def proc(h, msg, wp, lp):
        if msg == WM_DROPFILES:
            paths = []
            for i in range(shell32.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)):
                size = shell32.DragQueryFileW(wp, i, None, 0) + 1
                buf = ctypes.create_unicode_buffer(size)
                shell32.DragQueryFileW(wp, i, buf, size)
                paths.append(Path(buf.value))
            shell32.DragFinish(wp)
            on_drop(paths)
            return 0
        return user32.CallWindowProcW(old_proc, h, msg, wp, lp)

    callback = WNDPROC(proc)
    _drop_callbacks.append(callback)  # keep it alive: Windows calls it as long as the window exists
    old_proc = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(callback, ctypes.c_void_p))
    shell32.DragAcceptFiles(hwnd, True)
    return True


# ---------------------------------------------------------------- browser

def find_browser() -> str | None:
    candidates = [
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
    ]
    return next((c for c in candidates if Path(c).exists()), None)


# ---------------------------------------------------------------- app

class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("FHDH View")
        self.geometry("560x620")
        self.minsize(480, 540)
        self.configure(bg=BG)
        self.server: subprocess.Popen | None = None
        self.events: queue.Queue = queue.Queue()
        self.browser = find_browser()
        self.working = False
        self.loaded = False
        self.missing_titles: list[str] = []
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._pump)
        enable_file_drop(self.drop_zone, lambda paths: self.events.put(lambda: self.on_drop(paths)))
        self.run(self._startup)

    # ---- window
    def _build(self) -> None:
        s = ttk.Style(self)
        s.theme_use("clam")
        s.configure("TButton", padding=(12, 10), font=("Segoe UI", 11), background="#ffffff")
        s.configure("Main.TButton", background=INK, foreground="white", font=("Segoe UI Semibold", 11))
        s.map("Main.TButton", background=[("disabled", "#9ca3af"), ("active", "#374151")],
              foreground=[("disabled", "#e5e7eb")])
        page = tk.Frame(self, bg=BG, padx=24, pady=20)
        page.pack(fill="both", expand=True)

        self.drop_zone = tk.Label(page, justify="center", wraplength=460, font=("Segoe UI", 13),
                                  relief="solid", bd=1, height=8, cursor="hand2")
        self.drop_zone.pack(fill="x")
        self.drop_zone.bind("<Button-1>", lambda _e: self.choose())

        # the buttons first, at the bottom, so a long list never pushes them out
        self.save_btn = ttk.Button(page, text="Save file for the live server", style="Main.TButton",
                                   command=self.save)
        self.save_btn.pack(side="bottom", fill="x", pady=(8, 0))
        row = tk.Frame(page, bg=BG)
        row.pack(side="bottom", fill="x")
        self.show_btn = ttk.Button(row, text="Show display", command=self.open_display)
        self.show_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))
        self.preview_btn = ttk.Button(row, text="Preview all days", command=self.open_preview)
        self.preview_btn.pack(side="left", fill="x", expand=True, padx=4)
        self.check_btn = ttk.Button(row, text="Check images again", command=self.recheck)
        self.check_btn.pack(side="left", fill="x", expand=True, padx=(4, 0))

        self.list_title = tk.Label(page, bg=BG, fg=INK, anchor="w", justify="left", font=("Segoe UI Semibold", 12))
        self.list_title.pack(fill="x", pady=(18, 4))
        self.missing = tk.Listbox(page, font=("Segoe UI", 11), relief="flat", bd=0, bg=BG, fg=INK,
                                  highlightthickness=0, activestyle="none")
        self.missing.pack(fill="both", expand=True, pady=(0, 14))
        self.missing.bind("<Double-Button-1>", lambda _e: self.choose_image())
        self.say("Starting…", BUSY)
        self._buttons()

    def _buttons(self) -> None:
        state = "normal" if self.loaded and not self.working else "disabled"
        for b in (self.save_btn, self.show_btn, self.preview_btn, self.check_btn):
            b.configure(state=state)

    def say(self, text: str, look: tuple[str, str]) -> None:
        self.drop_zone.configure(text=text, bg=look[0], fg=look[1])

    # ---- background work; tkinter is only touched from the window's own thread
    def _pump(self) -> None:
        try:
            while True:
                self.events.get_nowait()()
        except queue.Empty:
            pass
        self.after(100, self._pump)

    def ui(self, fn, *args) -> None:
        self.events.put(lambda: fn(*args))

    def run(self, work) -> None:
        if self.working:
            return
        self.working = True
        self._buttons()

        def done() -> None:
            self.working = False
            self._buttons()

        def target() -> None:
            try:
                work()
            except Exception as e:  # noqa: BLE001
                self.ui(self.say, f"That didn't work:\n{e}\n\nDrop the file again to retry", BAD)
            finally:
                self.ui(done)
        threading.Thread(target=target, daemon=True).start()

    # ---- local server
    def _ensure_server(self) -> None:
        if healthy():
            return
        if self.server is None or self.server.poll() is not None:
            with open(LOG, "w", encoding="utf-8") as log:
                self.server = subprocess.Popen(
                    [str(VENV_PY), "-m", "uvicorn", "fhdhview.main:app", "--port", str(PORT)],
                    cwd=REPO, stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        for _ in range(60):
            if healthy():
                return
            if self.server.poll() is not None:
                break
            time.sleep(0.5)
        raise RuntimeError(f"The local server did not start. See {LOG}")

    def _startup(self) -> None:
        self._ensure_server()
        status = self._wait_for_images()
        if status["filename"]:
            self._show(status, f"Current schedule: {status['filename']}\n\n{DROP_HINT}", IDLE)
        else:
            self.ui(self.say, DROP_HINT, IDLE)

    # ---- schedule
    def _wait_for_images(self) -> dict:
        while True:
            status = json.loads(request("/admin/status")[0])
            if not status["checking"]:
                return status
            time.sleep(1)

    def _show(self, status: dict, text: str, look: tuple[str, str]) -> None:
        def update() -> None:
            self.loaded = True
            self.missing_titles = status["missing"]
            self.missing.delete(0, "end")
            for title in status["missing"]:
                self.missing.insert("end", f"•  {title}")
            n = len(status["missing"])
            self.list_title.configure(
                text=f"{n} of {status['films']} films get the Filmhuis card\n"
                     "Double-click a film to use your own image" if n
                else f"All {status['films']} films have an image ✓")
            self.say(text, look)
        self.ui(update)

    def choose(self) -> None:
        if self.working:
            return
        path = filedialog.askopenfilename(title="Choose a ScreenWriter XML",
                                          filetypes=[("ScreenWriter XML", "*.xml")])
        if path:
            self.load(Path(path))

    def on_drop(self, paths: list[Path]) -> None:
        if self.working:
            return
        xmls = [p for p in paths if p.suffix.lower() == ".xml"]
        if len(xmls) == 1:
            self.load(xmls[0])
        else:
            self.say("Drop one ScreenWriter .xml file", BAD)

    def load(self, path: Path) -> None:
        def work() -> None:
            self.ui(self.say, f"Loading {path.name}…", BUSY)
            data = path.read_bytes()
            self._ensure_server()
            upload_xml(path.name, data)
            self.ui(self.say, f"Looking for images for {path.name}…\n\nthis can take a minute or two", BUSY)
            time.sleep(1)      # the server starts looking right after the upload
            status = self._wait_for_images()
            days = sorted({s.start.date() for s in parse_screenwriter_xml(data).sessions.root})
            span = f"{days[0]:%d-%m-%Y} to {days[-1]:%d-%m-%Y}" if days else "no screenings"
            text, look = f"✓ {path.name}\n{span}", GOOD
            if datetime.now(TZ).date() not in days:
                text += "\n\nNothing on the display yet: no screenings today"
                look = WARN
            self._show(status, text, look)
        self.run(work)

    def choose_image(self) -> None:
        picked = self.missing.curselection()
        if self.working or not picked:
            return
        title = self.missing_titles[picked[0]]
        path = filedialog.askopenfilename(title=f"Choose an image for {title}",
                                          filetypes=[("Images", " ".join("*" + t for t in IMAGE_TYPES))])
        if path:
            self.add_image(title, Path(path))

    def add_image(self, title: str, path: Path) -> None:
        """Keep a person's own image for a film: wide as its still, else as its poster."""
        def work() -> None:
            if path.suffix.lower() not in IMAGE_TYPES:
                raise RuntimeError("Choose a jpg, png or webp image")
            with Image.open(path) as img:
                img.load()
                wide = img.width > img.height
            folder = Path(settings.poster_dir) / "overrides" / ("stills" if wide else "")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{film_key(title)}{path.suffix.lower()}").write_bytes(path.read_bytes())
            self._recheck()
        self.run(work)

    def recheck(self) -> None:
        self.run(self._recheck)

    def _recheck(self) -> None:
        self.ui(self.say, "Checking images…", BUSY)
        self._ensure_server()
        request("/admin/posters/refresh", b"", timeout=300)
        status = self._wait_for_images()
        self._show(status, f"✓ {status['filename']}\nimages checked at {datetime.now(TZ):%H:%M}", GOOD)

    # ---- the file for the live server
    def save(self) -> None:
        def work() -> None:
            self._ensure_server()
            data, headers = request("/admin/bundle", timeout=60)
            found = re.search(r'filename="([^"]+)"', headers.get("Content-Disposition", ""))
            self.ui(self._save_as, data, found[1] if found else "filmhuis.zip")
        self.run(work)

    def _save_as(self, data: bytes, name: str) -> None:
        path = filedialog.asksaveasfilename(
            title="Save the file for the live server", initialfile=name, defaultextension=".zip",
            initialdir=Path.home() / "Desktop", filetypes=[("Schedule with images", "*.zip")])
        if path:
            self.write_file(Path(path), data)

    def write_file(self, path: Path, data: bytes) -> None:
        try:
            path.write_bytes(data)
        except OSError as e:
            self.say(f"Could not save the file:\n{e}", BAD)
            return
        self.say(f"✓ Saved {path.name}\n\nUpload it on the live server's admin page", GOOD)

    # ---- display
    def open_display(self) -> None:
        self._open_window(f"{BASE}/info?poll={DISPLAY_POLL_S}")

    def open_preview(self) -> None:
        # with the login in the address, so the browser doesn't ask for it
        password = urllib.parse.quote(settings.api_password or "", safe="")
        self._open_window(f"{BASE.replace('://', f'://app:{password}@')}/admin/preview")

    def _open_window(self, url: str) -> None:
        if not self.browser:
            self.say("Chrome or Edge is needed to show the display", BAD)
            return
        subprocess.Popen(
            [self.browser, f"--app={url}", "--window-size=1920,1080",
             "--window-position=0,0", f"--user-data-dir={PROFILE}",
             "--no-first-run", "--no-default-browser-check"], creationflags=NO_WINDOW)

    def on_close(self) -> None:
        if self.server and self.server.poll() is None:   # only the server this app started
            subprocess.run(["taskkill", "/PID", str(self.server.pid), "/T", "/F"],
                           capture_output=True, check=False, creationflags=NO_WINDOW)
        self.destroy()


if __name__ == "__main__":
    if not VENV_PY.exists():
        sys.exit(f"Virtual environment not found at {VENV_PY}")
    App().mainloop()
