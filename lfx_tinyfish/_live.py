"""A small local window showing every running agent's live browser as its own tile.

Served from 127.0.0.1 only, behind a random path, so other web pages cannot read the live links.
Kept free of Langflow imports so it can be tested on its own.
"""

from __future__ import annotations

import contextlib
import ctypes
import functools
import json
import os
import secrets
import subprocess
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = """<!doctype html>
<meta charset="utf-8">
<title>TinyFish live agents</title>
<style>
  body{margin:0;padding:8px;background:#111;color:#eee;font:13px system-ui,sans-serif}
  #grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:8px}
  .tile{border:1px solid #333;border-radius:8px;overflow:hidden;background:#1b1b1b}
  .name{display:flex;justify-content:space-between;gap:8px;padding:5px 8px;white-space:nowrap}
  .name span:first-child{overflow:hidden;text-overflow:ellipsis}
  .state{color:#6ee787}.done .state{color:#999}
  iframe{display:block;width:100%;aspect-ratio:16/11;border:0;background:#000}
  #term{margin:8px 0 0;padding:8px;height:130px;overflow:auto;background:#000;color:#6ee787;
        border:1px solid #333;border-radius:8px;font:12px Consolas,monospace;white-space:pre-wrap}
</style>
<div id="grid"></div>
<pre id="term">$ starting...</pre>
<script>
const grid = document.getElementById("grid"), term = document.getElementById("term"), tiles = new Map();
const spin = ".oOo", began = Date.now();
let beat = 0;
async function poll() {
  try {
    const state = await (await fetch(location.pathname + "/state", {cache: "no-store"})).json();
    for (const [id, tile] of tiles) if (!state.tiles.some(t => t.id === id)) { tile.remove(); tiles.delete(id); }
    for (const t of state.tiles) {
      let tile = tiles.get(t.id);
      if (!tile) {
        tile = document.createElement("div");
        tile.className = "tile";
        tile.innerHTML = '<div class="name"><span></span><span class="state"></span></div><iframe></iframe>';
        tile.querySelector("span").textContent = t.label;
        grid.appendChild(tile);
        tiles.set(t.id, tile);
      }
      const frame = tile.querySelector("iframe");
      if (t.link && !frame.getAttribute("src")) frame.src = t.link;
      tile.classList.toggle("done", t.done);
      tile.querySelector(".state").textContent = t.done ? "finished" : t.link ? "live" : "starting";
    }
    const running = state.tiles.some(t => !t.done);
    const seconds = Math.round((Date.now() - began) / 1000);
    const last = running ? spin[beat++ % 4] + " running " + seconds + "s" : "finished, closing...";
    term.textContent = state.log.concat(last).join(String.fromCharCode(10));
    term.scrollTop = term.scrollHeight;
  } catch (e) {}
  setTimeout(poll, 400);
}
poll();
</script>
"""

_BROWSERS = (
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Google\Chrome\Application\chrome.exe",
)
TITLE = "TinyFish live agents"
CLOSE_DELAY = 5.0
LOCK_TIMEOUT = 2.0
WIDTH, HEIGHT = 560, 560

_lock = threading.Lock()
_tiles: list[dict] = []
_log: list[str] = []
_url = ""
_last_seen = -100.0
_opened_at = -100.0
_app_window = False
_next_id = 0


def echo(text: str) -> None:
    """Print progress to the terminal running Langflow. Never raises."""
    line = f"[tinyfish {time.strftime('%H:%M:%S')}] {text}"
    try:
        print(line, flush=True)
    except UnicodeError:
        print(line.encode("ascii", "replace").decode(), flush=True)
    except OSError:
        pass


def _safe(func):
    """The pop-up is decoration: a failure in it is reported and swallowed, never passed to the run."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            echo(f"window: {func.__name__} failed, run continues: {type(exc).__name__}: {exc}")
            return None

    return wrapper


@contextlib.contextmanager
def _locked():
    """Like ``with _lock`` but gives up after a few seconds, so a stuck window can never hang a run."""
    if not _lock.acquire(timeout=LOCK_TIMEOUT):
        msg = "window lock busy"
        raise TimeoutError(msg)
    try:
        yield
    finally:
        _lock.release()


class _Handler(BaseHTTPRequestHandler):
    token = ""

    def do_GET(self) -> None:  # noqa: N802
        global _last_seen
        if self.path == f"/{self.token}":
            body, kind = PAGE.encode(), "text/html; charset=utf-8"
        elif self.path == f"/{self.token}/state":
            with _lock:
                _last_seen = time.monotonic()
                body = json.dumps({"tiles": _tiles, "log": _log[-200:]}).encode()
            kind = "application/json"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


def _serve() -> str:
    """Start the local server once and return the board's address."""
    global _url
    if not _url:
        _Handler.token = secrets.token_urlsafe(16)
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        _url = f"http://127.0.0.1:{server.server_address[1]}/{_Handler.token}"
    return _url


