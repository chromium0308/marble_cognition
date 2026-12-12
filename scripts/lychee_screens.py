"""Fallback screenshots for docs/lychee/RUNBOOK.md: runs the real Lychee story headless and saves one PNG per beat.

    uv run python scripts/lychee_screens.py [--out docs/lychee/screens] [--no-compress]

Reuses the smoke-test Story helpers (src/marble_cognition/lychee/smoke.py); it changes no runtime behaviour. Everything is
fictional and offline. Output files (one per beat of the runbook):
    01-learned.png  02-quiet-typing-why.png  03-offer-matched.png  04-ask-priority.png  05-preview.png
    05b-preview-reply-row.png (the preview list scrolled to the Slack reply row)
    06-filed-undo.png  07-jira-new-ticket.png  08-chatter-silent-why.png  09-offer-matched-5-seeded.png and
    09b-ask-priority-seeded-split.png (extras, seeds + the live run)
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

from marble_cognition.lychee.app import close_browser, launch, load_recipes, open_desks
from marble_cognition.lychee.runtime import SEEDS
from marble_cognition.lychee.smoke import Story, check

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "lychee" / "screens")
    ap.add_argument("--no-compress", action="store_true")
    args = ap.parse_args()
    shots = args.out
    shots.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="lychee-screens-"))  # runs, status and logs stay out of the repo

    def quiet(_t: str) -> None:
        pass

    def emit(ok: bool, name: str, detail: str) -> None:
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)

    def snap(page, name: str) -> None:
        page.screenshot(path=str(shots / name))
        print(f"     saved {name}", flush=True)

    with sync_playwright() as pw:
        browser = launch(pw, headless=True)
        try:
            # --- pass 1: fresh; Lychee knows only what it learns from one demonstration ------------------------------
            rt = open_desks(browser, [], out_dir=work, runs_dir=work / "runs", log=quiet)
            st = Story(rt, work, "", emit)
            s, j = st.slack, st.jira
            st.demonstrate()
            snap(s, "01-learned.png")

            mid = st.deliver()
            st.btn(s, f"Open thread {mid}").click()
            s.get_by_label("Reply", exact=True).click()
            s.keyboard.type("checking the repro on my machine")
            st.settle(0.5)
            s.locator("#thread-root").click()  # caret leaves the field; '?' is ignored while a text field has focus
            st.settle(0.4)
            check(rt.mode == "silent", f"not quiet right after typing: {rt.mode}")
            s.keyboard.press("?")
            st.settle(0.3)
            check(st.state()["why"], "'?' did not open the reason")
            snap(s, "02-quiet-typing-why.png")
            s.keyboard.press("Escape")
            s.get_by_label("Reply", exact=True).fill("")  # drop the draft, then leave the field: the person has paused
            s.locator("#thread-root").click()
            st.settle(0.3)

            check(st.wait(lambda: rt.mode == "offer", 10), f"no offer (last: {rt.reason})")
            snap(s, "03-offer-matched.png")
            s.keyboard.press("Tab")
            check(st.wait(lambda: rt.mode == "ask", 5), "no question")
            snap(s, "04-ask-priority.png")
            s.keyboard.press("2")
            check(st.wait(lambda: rt.mode == "preview", 5), "no preview")
            snap(s, "05-preview.png")
            # the card's field list scrolls (max 190 px): the last row is the Slack reply text, hidden until scrolled
            s.evaluate("document.querySelector('lychee-overlay').shadowRoot.querySelector('dl').scrollTop = 1e5")
            st.settle(0.2)
            snap(s, "05b-preview-reply-row.png")
            n =len(rt.results)
            s.keyboard.press("Tab")
            check(st.wait(lambda: len(rt.results) > n, 20), "nothing filed")
            st.settle(0.4)
            check(rt.results[-1].ok, rt.results[-1].message)
            snap(s, "06-filed-undo.png")
            snap(j, "07-jira-new-ticket.png")

            check(st.wait(lambda: rt.undo_info is None, 8), "undo window never closed")
            st.deliver()
            st.settle(2.0)
            check(rt.mode == "silent" and "not a bug report" in rt.reason, f"chatter not silent: {rt.reason}")
            s.keyboard.press("?")
            st.settle(0.3)
            snap(s, "08-chatter-silent-why.png")
            s.keyboard.press("Escape")
            rt.close()
            rt.pages[0].context.close()

            # --- pass 2 (extra): seeds + the live run -> "Matched to 5 past runs" -------------------------------------
            recipes = load_recipes(False, work / "runs", SEEDS)
            rt = open_desks(browser, recipes, out_dir=work, runs_dir=work / "runs2", log=quiet)
            st = Story(rt, work, "seeded-", emit)
            mid = st.deliver()
            st.btn(st.slack, f"Open thread {mid}").click()
            st.slack.locator("#thread-root").click()
            check(st.wait(lambda: rt.mode == "offer", 12), f"no offer in the seeded pass (last: {rt.reason})")
            check(st.state()["sub"].startswith("Matched to 5 past runs"), f"headline: {st.state()['sub']!r}")
            snap(st.slack, "09-offer-matched-5-seeded.png")
            st.slack.keyboard.press("Tab")
            check(st.wait(lambda: rt.mode == "ask", 5), "no question in the seeded pass")
            check("split 2–1" in st.state()["chip"], f"question: {st.state()['chip']!r}")
            snap(st.slack, "09b-ask-priority-seeded-split.png")
            rt.close()
            rt.pages[0].context.close()
        finally:
            close_browser(browser)
    shutil.rmtree(work, ignore_errors=True)
    if not args.no_compress and sys.platform == "darwin":
        for p in sorted(shots.glob("*.png")):
            if p.stat().st_size > 350_000:
                subprocess.run(["sips", "-Z", "1100", str(p)], capture_output=True)
    for p in sorted(shots.glob("*.png")):
        print(f"{p.name}: {p.stat().st_size // 1024} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
