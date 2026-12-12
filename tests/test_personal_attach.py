"""`marble --attach` (SHA-18): Marble borrows a Chrome the person already has open, without owning it.

Every test starts its own disposable Chromium (Playwright's, headless) with --remote-debugging-port on a free port and
--user-data-dir in a temp folder. Nothing here touches a real Chrome profile. Pre-registered in LEDGER.md
"Personal-Chrome-attach": denied origins get no hooks and no history; new allowed tabs learn; quit disconnects and
leaves Chrome and its tabs alive; the dedicated-profile baseline is unchanged (tests/test_personal_wiring.py,
tests/test_personal_capture.py, plus the parser checks below).
"""
from __future__ import annotations

import asyncio
import functools
import http.server
import json
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from test_personal_app import FakeWindow

from marble_cognition.personal import app
from marble_cognition.personal.capture import (
    DEFAULT_CDP_URL,
    Capture,
    EpisodeStore,
    PageHooks,
    Settings,
    attach_chrome,
    denied,
    guarded,
)

FIXTURES = Path(__file__).parent / "fixtures" / "personal"
DENY = "localhost"  # the fixture server answers on 127.0.0.1 (watched) and localhost (denied)
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
HOOKS_JS = "[typeof window.__marble_event, !!window.__marbleCaptureInstalled, !!window.__marbleActivity]"


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def port():
    handler = functools.partial(_Quiet, directory=str(FIXTURES))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1]
    httpd.shutdown()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _targets(cdp: str) -> list[dict]:
    return [t for t in json.load(NO_PROXY.open(cdp + "/json/list", timeout=2)) if t.get("type") == "page"]


def _browser(pw) -> str:
    """Playwright's Chromium, else an installed Chrome, else any preinstalled Playwright Chromium."""
    found = [pw.chromium.executable_path, shutil.which("google-chrome"), shutil.which("chromium"),
             *sorted(map(str, Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers"))
                         .glob("chromium-*/chrome-linux64/chrome")))]
    for exe in found:
        if exe and Path(exe).is_file():
            return exe
    pytest.skip("no Chromium or Chrome to start")


