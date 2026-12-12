"""Carry out an accepted Action in the same UI the person uses, then verify it on screen. Undo it where the desk can."""
from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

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
            return _route(page, action, case_id)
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


def _route(page, action: Action, case_id: str) -> Result:
    if action.kind != "route":
        return Result(False, f"a routing desk can't {action.kind}")
    queue = action.params["queue"]
    button = page.locator("#routes").get_by_role("button", name=queue, exact=True)
    if button.count() != 1:
        return Result(False, f"no '{queue}' button on screen")
    if button.is_disabled():
        return Result(False, f"'{queue}' is disabled: run the desk's checks first")
    button.click()
    expected = f"{case_id} → {queue}"
    got = _wait_text(page.locator("#receipt"), expected)
    if got != expected:
        return Result(False, f"expected receipt '{expected}', saw '{got}'")
    return Result(True, f"receipt {got}")


def fill(page, desk: Desk, action: Action, case_id: str) -> Result:
    """"Check out" a plan: type the planned value into the desk's own field and stop. No Save / Route click, so the
    desk records nothing; the person reviews what is there and saves it themselves."""
    facts = extract_facts(page, desk)
    if facts is None or facts.case_id != case_id:
        return Result(False, f"{case_id} is no longer on screen; nothing was changed")
    if desk != "invoice" or action.kind not in ("draft_reminder", "schedule_follow_up"):
        return Result(True, f"nothing to fill in: '{action.label}' is the final step, left for you")
    box, details, key = (("#body", "draft", "body") if action.kind == "draft_reminder" else ("#date", "follow", "date"))
    try:
        with marked(page):
            _open(page, details)
            page.locator(box).fill(action.params[key])
            got = page.locator(box).input_value()
    except Exception as e:
        return Result(False, f"could not fill in {action.label}: {type(e).__name__}: {str(e).splitlines()[0]}")
    if got != action.params[key]:
        return Result(False, f"expected '{action.params[key]}' in the field, saw '{got}'")
    return Result(True, "filled in, not saved: review it and save it yourself")


# --- undo ------------------------------------------------------------------------------------------------------------
PURCHASE_NO_UNDO = "Routing can't be undone here: ask Purchasing"
NO_UNDO = {"purchase": PURCHASE_NO_UNDO, "expense": "Routing can't be undone here: ask your finance team"}
WRITES = {"draft_reminder", "schedule_follow_up", "route"}


def snapshot(page, desk: Desk) -> dict[str, str]:
    """What an undo would restore: invoice status + the draft/date fields; a routing desk's receipt."""
    if desk != "invoice":
        return {"receipt": " ".join((page.locator("#receipt").text_content() or "").split())}
    return page.evaluate("""() => {
        const $ = id => document.getElementById(id), t = id => $(id) ? $(id).textContent : '';
        return {
        status: (t('status') || '').replace(/\\s+/g, ' ').trim().replace(/^Status: /, ''),
        body: $('body').value, date: $('date').value,
        // the reversible practice desk (browser/practice/): it has its own "Undo last save" control
        reversible: !!$('reopen'), receipt: t('receipt'), notice: t('notice'),
        draft_open: $('draft').open, follow_open: $('follow').open}}""")


KEEPS_SAVED = "the desk keeps saved results; edit it there to change it"


def restorable(desk: Desk, action: Action, prior: Any) -> bool:
    """True only if undo can truly put the case back: an invoice action whose prior state was itself a saved result
    (re-saving it restores status and field). A prior "Open" can't be restored (the desk has no control for it and
    its record keeps what we saved), routing locks the purchase desk, and an unread snapshot proves nothing."""
    if desk != "invoice" or action.kind not in ("draft_reminder", "schedule_follow_up") or not isinstance(prior, dict):
        return False
    status = prior.get("status")
    if not isinstance(status, str):
        return False
    if prior.get("reversible") is True:  # the desk keeps the record before each save and can give it back, even "Open"
        return all(isinstance(prior.get(k), str) for k in ("body", "date", "receipt", "notice"))
    if status == "Reminder drafted":
        return isinstance(prior.get("body"), str) and bool(prior["body"].strip())
    if status.startswith("Follow-up on "):
        return isinstance(prior.get("date"), str) and prior["date"] == status.removeprefix("Follow-up on ")
    return False


def undo(page, desk: Desk, action: Action, case_id: str, prior: dict[str, str]) -> Result:
    """Put the case back the way it was before `action` by re-saving its prior saved result with the desk's own
    controls. Refuses (changing nothing) unless ``restorable``."""
    if not restorable(desk, action, prior):
        return Result(False, NO_UNDO.get(desk) or f"can't undo {action.label}: {KEEPS_SAVED}")
    facts = extract_facts(page, desk)
    if facts is None or facts.case_id != case_id:
        return Result(False, f"{case_id} is no longer on screen; nothing was changed")
    status = prior["status"]
    if prior.get("reversible") is True:
        return _undo_reversible(page, action, prior)
    try:
        with marked(page):
            if status == "Reminder drafted":
                _open(page, "draft")
                page.locator("#body").fill(prior["body"])
                page.locator("#saveDraft").click()
            else:
                _open(page, "follow")
                page.locator("#date").fill(prior["date"])
                page.locator("#saveDate").click()
            got = _wait_text(page.locator("#status"), f"Status: {status}")
    except Exception as e:
        return Result(False, f"could not undo {action.label}: {type(e).__name__}: {str(e).splitlines()[0]}")
    if got != f"Status: {status}":
        return Result(False, f"expected 'Status: {status}' on screen, saw '{got}'")
    return Result(True, f"restored '{status}'")


def _undo_reversible(page, action: Action, prior: dict) -> Result:
    """Undo on the reversible practice desk: press the desk's own "Undo last save", put the form back the way it was
    (fields, which sections were open), and refuse to say "restored" unless the whole before-state is on screen again."""
    want = f"Status: {prior['status']}"
    try:
        with marked(page):
            page.locator("#reopen").click()
            page.evaluate("""p => {
                const $ = id => document.getElementById(id);
                $('body').value = p.body; $('date').value = p.date;
                $('draft').open = p.draft_open; $('follow').open = p.follow_open;}""", prior)
            got = _wait_text(page.locator("#status"), want)
    except Exception as e:
        return Result(False, f"could not undo {action.label}: {type(e).__name__}: {str(e).splitlines()[0]}")
    now = snapshot(page, "invoice")
    keys = ("status", "body", "date", "receipt", "notice", "draft_open", "follow_open")
    wrong = [k for k in keys if now.get(k) != prior.get(k)]
    if got != want or wrong:
        return Result(False, f"expected the case back as it was, but {', '.join(wrong) or 'status'} differs on screen")
    return Result(True, f"restored '{prior['status']}'")
