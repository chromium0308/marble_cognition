"""Capture E4's verified, synthetic browser shots with the current main checkout."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from marble_cognition.browser.app import open_desk
from marble_cognition.browser.overlay import overlay_state
from marble_cognition.decider import RuleDecider
from marble_cognition.traces import REPO

# These shots need the actual product entry points. Never substitute a mock card.
PENDING = (
    ("01", "E1/L1/L3", "empty rule panel, verified demonstrations and Learned card"),
    ("02", "E1/L1/L3", "uncovered P-103, learned P-104 evidence and precedence question"),
    ("03", "L4/E1", "expense desk integrated with teaching and evaluation"),
    ("04", "L7", "per-rule Ask to Offer to Do and a reversible automatic draft"),
    ("05", "L7", "undo lowers the demonstrated rule's trust rung"),
    ("06", "L7/L10/L11", "pinned bank-details stop when a rule is already at Do"),
    ("07", "E2/L8", "Alex/Sam picker, distinct rules and measured timing"),
    ("08", "E3/L9", "away review with an unchanged desk and explicit Merge"),
    ("09", "L3/L7/E2", "why panel with learned evidence, owner and trust rung"),
)


def capture(runtime, out: Path, name: str, pause: float) -> None:
    path = out / f"{name}.png"
    runtime.page.screenshot(path=str(path))
    print(f"CAPTURE {path}", flush=True)
    if pause:
        runtime.run(timeout_s=pause)


def wait_for_mode(runtime, mode: str) -> None:
    if not runtime.run(until=lambda: runtime.mode == mode, timeout_s=10):
        reason = runtime.nudge.reason if runtime.nudge else "no nudge"
        raise RuntimeError(f"Expected {mode}, saw {runtime.mode}: {reason}")


def purchase(browser, out: Path, pause: float) -> None:
    runtime = open_desk(browser, "purchase", "P-104", out=out, decider=RuleDecider())
    page = runtime.page
    try:
        page.get_by_role("button", name="Check budget").click()
        page.get_by_role("button", name="Inspect vendors").click()
        wait_for_mode(runtime, "offer")
        proposal = runtime.nudge.proposal
        if not proposal or not proposal.action or proposal.action.params.get("queue") != "Vendor review":
            raise RuntimeError("P-104 did not offer Vendor review")
        capture(runtime, out, "f1-vendor-offer", pause)
        page.keyboard.press("Tab")
        expect_receipt(runtime, "#receipt", "P-104 → Vendor review")
        capture(runtime, out, "f1-vendor-receipt", pause)
    finally:
        page.context.close()


def expect_receipt(runtime, selector: str, text: str) -> None:
    if not runtime.run(until=lambda: bool(runtime.results), timeout_s=10):
        raise RuntimeError("The accepted action did not finish")
    if not runtime.results[-1][1].ok:
        raise RuntimeError(runtime.results[-1][1].message)
    expect(runtime.page.locator(selector)).to_have_text(text)


def invoice(browser, out: Path, pause: float) -> None:
    runtime = open_desk(browser, "invoice", out=out, decider=RuleDecider())
    page = runtime.page
    try:
        page.get_by_role("button", name="INV-204 · Fern Workshop").click()
        page.get_by_role("button", name="Read latest reply").click()
        wait_for_mode(runtime, "offer")
        proposal = runtime.nudge.proposal
        if not proposal or not proposal.action or proposal.action.kind != "schedule_follow_up":
            raise RuntimeError("INV-204 did not offer a follow-up")
        capture(runtime, out, "f2-follow-up-offer", pause)
        page.keyboard.press("Tab")
        expect_receipt(runtime, "#status", "Status: Follow-up on 2026-12-14")
        capture(runtime, out, "f2-follow-up-receipt", pause)
    finally:
        page.context.close()


def bank_details(browser, out: Path, pause: float) -> None:
    runtime = open_desk(browser, "invoice", out=out, decider=RuleDecider())
    page = runtime.page
    try:
        pack = [{
            "id": "INV-305",
            "name": "Birch Practice",
            "reply": "Please use our new bank details for future payments.",
        }]
        page.get_by_text("Load a case pack", exact=True).click()
        page.get_by_label("Case pack (JSON)").set_input_files({
            "name": "synthetic-bank-details.json",
            "mimeType": "application/json",
            "buffer": json.dumps(pack).encode("utf-8"),
        })
        page.get_by_role("button", name="INV-305 · Birch Practice").click()
        page.get_by_role("button", name="Read latest reply").click()
        wait_for_mode(runtime, "ask")
        page.keyboard.press("?")
        runtime.run(timeout_s=0.25)
        card = overlay_state(page)
        if not card["visible"] or "bank" not in f"{card['text']} {card['why']}".casefold():
            raise RuntimeError("The question did not identify the bank-details change")
        capture(runtime, out, "f3-bank-details-ask", pause)
        expect(page.locator("#status")).to_have_text("Status: Open")
        if runtime.results:
            raise RuntimeError("The bank-details case was written")
    finally:
        page.context.close()


def main() -> None:
    for stream in (sys.stdout, sys.stderr):  # a piped Windows console is cp1252: the receipts print arrows
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=REPO / "out" / "demo_v2")
    parser.add_argument("--pause-seconds", type=float, default=3, help="hold each captured screen for recording")
    parser.add_argument("--headless", action="store_true", help="run the same checks without visible windows")
    args = parser.parse_args()
    if args.pause_seconds < 0:
        parser.error("--pause-seconds must be nonnegative")
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)

    for shot, lane, feature in PENDING:
        print(f"SKIP {shot} [{lane}]: {feature} has no verified demo driver on this revision", flush=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=args.headless)
        try:
            purchase(browser, out, args.pause_seconds)
            invoice(browser, out, args.pause_seconds)
            bank_details(browser, out, args.pause_seconds)
        finally:
            browser.close()
    print("PASS 3 current-build scenes. Pending learning-arc shots were skipped.")


if __name__ == "__main__":
    main()
