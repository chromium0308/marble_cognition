"""Marble Glass renderer, in headless Chrome: each window kind, its buttons and the keyboard map."""
from __future__ import annotations

import re

import pytest

from marble_cognition.desktop.gallery import UI, open_ui, screenshots
from marble_cognition.desktop.samples import SAMPLES

WINDOW = ".mg-win, .mg-pill, .mg-line, .mg-dock"


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(channel="chrome", headless=True)
        except Exception as e:
            pytest.skip(f"Chrome can't launch: {e}")
        yield b


@pytest.fixture()
def ui(browser):
    sent: list[dict] = []
    page = open_ui(browser, sent.append)
    yield page, sent
    page.context.close()


def show(page, name: str) -> None:
    page.evaluate("s => window.marble.render(s)", SAMPLES[name])


def actions(sent: list[dict]) -> list[dict]:
    return [m for m in sent if m["kind"] != "size"]


def settle(page) -> None:
    page.wait_for_timeout(80)


def test_every_kit_window_has_a_sample():
    assert set(SAMPLES) == {"dot", "pill", "hint", "offer", "ask", "run", "undo", "stop", "welcome_back", "teach",
                            "teach_why", "finish_for_you", "why", "dock"}


@pytest.mark.parametrize("name", sorted(SAMPLES))
def test_each_sample_renders_exactly_one_glass_window(ui, name):
    page, _ = ui
    show(page, name)
    assert page.locator(WINDOW).count() == 1
    assert page.locator(".mg-glass").count() == 1


def test_only_one_window_after_morphing(ui):
    page, _ = ui
    for name in ("offer", "stop", "pill", "welcome_back", "dot"):
        show(page, name)
        assert page.locator(WINDOW).count() == 1, name


def test_offer_tab_accepts_and_escape_dismisses(ui):
    page, sent = ui
    show(page, "offer")
    assert page.locator(".mg-btn.primary").count() == 1
    assert page.locator(".mg-btn.primary .mg-kbd").inner_text() == "Tab"
    page.keyboard.press("Tab")
    page.keyboard.press("Escape")
    settle(page)
    assert [m["kind"] for m in actions(sent)] == ["accept", "dismiss"]


def test_stop_has_no_primary_button_and_tab_chooses_nothing(ui):
    page, sent = ui
    show(page, "stop")
    assert page.locator(".mg-btn.primary").count() == 0 and page.locator(".mg-chip").count() == 0
    assert "Stopped" in page.locator(".caption").inner_text()
    page.keyboard.press("Tab")
    settle(page)
    assert actions(sent) == []
    page.get_by_role("button", name="Later").click()
    page.get_by_role("button", name="Open case").click()
    settle(page)
    assert [m["kind"] for m in actions(sent)] == ["dismiss", "open_case"]


def test_undo_has_a_ring_and_ctrl_z(ui):
    page, sent = ui
    show(page, "undo")
    assert page.locator("svg.mg-ring circle.v").count() == 1
    assert page.locator(".mg-btn .mg-kbd").inner_text() == "Ctrl+Z"
    page.keyboard.press("Control+z")
    page.get_by_role("button", name=re.compile("Undo")).click()
    settle(page)
    assert [m["kind"] for m in actions(sent)] == ["undo", "undo"]


def test_ctrl_z_does_nothing_when_there_is_nothing_to_undo(ui):
    page, sent = ui
    show(page, "offer")
    page.keyboard.press("Control+z")
    settle(page)
    assert actions(sent) == []


def test_ask_sends_the_selected_chip_or_the_typed_rule(ui):
    page, sent = ui
    show(page, "ask")
    assert page.locator(".mg-btn.primary").is_disabled()  # nothing preselected: never guess
    page.get_by_role("button", name="Budget review").click()
    page.locator(".mg-btn.primary").click()
    page.locator("input.mg-input").fill("over budget goes first")
    page.keyboard.press("Enter")
    settle(page)
    assert actions(sent) == [{"kind": "answer", "text": "Budget review"},
                             {"kind": "answer", "text": "over budget goes first"}]


def test_a_new_state_does_not_yank_the_question_away_while_typing(ui):
    page, _ = ui
    show(page, "ask")
    page.locator("input.mg-input").fill("half a rule")
    show(page, "dot")
    assert page.locator("input.mg-input").input_value() == "half a rule"


def test_question_mark_opens_why_with_the_trust_ladder_and_escape_closes_it(ui):
    page, sent = ui
    show(page, "offer")
    page.keyboard.press("?")
    assert page.locator(".mg-ladder span").count() == 3
    assert page.locator(".mg-ladder span.here").inner_text() == "Offer"
    assert page.locator(WINDOW).count() == 1
    page.keyboard.press("Escape")
    assert page.locator(".mg-ladder").count() == 0 and page.get_by_role("button", name="Not now").count() == 1
    settle(page)
    assert [m["kind"] for m in actions(sent)] == ["why"]  # closing why is not a dismissal of the offer


def test_teach_keep_edit_and_discard(ui):
    page, sent = ui
    show(page, "teach")
    page.get_by_role("button", name="Use this rule").click()
    page.get_by_role("button", name="Not quite").click()
    page.locator("input.mg-input").fill("only when the vendor is inactive")
    page.keyboard.press("Enter")
    show(page, "teach")
    page.get_by_role("button", name="Dismiss").click()
    settle(page)
    assert actions(sent) == [{"kind": "teach_keep"}, {"kind": "teach_edit", "text": "only when the vendor is inactive"},
                             {"kind": "teach_discard"}]


