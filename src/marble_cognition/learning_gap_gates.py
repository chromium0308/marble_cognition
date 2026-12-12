"""Headless desk replays for the resume gates."""

from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import sync_playwright

from .browser.app import open_desk
from .browser.desks import extract_facts, read_page, saved_result
from .decider import RuleDecider
from .models import INVOICE, PURCHASE, Phase
from .policy import QuietPolicy
from .profile.seed import seed
from .profile.store import ProfileStore
from .tracker import WorkflowTracker
from .traces import load_by_id


@contextmanager
def _desk(browser, tmp, store, desk="invoice"):
    invoice = desk == "invoice"
    workflow, _ = load_by_id(INVOICE if invoice else PURCHASE)
    runtime = open_desk(
        browser, desk, None if invoice else "P-104", out=tmp, log=lambda _: None,
        tracker=WorkflowTracker(workflow), policy=QuietPolicy(), decider=RuleDecider(),
        store=store, user_id="sam" if invoice else None, learn_seeded=False,
    )
    try:
        yield runtime
    finally:
        runtime.page.context.close()


def _walk_away(runtime):
    runtime.handle({"kind": "visibility", "hidden": True})
    return runtime.run(until=lambda: bool(runtime._gap and runtime._gap["card"]), timeout_s=5)


def _come_back(runtime):
    runtime.handle({"kind": "visibility", "hidden": False})
    return runtime.run(until=lambda: runtime.mode == "review", timeout_s=3)


def _read_invoice(runtime):
    runtime.page.get_by_role("button", name="INV-204", exact=False).click()
    runtime.page.get_by_role("button", name="Read latest reply").click()
    return runtime.run(until=lambda: runtime.tracker.state.phase is Phase.AT_DECISION, timeout_s=3)


def _snapshot(runtime):
    raw = read_page(runtime.page)
    return raw["status"], raw["fields"]


def _ready_branches(browser, tmp, store):
    with _desk(browser, tmp, store) as control:
        if not _read_invoice(control):
            return 0, 0
        facts = extract_facts(control.page, "invoice")
        planned = control.decider.propose(facts, control.tracker.state).action
        if planned is None or planned.kind != "schedule_follow_up":
            return 0, 0
        result = control.execute(planned, facts.case_id)
        if not result.ok:
            return 0, 0
        expected = result.message

    choices_ok = branches_ok = 0
    for choice in ("merge", "checkout", "close"):
        with _desk(browser, tmp, store) as runtime:
            if not _read_invoice(runtime):
                continue
            before = _snapshot(runtime)
            if not _walk_away(runtime):
                continue
            branch = runtime._gap["branch"]
            unchanged_while_away = _snapshot(runtime) == before and not runtime.results
            if not _come_back(runtime):
                continue
            unchanged_on_return = _snapshot(runtime) == before and not runtime.results
            branches_ok += bool(unchanged_while_away and unchanged_on_return and branch and branch.receipt == expected)
            result = runtime.review(choice)
            after = _snapshot(runtime)
            if choice == "merge":
                choices_ok += bool(result and result.ok and result.message == expected)
            elif choice == "checkout":
                saved = saved_result(extract_facts(runtime.page, "invoice"))
                choices_ok += bool(result and result.ok and saved is None and not runtime.results
                                   and runtime.page.locator("#date").input_value() == planned.params["date"])
            else:
                choices_ok += before == after and not runtime.results and runtime._gap is None
    return choices_ok, branches_ok


def _draft_branch(browser, tmp, store):
    with _desk(browser, tmp, store, "purchase") as runtime:
        runtime.page.get_by_role("button", name="Check budget").click()
        if not runtime.run(until=lambda: bool(runtime.tracker.state.history), timeout_s=3):
            return False
        before = runtime.page.locator("#receipt").text_content()
        if not _walk_away(runtime) or not _come_back(runtime):
            return False
        card = runtime._gap["card"]
        runtime.review("merge")
        return (before.strip() == "Not routed" and card.kind == "draft" and bool(card.question) and card.buttons == ("close",)
                and runtime._gap is not None and not runtime.results
                and runtime.page.locator("#receipt").text_content() == before)


def score_gap_gates(tmp: Path) -> dict[str, tuple[bool, str]]:
    store = ProfileStore(tmp / "resume-profiles")
    seed(store)
    with sync_playwright() as playwright:
        with playwright.chromium.launch(channel="chrome", headless=True) as browser:
            choices, branches = _ready_branches(browser, tmp, store)
            draft = _draft_branch(browser, tmp, store)
    return {
        "G-user-3": (choices == 3, f"{choices}/3 review choices matched the expected desk state"),
        "G-user-4": (draft, f"draft question with unchanged main desk={draft}"),
        "G-user-7": (branches == 3, f"{branches}/3 branch receipts matched with zero writes on main while away"),
    }
