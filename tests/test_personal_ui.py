"""The `marble` views in the Marble Glass renderer, headless."""
from __future__ import annotations

from marble_cognition.personal import view
from marble_cognition.trust import ASK
from test_glass_ui import actions, browser, settle, ui  # noqa: F401  (fixtures)
from test_personal_app import routine


def show(page, state):
    page.evaluate("s => window.marble.render(s)", {**state, "personal": True, "explain": view.explain()})


def learned(confirm=False):
    return view.learned([routine(), routine("r2", risky=True, title="Send the weekly note")], lambda _r: ASK,
                        confirm, False)


def test_learned_view_lists_routines_with_forget_each(ui):
    page, sent = ui
    show(page, learned())
    assert page.locator(".mg-list li").count() == 2
    page.get_by_role("button", name="Forget Send the weekly note").click()
    page.get_by_role("button", name="Pause").click()
    page.get_by_role("button", name="Forget everything").click()
    page.keyboard.press("Escape")
    settle(page)
    got = actions(sent)
    assert got[0] == {"kind": "forget", "id": "r2"}
    assert [m["kind"] for m in got[1:]] == ["pause", "forget_all", "keep_all"]


def test_forget_everything_confirm_cannot_be_tabbed_into(ui):
    page, sent = ui
    show(page, learned(confirm=True))
    page.keyboard.press("Tab")
    settle(page)
    assert actions(sent) == []
    page.get_by_role("button", name="Yes, forget everything").click()
    assert actions(sent)[-1]["kind"] == "forget_all_confirm"


def test_personal_dock_has_learned_pause_forget_and_quit(ui):
    page, sent = ui
    show(page, view.presence(False))
    page.get_by_role("button", name="Lychee is watching").click()
    assert page.get_by_role("button", name="Inbox").count() == 0
    page.get_by_role("button", name="What Lychee learned").click()
    page.get_by_role("button", name="Lychee is watching").click()
    page.get_by_role("button", name="Forget everything").click()
    assert [m["kind"] for m in actions(sent)] == ["learned", "forget_all"]


def test_stop_names_its_button(ui):
    page, sent = ui
    show(page, view.stopped("I couldn't find the button", 0, 2))
    page.get_by_role("button", name="Show me").click()
    assert actions(sent)[-1]["kind"] == "open_case"