def test_teach_why_learn_and_skip(ui):
    page, sent = ui
    show(page, "teach_why")
    page.locator("input.mg-input").fill("the vendor is inactive")
    page.get_by_role("button", name="Learn").click()
    page.get_by_role("button", name="Skip").click()
    settle(page)
    assert actions(sent) == [{"kind": "teach_why", "text": "the vendor is inactive"}, {"kind": "teach_skip"}]


def test_finish_for_you_merge_checkout_close(ui):
    page, sent = ui
    show(page, "finish_for_you")
    page.keyboard.press("Tab")
    page.get_by_role("button", name="Check out").click()
    page.get_by_role("button", name="Leave it").click()
    settle(page)
    assert [m["choice"] for m in actions(sent)] == ["merge", "checkout", "close"]


def test_welcome_back_keeps_all_on_tab_and_undoes_a_row(ui):
    page, sent = ui
    show(page, "welcome_back")
    assert page.locator(".mg-stat").count() == 3
    page.get_by_role("button", name="Undo").click()
    page.keyboard.press("Tab")
    settle(page)
    assert [m["kind"] for m in actions(sent)] == ["undo", "keep_all"]


def test_pill_opens_on_tab_and_collapses_to_the_dot_on_escape(ui):
    page, sent = ui
    show(page, "pill")
    page.keyboard.press("Tab")
    page.keyboard.press("Escape")
    assert page.locator(".label").count() == 0 and page.locator(".mg-orb.quiet").count() == 1
    settle(page)
    assert [m["kind"] for m in actions(sent)] == ["open_pill"]


def test_the_dot_opens_the_dock_with_pause_and_quit(ui):
    page, sent = ui
    show(page, "dot")
    page.locator(".mg-pill").click()
    assert page.locator(".mg-dock").count() == 1
    page.get_by_role("button", name="Pause").click()
    page.locator(".mg-dock").wait_for()
    page.get_by_role("button", name="Quit").click()
    settle(page)
    assert [m["kind"] for m in actions(sent)] == ["pause", "quit"]


def test_it_reports_the_size_and_radius_of_the_shape(ui):
    page, sent = ui
    show(page, "offer")
    settle(page)
    size = [m for m in sent if m["kind"] == "size"][-1]
    assert size["w"] == 360 and 150 < size["h"] < 500 and size["r"] == 28
    show(page, "dot")
    settle(page)
    size = [m for m in sent if m["kind"] == "size"][-1]
    assert size["w"] <= 34 and size["h"] <= 34 and size["r"] == size["h"] / 2


def test_text_from_the_desk_is_never_markup(ui):
    page, _ = ui
    hostile = dict(SAMPLES["offer"], quote="<img src=x onerror=window.__pwned=1>", title="<b>x</b>?")
    page.evaluate("s => window.marble.render(s)", hostile)
    settle(page)
    assert page.locator("img, b").count() == 0 and page.evaluate("() => window.__pwned") is None
    assert "<img" in page.locator(".mg-quote").inner_text()


def test_the_ui_loads_nothing_from_the_network():
    for path in UI.iterdir():
        text = path.read_text(encoding="utf-8").replace("http://www.w3.org/2000/svg", "")
        assert not re.search(r"https?://|@import", text), path.name


def test_glass_mode_classes_switch_between_acrylic_and_the_strong_fallback(ui):
    page, _ = ui
    show(page, "offer")
    fill = "() => getComputedStyle(document.querySelector('.mg-glass')).backgroundColor"
    page.evaluate("() => window.marble.setGlass('solid')")
    solid = page.evaluate(fill)
    page.evaluate("() => window.marble.setGlass('acrylic')")
    acrylic = page.evaluate(fill)

    def alpha(c):
        return float(c.rstrip(")").split(",")[3]) if c.startswith("rgba") else 1.0

    assert alpha(solid) > 0.9 and alpha(acrylic) < 0.34  # acrylic adds its own tint: the kit's glass is lightened
    assert page.evaluate("() => getComputedStyle(document.body).backgroundColor") == "rgba(0, 0, 0, 0)"
    assert page.evaluate("() => getComputedStyle(document.querySelector('.mg-glass')).backdropFilter") == "none"


def test_gallery_screenshots_every_window_kind(browser, tmp_path):
    paths = screenshots(browser, tmp_path)
    assert {p.stem for p in paths} == set(SAMPLES) | {"gallery"}
    assert all(p.stat().st_size > 1000 for p in paths)


def test_a_new_hint_shows_after_the_last_one_was_put_away(ui):
    page, _ = ui
    show(page, "hint")
    page.keyboard.press("Escape")
    assert page.locator(".mg-line").count() == 0
    page.evaluate("s => window.marble.render(s)", dict(SAMPLES["hint"], text="INV-207: likely next, open account."))
    assert "INV-207" in page.locator(".mg-line").inner_text()


def test_an_update_to_the_same_question_keeps_what_you_typed(ui):
    page, _ = ui
    show(page, "ask")
    page.locator("input.mg-input").fill("half a rule")
    page.evaluate("s => window.marble.render(s)", dict(SAMPLES["ask"], body="Alex usually pauses 0.6 s."))
    assert page.locator("input.mg-input").input_value() == "half a rule"


def test_escape_while_rewording_a_rule_cancels_the_edit_not_the_rule(ui):
    page, sent = ui
    show(page, "teach")
    page.get_by_role("button", name="Not quite").click()
    page.keyboard.press("Escape")
    assert page.get_by_role("button", name="Use this rule").count() == 1
    settle(page)
    assert actions(sent) == []
