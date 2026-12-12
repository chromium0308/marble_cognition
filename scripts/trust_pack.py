"""Synthetic trust promotion pack: walks the follow-up rule Ask -> Offer -> Do on the reversible invoice desk, in one go.

    uv run python scripts/trust_pack.py --trust-file out/take-1/trust.json --user alex

Six fresh desks, each on the synthetic case INV-204: three questions answered "yes" (Ask), three offers accepted with Tab
(Offer), each left alone past the 5 s undo window so it counts as clean. The trust file then holds the rule at Do. Record
shots 04 to 06 with `uv run marble-demo --reversible --trust --user alex --trust-file <same file>`. Headless and offline;
fictional data only. Add `--shots <dir>` to keep a screenshot per session.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

from marble_cognition.browser.app import open_desk, scratch_profiles
from marble_cognition.gaps import Timing
from marble_cognition.policy import QuietPolicy
from marble_cognition.trust import DO, TrustLedger

KEY = "invoice-follow-up:schedule_follow_up"


def session(browser, ledger: TrustLedger, user: str, out: Path, shots: Path | None, n: int) -> tuple[str, str]:
    rt = open_desk(browser, "invoice", out=out, reversible=True, log=lambda *_: None, user_id=user,
                   store=scratch_profiles(out), trust=ledger, policy=QuietPolicy(trust=ledger),
                   timing=Timing(walked_off_ms=10**9))
    try:
        rt.page.get_by_role("button", name="INV-204 · Fern Workshop").click()
        rt.run(timeout_s=0.4)
        rt.page.get_by_role("button", name="Read latest reply").click()
        if not rt.run(until=lambda: rt.mode in ("ask", "offer", "act"), timeout_s=8):
            raise SystemExit(f"session {n}: no question, offer or action ({rt.nudge})")
        mode = rt.mode
        if shots:
            shots.mkdir(parents=True, exist_ok=True)
            rt.page.screenshot(path=str(shots / f"pack-{n}-{mode}.png"))
        if mode == "ask":
            rt.answer("yes")
        elif mode == "offer":
            rt.accept()
        if not rt.run(until=lambda: bool(rt.results), timeout_s=8) or not rt.results[-1][1].ok:
            raise SystemExit(f"session {n}: the write did not verify")
        rt.run(timeout_s=5.8)  # the undo window passes untouched
        return mode, ledger.standing(user, KEY).rung_name
    finally:
        rt.page.context.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--trust-file", type=Path, required=True, help="trust ledger to write (use a new scratch file)")
    ap.add_argument("--user", default="alex")
    ap.add_argument("--shots", type=Path, default=None)
    args = ap.parse_args(argv)
    if args.trust_file.exists():
        raise SystemExit(f"{args.trust_file} exists; give a new scratch file so the walk starts at Ask")
    ledger = TrustLedger(args.trust_file)
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        try:
            for n in range(1, 7):
                mode, rung = session(browser, ledger, args.user, Path(tmp) / f"s{n}", args.shots, n)
                print(f"session {n}: it {'asked' if mode == 'ask' else 'offered' if mode == 'offer' else 'acted'}; accepted -> rung now {rung}")
        finally:
            browser.close()
    s = ledger.standing(args.user, KEY)
    print(f"{KEY} for {args.user}: {s.rung_name}; trust file {args.trust_file}")
    return 0 if s.rung == DO else 1


if __name__ == "__main__":
    sys.exit(main())