def _find_window(wait: float = 0.0) -> int | None:
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = wintypes.HWND
    end = time.monotonic() + wait
    while True:
        window = user32.FindWindowW(None, TITLE)
        if window or time.monotonic() >= end:
            return window
        time.sleep(0.25)


@_safe
def _pin_on_top() -> None:
    """Windows only: park the window bottom-right and keep it above the Langflow window."""
    from ctypes import wintypes

    window = _find_window(wait=15.0)
    if window:
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
        x = user32.GetSystemMetrics(0) - WIDTH - 12
        y = max(0, user32.GetSystemMetrics(1) - HEIGHT - 60)
        # topmost, show, and do not wait for the browser to answer
        user32.SetWindowPos(window, wintypes.HWND(-1), x, y, WIDTH, HEIGHT, 0x0040 | 0x4000)
        echo("window: pinned")
    else:
        echo("window: not found within 15s, left where it opened")


@_safe
def open_window(url: str) -> None:
    """Open a small window without tabs or address bar, or a normal tab if no browser for that is found."""
    global _app_window
    for path in map(os.path.expandvars, _BROWSERS):
        if os.path.isfile(path):
            # A separate profile folder makes the browser respect the window size.
            profile = os.path.join(tempfile.gettempdir(), "lfx-tinyfish-live")
            subprocess.Popen([path, f"--app={url}", f"--window-size={WIDTH},{HEIGHT}", f"--user-data-dir={profile}",
                              "--no-first-run", "--no-default-browser-check"])
            _app_window = True
            if os.name == "nt":
                threading.Thread(target=_pin_on_top, daemon=True).start()
            return
    _app_window = False
    webbrowser.open(url)


@_safe
def close_window() -> None:
    """Close the pop-up. Only the window we opened ourselves, never a normal browser."""
    from ctypes import wintypes

    if os.name != "nt" or not _app_window:
        return
    window = _find_window()
    if window:
        user32 = ctypes.windll.user32
        user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.PostMessageW(window, 0x0010, 0, 0)  # WM_CLOSE


@_safe
def _close_if_done() -> None:
    global _last_seen, _opened_at
    with _locked():
        if not _tiles or not all(t["done"] for t in _tiles):
            return
        _last_seen = _opened_at = -100.0
    close_window()


@_safe
def start(label: str) -> None:
    """Add a tile for a run that is about to begin, opening the window if it is not already up."""
    global _next_id, _opened_at
    echo("window: adding tile")
    with _locked():
        url = _serve()
        if all(t["done"] for t in _tiles):
            _tiles.clear()
            _log.clear()
        _next_id += 1
        _tiles.append({"id": _next_id, "label": label, "link": "", "done": False})
        _log.append(f"$ tinyfish agent {label}")
        now = time.monotonic()
        needs_window = now - _last_seen > 3 and now - _opened_at > 8
        if needs_window:
            _opened_at = now
    if needs_window:
        # Opened on its own thread: a slow or stuck browser launch cannot hold up the agent.
        echo("window: opening")
        threading.Thread(target=open_window, args=(url,), daemon=True).start()
    echo("window: tile ready")


def _tile(label: str) -> dict | None:
    return next((t for t in reversed(_tiles) if t["label"] == label and not t["done"]), None)


@_safe
def show(label: str, link: str) -> None:
    """Put the live browser into a tile."""
    with _locked():
        tile = _tile(label)
        if tile and link.startswith("https://"):
            tile["link"] = link


@_safe
def log(label: str, text: str) -> None:
    """Add a line to the window's terminal panel, if this run has a tile."""
    with _locked():
        if _tile(label):
            _log.append(text)


@_safe
def finish(label: str) -> None:
    """Mark a run's tile as finished, and close the window shortly after the last one."""
    with _locked():
        tile = _tile(label)
        if not tile:
            return
        tile["done"] = True
        _log.append(f"done: {label}")
        all_done = all(t["done"] for t in _tiles)
    if all_done:
        timer = threading.Timer(CLOSE_DELAY, _close_if_done)
        timer.daemon = True
        timer.start()
