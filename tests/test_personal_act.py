"""personal.act on local HTML, headless: each step kind, its undo, verification, and refusing to guess."""
from __future__ import annotations

import asyncio

import pytest

from marble_cognition.personal.act import ActError, perform
from marble_cognition.personal.contracts import Step, Target

BASE = "http://marble.test"
PAGES = {
    "/form": """<label for="t">Title</label><input id="t" value="old title">
        <label for="s">Label</label><select id="s"><option value="none" selected>None</option>
        <option value="tri">triage</option></select>
        <label><input type="checkbox" id="c"> Done</label>
        <input type="password" id="pw" aria-label="Password">
        <button onclick="document.getElementById('out').textContent='saved'">Save</button>
        <button>Nothing</button>
        <button>Twin</button><button>Twin</button>
        <a href="/other">Next page</a><p id="out"></p>
        <input id="k" aria-label="Search" onkeydown="if(event.key==='Enter')document.title='searched'">""",
    "/editor": """<span id="cc-label">Card number</span>
        <div id="cc" role="textbox" contenteditable="true" aria-labelledby="cc-label"></div>
        <div id="notes" role="textbox" contenteditable="true" aria-label="Notes"></div>""",
    "/other": "<h1>Other</h1>",
    "/moved": "<script>location.replace('/login')</script>",
    "/login": "<h1>Sign in</h1>",
}


def serve(route):
    path = route.request.url.removeprefix(BASE).split("?")[0]
    return route.fulfill(status=200, content_type="text/html", body=PAGES.get(path, "nope"))


@pytest.fixture(scope="module")
def loop():
    lp = asyncio.new_event_loop()
    yield lp
    lp.close()


@pytest.fixture(scope="module")
def browser(loop):
    from playwright.async_api import async_playwright

    async def start():
        pw = await async_playwright().start()
        try:
            return pw, await pw.chromium.launch(channel="chrome", headless=True)
        except Exception as e:
            await pw.stop()
            pytest.skip(f"Chrome can't launch: {e}")

    pw, b = loop.run_until_complete(start())
    yield b
    loop.run_until_complete(b.close())
    loop.run_until_complete(pw.stop())


@pytest.fixture()
def go(loop, browser):
    """Run an async test body against a fresh page on /form."""
    def run(body):
        async def main():
            context = await browser.new_context()
            try:
                page = await context.new_page()
                await page.route(f"{BASE}/**", serve)
                await page.goto(f"{BASE}/form")
                await body(page)
            finally:
                await context.close()

        loop.run_until_complete(main())

    return run


def step(kind, role="", name="", selector="", value=None, url=None, href="", key_target=True):
    target = Target(role=role, name=name, selector=selector, href=href) if key_target else None
    return Step(kind=kind, target=target, value=value, url=url)


def test_fill_then_undo_restores_the_old_value(go):
    async def body(page):
        undo = await perform(page, step("input", "textbox", "Title", value="new title"))
        assert await page.input_value("#t") == "new title"
        await undo()
        assert await page.input_value("#t") == "old title"

    go(body)


def test_select_then_undo_restores_the_old_choice(go):
    async def body(page):
        undo = await perform(page, step("select", "combobox", "Label", value="triage"))
        assert await page.input_value("#s") == "tri"
        await undo()
        assert await page.input_value("#s") == "none"

    go(body)


def test_checkbox_click_can_be_undone(go):
    async def body(page):
        undo = await perform(page, step("click", "checkbox", "Done"))
        assert await page.is_checked("#c")
        await undo()
        assert not await page.is_checked("#c")

    go(body)


def test_button_click_is_verified_and_has_no_undo(go):
    async def body(page):
        assert await perform(page, step("click", "button", "Save")) is None
        assert await page.inner_text("#out") == "saved"

    go(body)


def test_click_that_changes_nothing_is_reported(go):
    async def body(page):
        with pytest.raises(ActError, match="nothing changed"):
            await perform(page, step("click", "button", "Nothing"))

    go(body)


def test_link_click_navigates_and_undo_goes_back(go):
    async def body(page):
        undo = await perform(page, step("click", "link", "Next page", href=f"{BASE}/other"))
        assert page.url == f"{BASE}/other"
        await undo()
        assert page.url == f"{BASE}/form"

    go(body)


def test_navigate_then_undo_goes_back(go):
    async def body(page):
        undo = await perform(page, step("navigate", url=f"{BASE}/other", key_target=False))
        assert page.url == f"{BASE}/other"
        await undo()
        assert page.url == f"{BASE}/form"

    go(body)


def test_navigate_that_lands_elsewhere_stops(go):
    async def body(page):
        with pytest.raises(ActError, match="landed on"):
            await perform(page, step("navigate", url=f"{BASE}/moved", key_target=False))

    go(body)


def test_key_enter_is_pressed_on_its_target(go):
    async def body(page):
        s = Step(kind="key", target=Target(role="textbox", name="Search"), value="Enter")
        assert await perform(page, s) is None
        assert await page.title() == "searched"

    go(body)


def test_selector_is_the_fallback_when_role_and_name_find_nothing(go):
    async def body(page):
        await perform(page, step("input", "textbox", "Renamed label", "#t", value="via selector"))
        assert await page.input_value("#t") == "via selector"

    go(body)


def test_never_guesses_between_two_matches_or_none(go):
    async def body(page):
        with pytest.raises(ActError, match="find"):
            await perform(page, step("click", "button", "Twin"))
        with pytest.raises(ActError, match="find"):
            await perform(page, step("click", "button", "Gone", "#gone"), timeout_ms=200)

    go(body)


