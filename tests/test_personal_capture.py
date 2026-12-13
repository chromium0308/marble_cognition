"""Marble Personal capture: headless Chrome on local fixtures. No network, no visible windows."""

from __future__ import annotations

import asyncio
import functools
import http.server
import json
import threading
import time
from pathlib import Path

import pytest

from marble_cognition.personal.capture import (
    Capture,
    EpisodeStore,
    Settings,
    denied,
    load_settings,
    open_chrome,
    strip_url,
)
from marble_cognition.personal.contracts import PageEvent, Target

FIXTURES = Path(__file__).parent / "fixtures" / "personal"


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):  # noqa: D401
        pass


@pytest.fixture(scope="module")
def server():
    handler = functools.partial(_Quiet, directory=str(FIXTURES))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


async def _launch(pw):
    try:
        return await pw.chromium.launch(channel="chrome", headless=True)
    except Exception as e:  # pragma: no cover - environment without Chrome
        pytest.skip(f"Chrome can't launch: {e}")


def session(test):
    """Run an async test body with (context, capture, store, seen) on a fresh headless Chrome."""

    def wrapper(server, tmp_path):
        async def main():
            from playwright.async_api import async_playwright

            async with async_playwright() as pw:
                browser = await _launch(pw)
                context = await browser.new_context()
                store = EpisodeStore(tmp_path)
                seen: list[PageEvent] = []
                cap = Capture(context, store, on_event=lambda ev, page: seen.append(ev))
                await cap.start()
                try:
                    await test(server, context, cap, store, seen)
                finally:
                    await context.close()
                    await browser.close()

        asyncio.run(main())

    wrapper.__name__ = test.__name__
    wrapper.__doc__ = test.__doc__
    return wrapper


