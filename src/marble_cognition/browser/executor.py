"""Carry out an accepted Action in the same UI the person uses, then verify it on screen."""
from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass

from ..models import Action
from .desks import Desk, extract_facts


@dataclass(frozen=True)
class Result:
    ok: bool
    message: str  # what was verified on screen, or what went wrong


@contextmanager
def marked(page):
    """While inside, overlay.js does not report events: the executor's clicks are not the person's."""
    page.evaluate("() => window.__marble && window.__marble.execBegin()")
    try:
        yield
    finally:
        if not page.is_closed():
            page.evaluate("() => window.__marble && window.__marble.execEnd()")


def _wait_text(locator, expected: str, timeout_s: float = 2.0) -> str:
    deadline = time.monotonic() + timeout_s
    while True:
        got = " ".join((locator.text_content() or "").split())
        if got == expected or time.monotonic() > deadline:
            return got
        time.sleep(0.05)


def execute(page, desk: Desk, action: Action, case_id: str) -> Result:
    """Do the action on `case_id` only. Refuses if a different case is on screen."""
    facts = extract_facts(page, desk)
    if facts is None or facts.case_id != case_id:
        return Result(False, f"{case_id} is no longer on screen; nothing was changed")
    try:
        with marked(page):
            if desk == "invoice":
                return _invoice(page, action)
            return _purchase(page, action, case_id)
    except Exception as e:  # Playwright timeouts etc.: report, never crash the runtime
        return Result(False, f"could not {action.label}: {type(e).__name__}: {str(e).splitlines()[0]}")


def _open(page, details_id: str) -> None:
    if page.locator(f"#{details_id}").get_attribute("open") is None:
        page.locator(f"#{details_id} > summary").click()


def _invoice(page, action: Action) -> Result:
    if action.kind == "draft_reminder":
        _open(page, "draft")
        page.locator("#body").fill(action.params["body"])
        page.locator("#saveDraft").click()
        expected = "Status: Reminder drafted"
    elif action.kind == "schedule_follow_up":
        _open(page, "follow")
        page.locator("#date").fill(action.params["date"])
        page.locator("#saveDate").click()
        expected = f"Status: Follow-up on {action.params['date']}"
    elif action.kind == "open_case":  # not in models.Action's Literal: the "next case" offer (see report)
        page.locator("#queue").get_by_role("button", name=action.params["target"], exact=True).click()
        got = extract_facts(page, "invoice")
        if got is None or got.case_id != action.params["case"]:
            return Result(False, f"{action.params['case']} did not open")
        return Result(True, f"opened {action.params['target']}")
    else:
        return Result(False, f"the invoice desk can't {action.kind}")
    got = _wait_text(page.locator("#status"), expected)
    if got != expected:
        return Result(False, f"expected '{expected}' on screen, saw '{got}'")
    return Result(True, got.removeprefix("Status: "))


def _purchase(page, action: Action, case_id: str) -> Result:
    if action.kind != "route":
        return Result(False, f"the purchase desk can't {action.kind}")
    queue = action.params["queue"]
    button = page.locator("#routes").get_by_role("button", name=queue, exact=True)
    if button.count() != 1:
        return Result(False, f"no '{queue}' button on screen")
    if button.is_disabled():
        return Result(False, f"'{queue}' is disabled: check the budget and vendors first")
    button.click()
    expected = f"{case_id} → {queue}"
    got = _wait_text(page.locator("#receipt"), expected)
    if got != expected:
        return Result(False, f"expected receipt '{expected}', saw '{got}'")
    return Result(True, f"receipt {got}")