def test_password_fields_are_never_filled(go):
    async def body(page):
        with pytest.raises(ActError, match="password"):
            await perform(page, step("input", "textbox", "Password", "#pw", value="x"))
        assert await page.input_value("#pw") == ""

    go(body)


def test_missing_value_or_unfilled_template_is_refused(go):
    async def body(page):
        for value in (None, "{{today}}"):
            with pytest.raises(ActError, match="value"):
                await perform(page, step("input", "textbox", "Title", value=value))
        assert await page.input_value("#t") == "old title"

    go(body)


def test_guard_runs_before_anything_is_written(go):
    class Stop(Exception):
        pass

    def guard():
        raise Stop

    async def body(page):
        with pytest.raises(Stop):
            await perform(page, step("input", "textbox", "Title", value="nope"), guard=guard)
        assert await page.input_value("#t") == "old title"

    go(body)


def test_the_target_is_marked_while_marble_acts(go):
    async def body(page):
        await page.evaluate("""() => { window.seen = []; document.addEventListener('input',
            e => window.seen.push(e.target.hasAttribute('data-marble-acting')), true) }""")
        await perform(page, step("input", "textbox", "Title", value="marked"))
        assert await page.evaluate("window.seen") == [True]
        assert await page.locator("[data-marble-acting]").count() == 0

    go(body)

@pytest.mark.parametrize("navigation", ["redirect", "explicit-cross-origin", "same-origin"])
def test_routine_stops_at_origin_boundary(go, tmp_path, navigation):
    from types import SimpleNamespace

    from marble_cognition.personal.brain import Marble
    from marble_cognition.personal.contracts import LearnedRoutine, Suggestion
    from marble_cognition.trust import TrustLedger

    destination = (BASE if navigation == "same-origin" else "http://other.test") + "/options"

    async def body(page):
        async def route_fixture(route):
            await route.fulfill(
                content_type="text/html",
                body='<label>Priority <select><option>Low</option><option>High</option></select></label>',
            )

        await page.route(destination, route_fixture)
        await page.set_content(f'<button onclick="location.href=\'{destination}\'">Show options</button>')
        first = step("click", "button", "Show options")
        if navigation == "explicit-cross-origin":
            first = step("navigate", url=destination, key_target=False)
        elif navigation == "same-origin":
            await page.set_content(f'<a href="{destination}">Show options</a>')
            first = step("click", "link", "Show options", href=destination)
        steps = [first, step("select", "combobox", "Priority", value="High")]
        routine = LearnedRoutine(rule_id="priority", origin=BASE, title="Set high priority", trigger=steps[:1],
                                 steps=steps, support=3, evidence=["e1", "e2", "e3"])
        suggestion = Suggestion(routine=routine, episode_id="new", confidence=1.0, question="Set priority?",
                                steps=steps)
        window = SimpleNamespace(on_action=None, render=lambda _state: None)
        marble = Marble(store=None, learner=None, window=window, ledger=TrustLedger(tmp_path / "trust.json"),
                        home=tmp_path)
        await marble._run(suggestion, page)
        if navigation == "explicit-cross-origin":
            assert page.url == f"{BASE}/form"
        else:
            assert page.url == destination
        priority = page.get_by_role("combobox", name="Priority")
        if navigation != "same-origin":
            if navigation == "redirect":
                assert await priority.input_value() == "Low"
            assert marble._shown.kind == "failed"
            assert "site" in marble._shown.state["body"]
        else:
            assert await priority.input_value() == "High"
            assert marble._done.can_undo and marble._done.earns
            await marble._undo()
            assert page.url == f"{BASE}/form"

    go(body)


def test_field_undo_never_writes_to_a_replacement_page(go):
    async def body(page):
        undo = await perform(page, step("input", "textbox", "Title", value="new title"))
        destination = "http://other.test/form"
        await page.route(destination, lambda route: route.fulfill(content_type="text/html", body=PAGES["/form"]))
        await page.goto(destination)
        with pytest.raises(ActError, match="The page moved"):
            await undo()
        assert await page.input_value("#t") == "old title"

    go(body)


def test_a_rich_text_editor_labelled_card_number_is_never_filled(go):
    """Regression (PR #84 backtest): secret refusal only knew <input type=password> and autocomplete. A
    contenteditable named "Card number" by its label was typed into, by hand-approved and automatic runs alike."""
    from marble_cognition.personal.act import can_replay_with_undo

    async def body(page):
        await page.goto(f"{BASE}/editor")
        card = step("input", selector="#cc", value="4111 1111 1111 1111")  # the label is only on the page
        for automatic in (False, True):
            with pytest.raises(ActError, match="never fill|can't prove"):
                await perform(page, card, automatic=automatic)
        assert await page.inner_text("#cc") == ""
        assert not await can_replay_with_undo(page, [card])
        notes = step("input", "textbox", "Notes", value="call back")  # an ordinary editor still works
        undo = await perform(page, notes)
        assert (await page.inner_text("#notes")).strip() == "call back"
        await undo()

    go(body)


def test_fill_refuses_an_editor_whose_label_reads_secret_without_a_browser():
    """The same guard, on a fake element, so it is enforced where Chrome can't launch."""
    from marble_cognition.personal import act

    class Editor:
        filled = False

        async def evaluate(self, script):
            if script == act._SECRET_JS:
                return False  # not an <input type=password>, no autocomplete hint
            if script == act._LABEL_JS:
                return "Card number"
            raise AssertionError("nothing else should run before the refusal")

        async def fill(self, *_a, **_k):
            self.filled = True

    editor = Editor()
    with pytest.raises(ActError, match="never fill"):
        asyncio.run(act._fill(None, editor, step("input", selector="#cc", value="4111"), 100, lambda: None))
    assert not editor.filled