async def wait_for(store, pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        hits = [e for e in store.events() if pred(e)]
        if hits:
            return hits
        await asyncio.sleep(0.05)
    raise AssertionError(f"no matching event in {[e.kind for e in store.events()]}")


def one(store, kind, name=None):
    async def get():
        hits = await wait_for(store, lambda e: e.kind == kind and (name is None or (e.target and e.target.name == name)))
        return hits[-1]

    return get()


# --- events of each kind ------------------------------------------------------------------------------------------
@session
async def test_navigate_strips_query_and_fragment(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/form.html?secret=1#top")
    nav = await one(store, "navigate")
    assert nav.url == server + "/form.html"
    assert nav.origin == server
    assert nav.title == "Orders desk"
    assert nav.target is None
    assert seen and seen[0].kind == "navigate"


@session
async def test_fragment_routes_are_opaque_without_storing_case_identifiers(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/form.html#thread/fixture-secret-a")
    await one(store, "navigate")
    await page.goto(server + "/form.html#thread/fixture-secret-b")
    await wait_for(store, lambda e: e.kind == "navigate" and e.opaque_navigation and e.ts > seen[0].ts)
    await page.goto(server + "/form.html")
    await wait_for(store, lambda e: e.kind == "navigate" and e.opaque_navigation
                   and e.ts > seen[1].ts)
    await page.goto(server + "/next.html")
    await wait_for(store, lambda e: e.kind == "navigate" and e.url.endswith("/next.html"))
    assert [event.opaque_navigation for event in seen if event.kind == "navigate"] == [True, True, True, False]
    stored = (store.home / "events.jsonl").read_text(encoding="utf-8")
    assert "fixture-secret-" not in stored and "#thread/" not in stored
    legacy = PageEvent(ts=1, tab_id="old", url=server, origin=server, kind="navigate").model_dump()
    del legacy["opaque_navigation"]
    assert PageEvent.model_validate(legacy).opaque_navigation is False


@session
async def test_click_input_select_submit_key(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/form.html")
    await page.click("#save")
    click = await one(store, "click", "Save")
    assert click.target.role == "button" and click.target.tag == "button" and click.target.selector == "#save"

    await page.fill("#customer", "Acme GmbH")
    await page.locator("#customer").blur()
    inp = await one(store, "input", "Customer")
    assert inp.value == "Acme GmbH" and inp.value_class == "text"
    assert inp.target.role == "textbox" and inp.target.selector == "#customer"

    await page.fill("input[name=email]", "a@b.example")
    await page.locator("input[name=email]").blur()
    em = await one(store, "input", "Email")
    assert em.value_class == "email" and em.target.selector == 'input[name="email"]'

    await page.fill("#due", "2026-12-12")
    await page.locator("#due").blur()
    due = await one(store, "input", "Due date")
    assert due.value_class == "date"

    await page.select_option("#status", label="Paid")
    sel = await one(store, "select", "Status")
    assert sel.value == "Paid" and sel.value_class == "choice" and sel.target.role == "combobox"

    await page.check("input[name=urgent]")
    cb = await one(store, "click", "Urgent")
    assert cb.target.role == "checkbox"

    await page.click("text=Submit order")
    sub = await one(store, "submit")
    assert sub.target.role == "form" and sub.target.name == "New order" and sub.target.selector == "#order"

    await page.locator("#customer").focus()
    await page.keyboard.press("Enter")
    await page.keyboard.press("Escape")
    await page.keyboard.press("Control+s")
    await page.keyboard.press("Control+Enter")
    await page.keyboard.type("hello")
    await page.keyboard.press("Tab")
    await wait_for(store, lambda e: e.kind == "key" and e.key == "Ctrl+Enter")
    keys = [e.key for e in store.events() if e.kind == "key"]
    assert keys == ["Enter", "Escape", "Ctrl+S", "Ctrl+Enter"]
    assert all(e.value is None for e in store.events() if e.kind == "key")


@session
async def test_no_event_per_keystroke_and_plain_text_clicks_ignored(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/form.html")
    await page.locator("#customer").press_sequentially("abcdef")
    await page.click(".plain")
    await page.click("#save")
    await one(store, "click", "Save")
    kinds = [e.kind for e in store.events()]
    assert kinds.count("input") == 1  # the blur from clicking away, not six keystrokes
    assert [e.target.name for e in store.events() if e.kind == "click"] == ["Save"]


# --- stable selectors ---------------------------------------------------------------------------------------------
@session
async def test_stable_selectors(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/form.html")
    await page.click("#ember1234")
    await page.click("[data-testid=archive-btn]")
    await page.click("[role=button][aria-label='More actions'] span")
    await page.click("#next")
    await wait_for(store, lambda e: e.kind == "click" and e.target.name == "Next page")
    by_name = {e.target.name: e.target for e in store.events() if e.kind == "click"}
    assert by_name["Approve"].selector == 'role=button[name="Approve"]'  # auto id skipped
    assert by_name["Archive"].selector == '[data-testid="archive-btn"]'
    assert by_name["More actions"].selector == 'div[aria-label="More actions"]'
    assert by_name["More actions"].role == "button"
    assert by_name["Next page"].href == server + "/next.html"
    assert by_name["Next page"].role == "link"
    for t in by_name.values():
        assert "nth-child" not in t.selector
        assert await page.locator(t.selector).count() <= 1 or t.name == "Next page"


# --- privacy ------------------------------------------------------------------------------------------------------
@session
async def test_secret_fields_are_redacted(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/form.html")
    for sel, val in [("#pw", "hunter2"), ("input[name=cardNumber]", "4111111111111111"),
                     ("input[name=code]", "123456"), ("#pin", "9876"), ("#ship", "1 Main St")]:
        await page.fill(sel, val)
        await page.locator(sel).blur()
    await one(store, "input", "Shipping address")
    inputs = {e.target.name: e for e in store.events() if e.kind == "input"}
    for name in ("Password", "Number", "Code", "PIN"):
        assert inputs[name].value_class == "secret" and inputs[name].value is None, name
    assert inputs["Shipping address"].value == "1 Main St"  # "pin" inside "Shipping" is not a secret
    raw = (store.home / "events.jsonl").read_text(encoding="utf-8")
    for secret in ("hunter2", "4111111111111111", "123456", "9876"):
        assert secret not in raw


@session
async def test_python_side_redacts_even_if_page_script_does_not(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/form.html")
    await one(store, "navigate")
    await page.evaluate("""() => window.__marble_event({kind: 'input', ts: Date.now()/1000, title: 't',
        target: {role: 'textbox', name: 'CVV', tag: 'input', selector: 'input[name="cvv"]', href: ''},
        value_class: 'number', value: '123'})""")
    ev = await one(store, "input", "CVV")
    assert ev.value_class == "secret" and ev.value is None


@session
async def test_deny_list_drops_events(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/form.html")
    await page.click("#save")
    await one(store, "click", "Save")
    cap.settings.deny_origins = ["127.0.0.1"]
    n = len(store.events())
    await page.click("#ember1234")
    await page.goto(server + "/next.html")
    await asyncio.sleep(0.5)
    assert len(store.events()) == n and len(seen) == n


@session
async def test_pause_drops_events_and_resume_records_again(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/form.html")
    await one(store, "navigate")
    cap.pause(True)
    assert cap.paused
    await page.click("#save")
    await asyncio.sleep(0.4)
    assert not [e for e in store.events() if e.kind == "click"]
    cap.pause(False)
    await page.click("#ember1234")
    assert (await one(store, "click")).target.name == "Approve"


@session
async def test_chrome_internal_pages_ignored(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto("about:blank")
    try:
        await page.goto("chrome://version")
    except Exception:
        pass
    await asyncio.sleep(0.4)
    assert store.events() == []


# --- tabs ---------------------------------------------------------------------------------------------------------
@session
async def test_new_tab_is_captured_with_its_own_stable_tab_id(server, context, cap, store, seen):
    page = await context.new_page()
    await page.goto(server + "/form.html")
    async with context.expect_page() as info:
        await page.click("#newtab")
    tab2 = await info.value
    await tab2.wait_for_load_state()
    await tab2.click("button")
    close = await one(store, "click", "Close panel")
    await page.click("#save")
    save = await one(store, "click", "Save")
    first_nav = (await wait_for(store, lambda e: e.kind == "navigate" and e.url.endswith("/form.html")))[0]
    assert close.tab_id != save.tab_id
    assert save.tab_id == first_nav.tab_id == cap.tab_id(page)
    assert close.tab_id == cap.tab_id(tab2)
    navs = [e for e in store.events() if e.kind == "navigate" and e.tab_id == close.tab_id]
    assert navs and navs[0].url == server + "/next.html"


# --- persistent profile -------------------------------------------------------------------------------------------
def test_open_chrome_persistent_profile_headless(tmp_path):
    from playwright.async_api import async_playwright

    async def main():
        async with async_playwright() as pw:
            try:
                ctx = await open_chrome(pw, tmp_path / "profile", headless=True)
            except Exception as e:  # pragma: no cover
                pytest.skip(f"Chrome can't launch: {e}")
            try:
                assert (tmp_path / "profile").is_dir()
                assert ctx.pages  # a persistent context opens with a tab
            finally:
                await ctx.close()

    asyncio.run(main())


# --- store (no browser) -------------------------------------------------------------------------------------------
def ev(ts, tab="t1", origin="https://a.example", kind="click", **kw):
    return PageEvent(ts=ts, tab_id=tab, url=origin + "/x", origin=origin, kind=kind,
                     target=Target(name="n") if kind != "navigate" else None, **kw)


def test_episodes_split_on_origin_and_idle_gap(tmp_path):
    s = EpisodeStore(tmp_path, idle_gap_s=90)
    for e in [ev(100), ev(110), ev(250), ev(260, origin="https://b.example"), ev(105, tab="t2"), ev(120, tab="t2")]:
        s.append(e)
    eps = s.episodes()
    shape = [(e.tab_id, e.origin, len(e.events)) for e in eps]
    assert shape == [("t1", "https://a.example", 2), ("t2", "https://a.example", 2),
                     ("t1", "https://a.example", 1), ("t1", "https://b.example", 1)]
    assert len({e.id for e in eps}) == 4
    assert [e.id for e in EpisodeStore(tmp_path).episodes()] == [e.id for e in eps]  # stable across reloads


def test_live_episode_and_forget_all(tmp_path):
    s = EpisodeStore(tmp_path, idle_gap_s=90)
    s.append(ev(1000))
    s.append(ev(1010))
    live = s.live_episode("t1", now=1050)
    assert live is not None and len(live.events) == 2
    assert s.live_episode("t1", now=2000) is None
    assert s.live_episode("nope", now=1050) is None
    s.forget_all()
    assert s.events() == [] and s.episodes() == []
    assert (tmp_path / "events.jsonl").read_text() == ""
    assert EpisodeStore(tmp_path).events() == []


def test_store_never_writes_secret_values_and_survives_torn_lines(tmp_path):
    s = EpisodeStore(tmp_path)
    s.append(ev(1, kind="input", value_class="secret", value="hunter2"))
    with (tmp_path / "events.jsonl").open("a") as f:
        f.write('{"ts": 2, "tab_')
    assert "hunter2" not in (tmp_path / "events.jsonl").read_text()
    assert len(EpisodeStore(tmp_path).events()) == 1


def test_settings_and_helpers(tmp_path):
    assert load_settings(tmp_path) == Settings()
    (tmp_path / "settings.json").write_text(json.dumps({"deny_origins": ["bank.example"], "paused": True}))
    st = load_settings(tmp_path)
    assert st.paused and st.deny_origins == ["bank.example"]
    assert denied("https://bank.example", st.deny_origins)
    assert denied("https://online.bank.example", st.deny_origins)
    assert not denied("https://notbank.example", st.deny_origins)
    assert denied("http://127.0.0.1:8000", ["http://127.0.0.1:8000"])
    assert strip_url("https://a.example/p?q=1#f") == ("https://a.example/p", "https://a.example")
    assert strip_url("chrome://settings") == ("", "")
    # Regression (#96 round 4, G): user:password@ in a URL never reaches events.jsonl (or main.json).
    assert strip_url("http://alice:hunter2@127.0.0.1:8000/p?q=1") == ("http://127.0.0.1:8000/p", "http://127.0.0.1:8000")
    assert strip_url("https://alice@Intranet.example/x") == ("https://intranet.example/x", "https://intranet.example")
    assert strip_url("http://bob:pw@[::1]:4141/v1") == ("http://[::1]:4141/v1", "http://[::1]:4141")
    assert strip_url("devtools://devtools/bundled/x.html") == ("", "")
