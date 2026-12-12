"""The OS window, without opening one: docking and region maths, the acrylic/strong-glass choice, the pywebview host
driven through a fake ``webview`` module, and the ``marble-glass`` command."""
from __future__ import annotations

import json
import sys
import threading

import pytest

from marble_cognition.browser import app as demo_app
from marble_cognition.desktop import app as glass_app
from marble_cognition.desktop import win_glass
from marble_cognition.desktop.host import WebviewWindow


# --- pure parts ----------------------------------------------------------------------------------------------------
def test_the_window_docks_bottom_right_with_the_space_4_inset():
    assert win_glass.dock((0, 0, 1920, 1040), 360, 280) == (1544, 744, 360, 280)
    assert win_glass.dock((0, 0, 2880, 1560), 360, 280, scale=1.5) == (2316, 1116, 540, 420)


def test_a_shape_taller_than_the_screen_is_capped_to_the_work_area():
    x, y, w, h = win_glass.dock((0, 0, 800, 500), 440, 900)
    assert (y, h) == (16, 468)


def test_the_region_rounds_28px_corners_and_pills():
    assert win_glass.region_box(360, 280, 28, 1.0) == (0, 0, 361, 281, 56, 56)
    assert win_glass.region_box(540, 420, 28, 1.5) == (0, 0, 541, 421, 84, 84)
    assert win_glass.region_box(30, 30, 999, 1.0) == (0, 0, 31, 31, 30, 30)  # the dot stays a circle


def test_if_windows_keeps_the_window_bigger_than_the_shape_the_corner_stays_docked_and_clipped():
    region = win_glass.region_box(30, 30, 999, 1.0)
    assert win_glass.anchor((1874, 994, 30, 30), (30, 30), region) == ((1874, 994), region)
    # the page is anchored to the window's bottom-right, so the clip moves there too
    assert win_glass.anchor((1874, 994, 30, 30), (120, 40), region) == ((1784, 984), (90, 10, 121, 41, 30, 30))


def test_the_tint_is_packed_as_abgr():
    assert win_glass.gradient(0x2A, 0x25, 0x22, 0x40) == 0x4022252A


class FakeOS:
    def __init__(self, acrylic=True, backdrop=True):
        self.ok = {"acrylic": acrylic, "backdrop": backdrop}
        self.calls: list[tuple] = []
        self.front = 0

    def acrylic(self, hwnd, tint):
        self.calls.append(("acrylic", hwnd))
        return self.ok["acrylic"]

    def backdrop(self, hwnd):
        self.calls.append(("backdrop", hwnd))
        return self.ok["backdrop"]

    def scale(self, hwnd):
        return 1.0

    def work_area(self):
        return (0, 0, 1920, 1040)

    def place(self, hwnd, box, region):
        self.calls.append(("place", box, region))

    def foreground(self):
        return self.front


@pytest.mark.parametrize("acrylic,backdrop,transparency,expected,tried", [
    (True, True, True, "acrylic", ["acrylic"]),
    (False, True, True, "acrylic", ["acrylic", "backdrop"]),  # the backdrop only if the accent fails
    (False, False, True, "solid", ["acrylic", "backdrop"]),
    (True, True, False, "solid", []),  # Windows "Transparency effects" is off
])
def test_acrylic_first_then_backdrop_then_glass_strong(acrylic, backdrop, transparency, expected, tried):
    os_ = FakeOS(acrylic, backdrop)
    assert win_glass.apply_glass(os_, 7, transparency) == expected
    assert [c[0] for c in os_.calls] == tried


def test_no_windows_no_effect():
    assert win_glass.apply_glass(None, 7, True) == "solid"
    if sys.platform != "win32":
        assert win_glass.system() is None and win_glass.transparency_enabled() is False


def test_transparency_setting_is_read_from_the_registry_value():
    assert win_glass.transparency_enabled(read=lambda: 1) is True
    assert win_glass.transparency_enabled(read=lambda: 0) is False

    def missing():
        raise OSError

    assert win_glass.transparency_enabled(read=missing) is True  # Windows' default is on


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_win32_calls_work_on_a_window_that_is_never_shown():
    import ctypes
    from ctypes import wintypes

    os_ = win_glass.system()
    create = ctypes.windll.user32.CreateWindowExW
    create.restype = wintypes.HWND
    hwnd = create(0, "STATIC", "marble test", 0x80000000, 0, 0, 50, 50, None, None, None, None)  # WS_POPUP, not visible
    try:
        assert win_glass.apply_glass(os_, hwnd, True) == "acrylic"
        box = win_glass.dock(os_.work_area(), 360, 280, os_.scale(hwnd))
        os_.place(hwnd, box, win_glass.region_box(box[2], box[3], 28, os_.scale(hwnd)))
        rect, region = wintypes.RECT(), wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
        assert (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top) == box
        assert ctypes.windll.user32.GetWindowRgnBox(wintypes.HWND(hwnd), ctypes.byref(region)) == 3  # COMPLEXREGION
        assert not ctypes.windll.user32.IsWindowVisible(wintypes.HWND(hwnd))
    finally:
        ctypes.windll.user32.DestroyWindow(wintypes.HWND(hwnd))


# --- the pywebview host --------------------------------------------------------------------------------------------
class Event(list):
    def __iadd__(self, fn):
        self.append(fn)
        return self

    def fire(self):
        for fn in self:
            fn()


