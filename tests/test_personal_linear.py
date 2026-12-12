"""Marble Personal on a Linear-like page: ProseMirror-style contenteditable editors and role=option menus.

Local fixture only (tests/fixtures/personal/linear/new_issue.html); the real Linear is never contacted.
"""
from __future__ import annotations

import asyncio
import functools
import http.server
import threading
import time
from pathlib import Path

import pytest

from marble_cognition.personal.act import perform
from marble_cognition.personal.capture import Capture, EpisodeStore
from marble_cognition.personal.contracts import Step, Target

FIXTURES = Path(__file__).parent / "fixtures" / "personal" / "linear"
PAGE = "/new_issue.html"


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture(scope="module")
def server():
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(_Quiet, directory=str(FIXTURES)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def run(body):
    """Run `body(browser)` on headless Chrome in a fresh event loop."""

    async def main():
        from playwright.async_api import async_playwright

        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(channel="chrome", headless=True)
            except Exception as e:  # pragma: no cover
                pytest.skip(f"Chrome can't launch: {e}")
            try:
                await body(browser)
            finally:
                await browser.close()

    asyncio.run(main())


async def watched(browser, server, tmp_path):
    context = await browser.new_context()
    store = EpisodeStore(tmp_path)
    cap = Capture(context, store)
    await cap.start()
    page = await context.new_page()
    await page.goto(server + PAGE)
    await page.click("#open-new")
    return context, store, page


async def settle(store, n_kinds, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        evs = store.events()
        if len(evs) >= n_kinds:
            return evs
        await asyncio.sleep(0.05)
    return store.events()


def inputs(store):
    return [e for e in store.events() if e.kind == "input"]


def test_title_and_description_captured_once_on_focusout(server, tmp_path):
    async def body(browser):
        context, store, page = await watched(browser, server, tmp_path)
        await page.click("#title")
        await page.keyboard.type("Login button broken")  # many keystrokes, no events yet
        await asyncio.sleep(0.3)
        assert inputs(store) == []
        await page.click("#desc")  # focus leaves the title
        await page.keyboard.type("Steps: open the app")
        await page.click("#priority-btn")  # focus leaves the description
        await asyncio.sleep(0.3)
        evs = inputs(store)
        assert [(e.target.role, e.target.name, e.value, e.value_class) for e in evs] == [
            ("textbox", "Issue title", "Login button broken", "text"),
            ("textbox", "Add description…", "Steps: open the app", "text"),
        ]
        assert evs[0].target.selector == 'div[aria-label="Issue title"]'
        await context.close()

    run(body)


def test_unchanged_text_is_not_sent_again(server, tmp_path):
    async def body(browser):
        context, store, page = await watched(browser, server, tmp_path)
        await page.click("#title")
        await page.keyboard.type("Once")
        await page.click("#desc")
        await page.click("#title")  # refocus, change nothing, leave again
        await page.click("#desc")
        await page.click("#title")
        await page.keyboard.press("End")
        await page.keyboard.type("!")  # a real change is sent again
        await page.click("#desc")
        await asyncio.sleep(0.3)
        assert [e.value for e in inputs(store)] == ["Once", "Once!"]
        # focusing and leaving the untouched description sent nothing
        assert not [e for e in inputs(store) if e.target.name == "Add description…"]
        await context.close()

    run(body)


def test_secret_looking_editor_is_never_recorded(server, tmp_path):
    async def body(browser):
        context, store, page = await watched(browser, server, tmp_path)
        await page.click("#secret-note")
        await page.keyboard.type("hunter2-correct-horse")
        await page.click("#title")
        await asyncio.sleep(0.3)
        assert "hunter2" not in repr(store.events())
        await context.close()

    run(body)


def test_flush_before_cmd_enter_and_before_clicks(server, tmp_path):
    async def body(browser):
        context, store, page = await watched(browser, server, tmp_path)
        await page.click("#title")
        await page.keyboard.type("Ship it")
        await page.keyboard.press("Control+Enter")  # creates the issue; input must precede the key
        await asyncio.sleep(0.4)
        kinds = [(e.kind, e.key) for e in store.events() if e.kind in ("input", "key")]
        assert kinds == [("input", None), ("key", "Ctrl+Enter")]
        assert await page.locator("#issues li").count() == 1
        await context.close()

    run(body)


def test_option_picks_and_buttons_are_captured_with_names(server, tmp_path):
    async def body(browser):
        context, store, page = await watched(browser, server, tmp_path)
        await page.click("#priority-btn")
        await page.get_by_role("option", name="High").click()
        await page.click("#labels-btn")
        await page.get_by_role("option", name="Bug").click()
        await page.get_by_role("button", name="Create issue").click()
        await asyncio.sleep(0.3)
        clicks = [(e.target.role, e.target.name) for e in store.events() if e.kind == "click"]
        assert clicks == [("button", "New issue"), ("button", "Priority"), ("option", "High"),
                          ("button", "Labels"), ("option", "Bug"), ("button", "Create issue")]
        await context.close()

    run(body)


def test_clicking_inside_an_editor_is_not_an_action(server, tmp_path):
    async def body(browser):
        context, store, page = await watched(browser, server, tmp_path)
        await page.click("#title")
        await page.click("#desc")
        await asyncio.sleep(0.2)
        assert [e.kind for e in store.events() if e.kind == "click"] == ["click"]  # only "New issue"
        await context.close()

    run(body)


# --- acting -----------------------------------------------------------------------------------------------------
def editor_step(name, value):
    return Step(kind="input", target=Target(role="textbox", name=name), value=value)


def test_act_fills_both_editors_and_undo_restores_text(server):
    async def body(browser):
        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(server + PAGE)
        await page.click("#open-new")
        await page.fill("#title", "Old title")  # something to restore
        undo_title = await perform(page, editor_step("Issue title", "New title"))
        undo_desc = await perform(page, editor_step("Add description…", "Some description"))
        assert await page.inner_text("#title") == "New title"
        assert await page.inner_text("#desc") == "Some description"
        await undo_desc()
        await undo_title()
        assert await page.inner_text("#title") == "Old title"
        assert (await page.inner_text("#desc")).strip() == ""
        await context.close()

    run(body)


def test_act_refuses_a_secret_editor(server):
    async def body(browser):
        from marble_cognition.personal.act import ActError

        context = await browser.new_context()
        page = await context.new_page()
        await page.goto(server + PAGE)
        await page.click("#open-new")
        # a password input is refused; the Card number editor has no learned value in a routine anyway
        with pytest.raises(ActError):
            await perform(page, Step(kind="input", target=Target(role="textbox", name="Password"), value="x"))
        await context.close()

    run(body)


def test_captured_new_issue_run_replays_on_a_fresh_page(server, tmp_path):
    async def body(browser):
        # 1. the person creates an issue
        context, store, page = await watched(browser, server, tmp_path)
        await page.click("#title")
        await page.keyboard.type("Crash on save")
        await page.click("#desc")
        await page.keyboard.type("It crashes when saving twice")
        await page.click("#priority-btn")
        await page.get_by_role("option", name="High").click()
        await page.click("#labels-btn")
        await page.get_by_role("option", name="Bug").click()
        await page.get_by_role("button", name="Create issue").click()
        await asyncio.sleep(0.4)
        assert await page.locator("#issues li").count() == 1
        events = [e for e in store.events() if e.kind in ("click", "input")]
        await context.close()

        # 2. Steps built from the captured events
        steps = [Step(kind=e.kind, target=e.target, value=e.value if e.kind == "input" else None) for e in events]
        assert [s.kind for s in steps] == ["click", "input", "input", "click", "click", "click", "click", "click"]

        # 3. replayed on a fresh page load (a clean context: nothing is watching)
        fresh = await browser.new_context()
        page2 = await fresh.new_page()
        await page2.goto(server + PAGE)
        assert await page2.locator("#issues li").count() == 0
        for s in steps:
            await perform(page2, s)
        items = await page2.locator("#issues li").all_inner_texts()
        assert items == ["Crash on save | It crashes when saving twice | Backlog | High | Bug"]
        await fresh.close()

    run(body)