class Chrome:
    """A disposable Chromium the 'person' started themselves, with remote debugging on."""

    def __init__(self, executable: str, profile: Path, urls: list[str]):
        self.cdp = f"http://127.0.0.1:{_free_port()}"
        args = [executable, "--headless=new", f"--remote-debugging-port={self.cdp.rsplit(':', 1)[1]}",
                f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", "--no-proxy-server"]
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            args.append("--no-sandbox")  # containers run as root
        # headless takes one start URL; the other tabs are opened the way the person would, outside Marble
        self.proc = subprocess.Popen(args + urls[:1], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 20
        while time.monotonic() < end:
            try:
                NO_PROXY.open(self.cdp + "/json/version", timeout=1)
                break
            except OSError:
                time.sleep(0.1)
        else:
            self.stop()
            pytest.skip("disposable Chromium didn't open its debugging port")
        for url in urls[1:]:
            self.open_tab(url)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def open_tab(self, url: str) -> None:
        """The person opens a tab themselves: not through Marble's connection."""
        req = urllib.request.Request(f"{self.cdp}/json/new?{url}", method="PUT")
        NO_PROXY.open(req, timeout=2)

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait(10)


def with_chrome(urls):
    """Run ``body(pw, chrome, base)`` against a fresh disposable Chromium opened on ``urls`` (relative paths)."""

    def run(body, port, tmp_path):
        async def main():
            from playwright.async_api import async_playwright

            base = f"http://127.0.0.1:{port}"
            async with async_playwright() as pw:
                chrome = Chrome(_browser(pw), tmp_path / "chrome-profile",
                                [u.format(base=base, port=port) for u in urls])
                try:
                    await body(pw, chrome, base)
                finally:
                    chrome.stop()

        asyncio.run(main())

    return run


async def until(pred, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = pred()
        if asyncio.iscoroutine(got):
            got = await got
        if got:
            return got
        await asyncio.sleep(0.05)
    raise AssertionError("timed out")


async def page_at(context, needle):
    return await until(lambda: next((p for p in context.pages if needle in p.url), None))


async def borrow(pw, chrome, tmp_path, on_activity=lambda page, kind: None):
    """What `marble --attach` sets up: connection, per-tab hooks, capture and the activity watch."""
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "home" / "settings.json").write_text(json.dumps({"deny_origins": [DENY]}), encoding="utf-8")
    context = await attach_chrome(pw, chrome.cdp)
    store = EpisodeStore(tmp_path / "home")
    hooks = PageHooks(context, Settings(deny_origins=[DENY]))
    cap = Capture(context, store, hooks=hooks)
    await app.watch_activity(context, on_activity, hooks)
    await cap.start()
    await hooks.start()
    return context, store, hooks


# --- denied origins: no hooks, no history ----------------------------------------------------------------------------
def test_denied_origin_gets_no_hooks_and_no_history(port, tmp_path):
    async def body(pw, chrome, base):
        activity = []
        context, store, hooks = await borrow(pw, chrome, tmp_path, lambda page, kind: activity.append(page.url))
        mine = await page_at(context, "127.0.0.1")
        bank = await page_at(context, "localhost")
        await bank.wait_for_load_state()
        # the tab that was already open on a denied site: nothing of Marble's in it
        assert await bank.evaluate(HOOKS_JS) == ["undefined", False, False]
        await bank.click("#save")
        await bank.fill("#customer", "Ada")
        await bank.locator("#customer").blur()
        await bank.goto(f"http://localhost:{port}/next.html")
        assert await bank.evaluate(HOOKS_JS) == ["undefined", False, False]
        # the watched tab works as usual, secrets still redacted
        assert await mine.evaluate(HOOKS_JS) == ["function", True, True]
        await mine.click("#save")
        await mine.fill("#pw", "hunter2")
        await mine.locator("#pw").blur()
        await until(lambda: any(e.kind == "click" for e in store.events()))
        await until(lambda: any(e.kind == "input" for e in store.events()))
        # a watched tab that moves to a denied site: the scripts check again and stay out
        await mine.goto(f"http://localhost:{port}/form.html")
        assert (await mine.evaluate(HOOKS_JS))[1:] == [False, False]
        await mine.click("#ember1234")
        await asyncio.sleep(0.5)
        origins = {e.origin for e in store.events()}
        assert origins == {base}, origins
        assert not [u for u in activity if "localhost" in u]
        assert bank not in hooks.hooked
        raw = (tmp_path / "home" / "events.jsonl").read_text(encoding="utf-8")
        assert "localhost" not in raw and "hunter2" not in raw
        await context.browser.close()

    with_chrome(["{base}/form.html", "http://localhost:{port}/form.html"])(body, port, tmp_path)


# --- tabs the person opens after Marble attached -------------------------------------------------------------------
def test_new_allowed_tab_learns_and_new_denied_tab_does_not(port, tmp_path):
    async def body(pw, chrome, base):
        context, store, hooks = await borrow(pw, chrome, tmp_path)
        chrome.open_tab(f"http://localhost:{port}/form.html")
        chrome.open_tab(f"{base}/next.html")
        fresh = await page_at(context, "next.html")
        await fresh.wait_for_load_state()
        await until(lambda: fresh in hooks.hooked)
        await hooks.settle()
        await until(lambda: fresh.evaluate("!!window.__marbleCaptureInstalled"))
        await fresh.click("button")
        click = (await until(lambda: [e for e in store.events() if e.kind == "click"]))[-1]
        assert click.origin == base and click.target.name == "Close panel"
        navs = [e for e in store.events() if e.kind == "navigate" and e.url.endswith("/next.html")]
        assert navs and navs[0].tab_id == click.tab_id
        denied_tab = await page_at(context, "localhost")
        await denied_tab.wait_for_load_state()
        assert await denied_tab.evaluate(HOOKS_JS) == ["undefined", False, False]
        assert {e.origin for e in store.events()} == {base}
        await context.browser.close()

    with_chrome(["about:blank"])(body, port, tmp_path)


# --- quit: disconnect only ------------------------------------------------------------------------------------------
def _attach_agent(pw, chrome, tmp_path, stop):
    seen = {}
    (tmp_path / "home").mkdir(exist_ok=True)
    task = asyncio.ensure_future(app.agent(pw, FakeWindow(), tmp_path / "home", stop, app.real_parts(),
                                           ready=lambda marble: seen.setdefault("marble", marble),
                                           cdp_url=chrome.cdp))
    return task, seen


def test_quit_disconnects_and_leaves_chrome_and_its_tabs_open(port, tmp_path):
    async def body(pw, chrome, base):
        before = sorted(t["url"] for t in _targets(chrome.cdp))
        task, seen = _attach_agent(pw, chrome, tmp_path, threading.Event())
        marble = await until(lambda: seen.get("marble"))
        # Marble has something to undo in the page: Ctrl+Z is armed
        other = await attach_chrome(pw, chrome.cdp)
        page = await page_at(other, "form.html")
        await until(lambda: page.evaluate("!!window.__marbleActivity"))
        await page.evaluate("window.__marbleUndoArmed = true")
        marble.on_action({"kind": "quit"})
        await asyncio.wait_for(task, 10)
        assert chrome.alive()
        assert sorted(t["url"] for t in _targets(chrome.cdp)) == before  # no tab closed, none opened
        assert await page.evaluate("window.__marbleUndoArmed") is False  # the page's own Ctrl+Z again
        await page.evaluate("window.__keys = []; document.addEventListener('keydown', e => __keys.push(e.code))")
        await page.keyboard.press("Alt+KeyL")  # Marble's "do it now" key: the page's own again too
        assert "KeyL" in await page.evaluate("window.__keys")
        await page.reload()
        assert await page.evaluate(HOOKS_JS) == ["undefined", False, False]  # nothing left behind
        await other.browser.close()
        assert chrome.alive()

    with_chrome(["{base}/form.html", "{base}/next.html"])(body, port, tmp_path)


def test_chrome_quitting_ends_the_attached_agent(port, tmp_path):
    async def body(pw, chrome, base):
        task, seen = _attach_agent(pw, chrome, tmp_path, threading.Event())
        await until(lambda: seen.get("marble"))
        chrome.stop()
        await asyncio.wait_for(task, 10)

    with_chrome(["{base}/form.html"])(body, port, tmp_path)


# --- the default stays the dedicated profile ----------------------------------------------------------------------
def test_attach_is_opt_in_and_defaults_to_this_computers_port_9222():
    default = app.parser().parse_args([])
    assert default.attach is False and default.home == app.HOME
    attach = app.parser().parse_args(["--attach"])
    assert attach.attach and attach.cdp_url == DEFAULT_CDP_URL == app.DEFAULT_CDP_URL == "http://127.0.0.1:9222"
    assert app.parser().parse_args(["--attach", "--cdp-url", "http://127.0.0.1:9333"]).cdp_url.endswith(":9333")


def test_run_without_attach_opens_the_dedicated_profile(tmp_path):
    """`marble` with no flag still goes through open_chrome(profile) and never attach_chrome."""
    calls = []

    class Args:
        home, no_tray, attach, cdp_url = tmp_path, True, False, DEFAULT_CDP_URL

    async def fake_agent(pw, window, home, stop, parts, ready=None, cdp_url="unset"):
        calls.append(cdp_url)

    original = app.agent
    app.agent = fake_agent
    try:
        class Webview:
            def start(self, fn):
                fn()

        class Window:
            on_closed = None

            def __init__(self, *a, **k):
                pass

            def create(self):
                pass

            def close(self):
                pass

        original_window = app.WebviewWindow
        app.WebviewWindow = Window
        try:
            assert app.run(Args(), Webview(), parts=app.Parts(None, None, None, None), os_=object()) == 0
            Args.attach = True
            assert app.run(Args(), Webview(), parts=app.Parts(None, None, None, None), os_=object()) == 0
        finally:
            app.WebviewWindow = original_window
    finally:
        app.agent = original
    assert calls == [None, DEFAULT_CDP_URL]


def test_attach_refuses_a_chrome_on_another_computer():
    async def main():
        with pytest.raises(ValueError, match="this computer"):
            await attach_chrome(None, "http://192.168.1.20:9222")

    asyncio.run(main())


def test_guard_matches_the_python_deny_rule():
    """The in-page origin check and capture.denied agree (exercised in a page by the tests above)."""
    js = guarded("window.__ran = true;", ["bank.example", "https://pay.example/"])
    assert '["bank.example", "https://pay.example/"]' in js and "window.__ran = true;" in js
    assert denied("https://app.bank.example", ["bank.example"]) and not denied("https://notbank.example", ["bank.example"])