class FakeWindow:
    def __init__(self, webview, kwargs):
        self.webview, self.kwargs = webview, kwargs
        self.scripts: list[str] = []
        self.destroyed = False
        self.native = None
        self.events = type("E", (), {})()
        self.events.loaded, self.events.closed = Event(), Event()

    def evaluate_js(self, script):
        self.scripts.append(script)
        self.webview.on_script(self, script)

    def destroy(self):
        self.destroyed = True

    def resize(self, w, h):
        self.scripts.append(f"resize {w} {h}")


class FakeWebview:
    def __init__(self, on_script=lambda w, s: None, after_load=lambda w: None):
        self.windows: list[FakeWindow] = []
        self.on_script, self.after_load = on_script, after_load

    def create_window(self, title, **kwargs):
        self.windows.append(FakeWindow(self, {"title": title, **kwargs}))
        return self.windows[-1]

    def start(self, func=None, **kwargs):
        window = self.windows[0]
        window.events.loaded.fire()
        self.after_load(window)
        if func:
            thread = threading.Thread(target=func)
            thread.start()
            thread.join(60)


def test_the_window_is_frameless_on_top_transparent_and_loads_the_local_ui():
    webview = FakeWebview()
    host = WebviewWindow(webview, os_=FakeOS())
    host.create()
    kw = webview.windows[0].kwargs
    assert kw["frameless"] and kw["on_top"] and kw["transparent"] and not kw["resizable"]
    assert kw["url"].startswith("file:") and kw["url"].endswith("index.html")
    assert kw["min_size"] == (1, 1)  # pywebview's default would not let the 30px dot exist


def test_state_waits_for_the_page_and_the_size_message_docks_and_rounds_the_window():
    webview, os_ = FakeWebview(), FakeOS()
    host = WebviewWindow(webview, os_=os_, hwnd_of=lambda w: 7, transparency=lambda: True)
    host.create()
    window = webview.windows[0]
    host.render({"kind": "presence", "variant": "dot"})
    assert window.scripts == []
    window.events.loaded.fire()
    assert any('setGlass("acrylic")' in s for s in window.scripts)
    assert any(s.startswith("window.marble.render(") and json.loads(s[len("window.marble.render("):-1])["variant"] == "dot" for s in window.scripts)
    api = window.kwargs["js_api"]
    api.send({"kind": "size", "w": 360, "h": 280, "r": 28})
    assert os_.calls[-1] == ("place", (1544, 744, 360, 280), (0, 0, 361, 281, 56, 56))


def test_other_messages_reach_the_sink_and_focus_is_the_foreground_window():
    webview, os_ = FakeWebview(), FakeOS()
    host = WebviewWindow(webview, os_=os_, hwnd_of=lambda w: 7, transparency=lambda: False)
    got = []
    host.on_action = got.append
    host.create()
    webview.windows[0].events.loaded.fire()
    webview.windows[0].kwargs["js_api"].send({"kind": "accept"})
    assert got == [{"kind": "accept"}]
    assert host.focused() is False
    os_.front = 7
    assert host.focused() is True


# --- the command ----------------------------------------------------------------------------------------------------
def test_marble_glass_takes_every_marble_demo_flag():
    def flags(parser):
        return {o for a in parser._actions for o in a.option_strings}

    captured = []
    original = demo_app.argparse.ArgumentParser.parse_args

    def grab(self, *a, **k):
        captured.append(self)
        raise SystemExit(0)

    demo_app.argparse.ArgumentParser.parse_args = grab
    try:
        with pytest.raises(SystemExit):
            demo_app.main([])
    finally:
        demo_app.argparse.ArgumentParser.parse_args = original
    missing = flags(captured[0]) - flags(glass_app.parser()) - {"--smoke"}
    assert not missing
    assert {"--in-page", "--gallery", "--screenshots"} <= flags(glass_app.parser())


def test_runtime_parts_mirror_marble_demo(tmp_path):
    args = glass_app.parser().parse_args(["--teach", "--trust", "--trust-file", str(tmp_path / "t.json"),
                                          "--learned-dir", str(tmp_path), "--user", "sam"])
    desk, case, parts = glass_app.runtime_parts(args)
    assert (desk, case) == ("purchase", "P-104")
    assert parts["user_id"] == "sam" and parts["teach"] is not None and parts["trust"] is not None


def test_the_command_runs_the_agent_with_the_glass_window_and_quits(tmp_path):
    """The whole wiring with a fake webview: the agent thread opens the desk (headless), pushes a state to the window,
    and Quit from the window ends the run and closes it."""
    pytest.importorskip("playwright")

    def on_script(window, script):
        if script.startswith("window.marble.render("):
            window.kwargs["js_api"].send({"kind": "quit"})

    webview = FakeWebview(on_script=on_script)
    args = glass_app.parser().parse_args(["--desk", "invoice", "--out", str(tmp_path), "--no-tray"])
    headless = lambda pw: pw.chromium.launch(channel="chrome", headless=True)  # noqa: E731
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(glass_app.run(args, webview=webview, launch=headless,
                                                                        os_=FakeOS())))
    thread.start()
    thread.join(90)
    assert result == [0] and webview.windows[0].destroyed
    assert any("window.marble.render(" in s for s in webview.windows[0].scripts)


def test_screenshots_flag_needs_no_window(tmp_path):
    result: list[int] = []
    thread = threading.Thread(target=lambda: result.append(
        glass_app.main(["--gallery", "--screenshots", str(tmp_path)])))
    thread.start()
    thread.join(90)
    assert result == [0] and (tmp_path / "gallery.png").exists()
