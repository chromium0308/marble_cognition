"""The OS window: pywebview (WebView2 on Windows), frameless, transparent, on top, sized to the current shape.

The page says how big its shape is after it has rendered it; the host then docks, sizes and rounds the window to
match. ``webview`` is passed in, so this module imports without the ``desktop`` extra and tests use a fake.
"""
from __future__ import annotations

import json
import sys
from typing import Any, Callable

from . import win_glass
from .gallery import UI

_SOLID, _CLEAR = (0x2A, 0x25, 0x22), (0, 0, 0)  # behind the transparent page: glass-strong's colour, or see-through


class _Bridge:
    """``window.pywebview.api``. Only ``send`` is public (pywebview exposes every public attribute to the page)."""

    def __init__(self, host: "WebviewWindow"):
        self._host = host

    def send(self, msg: Any) -> None:
        self._host.receive(msg)


def _hwnd_of(window) -> int:
    return window.native.Handle.ToInt64() if window.native is not None else 0


def _paint_behind(window, rgb: tuple[int, int, int]) -> None:
    """The WinForms form behind the WebView: black is what lets the blur through. Must run on the UI thread."""
    native = window.native
    if native is None or sys.platform != "win32":
        return
    from System import Action  # pythonnet, loaded by pywebview's WinForms backend
    from System.Drawing import Color

    def paint() -> None:
        native.BackColor = Color.FromArgb(255, *rgb)

    native.Invoke(Action(paint))


class WebviewWindow:
    def __init__(self, webview, os_=None, hwnd_of: Callable[[Any], int] = _hwnd_of,
                 transparency: Callable[[], bool] = win_glass.transparency_enabled, log: Callable[[str], None] = print):
        self.webview, self.os, self.hwnd_of, self.transparency, self.log = webview, os_, hwnd_of, transparency, log
        self.on_action: Callable[[dict], None] = lambda _msg: None
        self.on_closed: Callable[[], None] = lambda: None
        self.window: Any = None
        self.hwnd = 0
        self.glass = "solid"
        self._ready = False
        self._state: dict | None = None

    def create(self) -> None:
        self.window = self.webview.create_window(
            "Marble", url=(UI / "index.html").as_uri(), js_api=_Bridge(self), width=34, height=34, min_size=(1, 1),
            frameless=True, easy_drag=False, on_top=True, resizable=False, shadow=False, transparent=True)
        self.window.events.loaded += self._loaded
        self.window.events.closed += self._closed

    def _loaded(self) -> None:
        try:
            self.hwnd = self.hwnd_of(self.window)
            self.glass = win_glass.apply_glass(self.os, self.hwnd, self.transparency())
            _paint_behind(self.window, _CLEAR if self.glass == "acrylic" else _SOLID)
        except Exception as e:  # the look must never stop the agent: fall back to the solid glass
            self.log(f"[glass] no blur: {type(e).__name__}: {e}")
            self.glass = "solid"
        self.log(f"[glass] {self.glass}")
        self._ready = True
        self._eval(f"window.marble.setGlass({json.dumps(self.glass)})")
        if self._state is not None:
            self.render(self._state)
        self._eval("window.marble.resize()")

    def _closed(self) -> None:
        self._ready = False
        self.on_closed()

    def _eval(self, script: str) -> None:
        if not self._ready:
            return
        try:
            self.window.evaluate_js(script)
        except Exception as e:  # the window is closing
            self.log(f"[glass] {type(e).__name__}: {e}")

    # --- desktop.sink.Window ----------------------------------------------------------------------------------------
    def render(self, state: dict) -> None:
        self._state = state
        self._eval(f"window.marble.render({json.dumps(state)})")

    def toggle_why(self) -> None:
        self._eval("window.marble.toggleWhy()")

    def focused(self) -> bool:
        return bool(self.hwnd) and self.os is not None and self.os.foreground() == self.hwnd

    def close(self) -> None:
        self._ready = False
        try:
            self.window.destroy()
        except Exception:  # already closed
            pass

    # --- from the page ---------------------------------------------------------------------------------------------
    def receive(self, msg: Any) -> None:
        if not isinstance(msg, dict):
            return
        if msg.get("kind") != "size":
            self.on_action(msg)
            return
        try:
            w, h, r = int(msg["w"]), int(msg["h"]), float(msg["r"])
        except (KeyError, TypeError, ValueError):
            return
        if self.os is None or not self.hwnd:
            try:
                self.window.resize(w, h)
            except Exception as e:
                self.log(f"[glass] resize: {e}")
            return
        scale = self.os.scale(self.hwnd)
        box = win_glass.dock(self.os.work_area(), w, h, scale)
        self.os.place(self.hwnd, box, win_glass.region_box(box[2], box[3], r, scale))
