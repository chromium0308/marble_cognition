"""`marble` wiring with fake capture and learner, plus the activity script in headless Chrome."""
from __future__ import annotations

import asyncio
import threading

import pytest

from marble_cognition.personal import app
from marble_cognition.personal.contracts import PageEvent
from test_personal_app import FakeLearner, FakeStore, FakeWindow, routine


class Context:
    def __init__(self):
        self.pages, self.closed, self.handlers, self.bindings, self.scripts = [object()], False, {}, {}, []

    def on(self, name, fn):
        self.handlers[name] = fn

    async def expose_binding(self, name, fn):
        self.bindings[name] = fn

    async def add_init_script(self, script):
        self.scripts.append(script)

    async def close(self):
        self.closed = True


class Store(FakeStore):
    def __init__(self, home=None):
        super().__init__()
        self.appended = []

    def append(self, event):
        self.appended.append(event)


class Capture:
    made = None

    def __init__(self, context, store, on_event):
        self.context, self.store, self.on_event, self.paused, self.started = context, store, on_event, False, False
        Capture.made = self

    async def start(self):
        self.started = True

    def pause(self, on=True):
        self.paused = on


def event(tab="t1"):
    return PageEvent(ts=1.0, tab_id=tab, url="https://x.test/a", origin="https://x.test", kind="click")


def test_agent_watches_learns_and_stops(tmp_path):
    context, window, stop = Context(), FakeWindow(), threading.Event()
    seen = {}

    async def open_chrome(pw, profile_dir):
        seen["profile"] = profile_dir
        return context

    async def drive():
        parts = app.Parts(open_chrome, Capture, Store, FakeLearner([routine()]))

        def ready(marble):
            seen["marble"] = marble

        task = asyncio.ensure_future(app.agent(None, window, tmp_path, stop, parts, ready=ready))
        for _ in range(100):
            await asyncio.sleep(0.02)
            if window.states:
                break
        marble, capture = seen["marble"], Capture.made
        capture.store.append(event())
        marble.on_action({"kind": "pause"})
        await asyncio.sleep(0.5)
        seen["paused"] = capture.paused
        capture.store.append(event())  # paused: not kept
        marble.on_action({"kind": "quit"})
        await asyncio.wait_for(task, 5)
        return marble, capture

    marble, capture = asyncio.run(drive())
    assert seen["profile"] == tmp_path / "chrome-profile"
    assert capture.started and seen["paused"] and context.closed
    assert [r.rule_id for r in marble.routines] == ["r1"]
    assert len(capture.store.appended) == 1
    assert "marblePersonalActivity" in context.bindings and context.scripts
    assert window.states[0]["kind"] == "presence" and window.states[0]["personal"]


def test_closing_chrome_ends_the_agent(tmp_path):
    context = Context()

    async def open_chrome(pw, profile_dir):
        return context

    async def drive():
        parts = app.Parts(open_chrome, Capture, Store, FakeLearner([]))
        task = asyncio.ensure_future(app.agent(None, FakeWindow(), tmp_path, threading.Event(), parts))
        await asyncio.sleep(0.1)
        context.handlers["close"](context)
        await asyncio.wait_for(task, 5)

    asyncio.run(drive())


def test_the_command_has_no_profiles_or_desks():
    options = {s for action in app.parser()._actions for s in action.option_strings}
    assert not options & {"--user", "--desk", "--case", "--teach", "--learn"}


def test_activity_script_reports_the_person_but_not_marble():
    async def body():
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(channel="chrome", headless=True)
            except Exception as e:
                pytest.skip(f"Chrome can't launch: {e}")
            context = await browser.new_context()
            page = await context.new_page()
            seen = []
            await app.watch_activity(context, lambda _page, kind: seen.append(kind))
            html = '<input id="a"><input id="m" data-marble-acting>'
            await page.route("http://marble.test/", lambda r: r.fulfill(content_type="text/html", body=html))
            await page.goto("http://marble.test/")
            await page.fill("#m", "marble typing")
            await page.wait_for_timeout(100)
            assert seen == []
            await page.click("#a")
            await page.keyboard.type("x")
            await page.wait_for_timeout(100)
            assert {"pointer", "key", "input"} <= set(seen)
            seen.clear()
            await page.keyboard.press("Control+z")
            await page.wait_for_timeout(100)
            assert "undo" not in seen  # not armed: the page's own undo
            await page.evaluate("window.__marbleUndoArmed = true")
            await page.keyboard.press("Control+z")
            await page.wait_for_timeout(100)
            assert seen.count("undo") == 1
            assert await page.evaluate("window.__marbleUndoArmed") is False
            await browser.close()

    asyncio.run(body())


def test_no_window_system_fails_with_a_message_not_a_traceback(tmp_path, capsys):
    class Hook:
        def __iadd__(self, handler):
            return self

    class Events:
        def __init__(self):
            self.loaded, self.closed = Hook(), Hook()

    class Window:
        events = Events()

    class NoGuiWebview:
        def create_window(self, *a, **kw):
            return Window()

        def start(self, func):
            raise RuntimeError("You must have either QT or GTK with Python extensions installed")

    args = app.parser().parse_args(["--home", str(tmp_path), "--no-tray"])
    assert app.run(args, NoGuiWebview()) == 1
    assert "can't open the Marble window" in capsys.readouterr().err
