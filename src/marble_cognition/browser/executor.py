"""Carry out an accepted Action in the same UI the person uses, then verify it on screen. Undo it where the desk can."""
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


# --- undo ------------------------------------------------------------------------------------------------------------
PURCHASE_NO_UNDO = "Routing can't be undone here: ask Purchasing"
WRITES = {"draft_reminder", "schedule_follow_up", "route"}


def snapshot(page, desk: Desk) -> dict[str, str]:
    """What an undo would restore: invoice status + the draft/date fields; purchase receipt."""
    if desk == "purchase":
        return {"receipt": " ".join((page.locator("#receipt").text_content() or "").split())}
    return page.evaluate("""() => ({
        status: (document.getElementById('status').textContent || '').replace(/\\s+/g, ' ').trim().replace(/^Status: /, ''),
        body: document.getElementById('body').value, date: document.getElementById('date').value})""")


def can_undo(desk: Desk, action: Action) -> bool:
    return desk == "invoice" and action.kind in ("draft_reminder", "schedule_follow_up")


def undo(page, desk: Desk, action: Action, case_id: str, prior: dict[str, str]) -> Result:
    """Put the case back the way it was before `action`, using only the desk's own controls.

    Invoice: a prior saved result is restored by saving it again (same text, same field). A prior "Open" can't be
    restored (the desk has no control for it), so the case is reopened and the field we filled is cleared, and the
    message says the status still reads what we saved. Purchase: routing disables every button, so nothing is done.
    """
    if not can_undo(desk, action):
        return Result(False, PURCHASE_NO_UNDO if desk == "purchase" else f"can't undo {action.label}")
    facts = extract_facts(page, desk)
    if facts is None or facts.case_id != case_id:
        return Result(False, f"{case_id} is no longer on screen; nothing was changed")
    status = prior.get("status") or "Open"
    try:
        with marked(page):
            if status == "Reminder drafted" and prior.get("body", "").strip():
                _open(page, "draft")
                page.locator("#body").fill(prior["body"])
                page.locator("#saveDraft").click()
            elif status.startswith("Follow-up on ") and prior.get("date"):
                _open(page, "follow")
                page.locator("#date").fill(prior["date"])
                page.locator("#saveDate").click()
            else:
                return _reopen_and_clear(page, action, case_id)
            got = _wait_text(page.locator("#status"), f"Status: {status}")
    except Exception as e:
        return Result(False, f"could not undo {action.label}: {type(e).__name__}: {str(e).splitlines()[0]}")
    if got != f"Status: {status}":
        return Result(False, f"expected 'Status: {status}' on screen, saw '{got}'")
    return Result(True, f"restored '{status}'")


def _reopen_and_clear(page, action: Action, case_id: str) -> Result:
    queue = page.locator("#queue button")
    target = next((t for t in queue.all_text_contents() if " ".join(t.split()).startswith(f"{case_id} · ")), None)
    if target is None:
        return Result(False, f"{case_id} isn't in the queue; nothing was changed")
    page.locator("#queue").get_by_role("button", name=" ".join(target.split()), exact=True).click()
    details, field, what = ("draft", "#body", "draft") if action.kind == "draft_reminder" else ("follow", "#date", "date")
    _open(page, details)
    page.locator(field).fill("")
    page.locator(f"#{details} > summary").click()  # close it again, as a freshly opened case looks
    now = " ".join((page.locator("#status").text_content() or "").split()).removeprefix("Status: ")
    return Result(True, f"cleared the {what}; this desk can't set a case back to Open, so it still reads '{now}'")
