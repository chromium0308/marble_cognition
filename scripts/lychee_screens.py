"""Fallback screenshots for docs/lychee/RUNBOOK.md: runs the real Lychee story headless and saves one PNG per beat.

    uv run python scripts/lychee_screens.py [--out docs/lychee/screens] [--no-compress]

Reuses the smoke-test Story helpers (src/marble_cognition/lychee/smoke.py); it changes no runtime behaviour. Everything is
fictional and offline. It prints the exact card strings it saw next to each file name, so the runbook can quote them.
One file per beat of the runbook (old files are removed first):
    01-learned  02-quiet-typing-why  03-offer-matched  04-ask-labels  05-ask-priority  06-preview
    07-reply-confirm  08-filed-undo  09-jira-new-ticket  10-reply-skipped  11-chatter-silent-why
    12-offer-matched-5-seeded, 13-ask-labels-seeded and 14-ask-priority-seeded-split (extras: seeds + the live run)
"""
from __future__ import annotations

import argparse
import json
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
    for old in shots.glob("*.png"):
        old.unlink()
    work = Path(tempfile.mkdtemp(prefix="lychee-screens-"))  # runs, status and logs stay out of the repo

    def quiet(_t: str) -> None:
        pass

    def emit(ok: bool, name: str, detail: str) -> None:
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)

    def snap(page, name: str, story=None) -> None:
        page.screenshot(path=str(shots / name))
        d = story.state(page) if story else {}
        print(f"     saved {name}  {json.dumps({k: d[k] for k in ('chip', 'sub', 'options', 'status', 'hint', 'whyText', 'undo') if d.get(k)}, ensure_ascii=False)}", flush=True)

    with sync_playwright() as pw:
        browser = launch(pw, headless=True)
        try:
            # --- pass 1: fresh; Lychee knows only what it learns from one demonstration ------------------------------
            rt = open_desks(browser, [], out_dir=work, runs_dir=work / "runs", log=quiet)
            st = Story(rt, work, "", emit)
            s, j = st.slack, st.jira
            st.demonstrate()
            snap(s, "01-learned.png", st)

            mid = st.deliver()
            st.btn(s, f"Open thread {mid}").click()
            s.get_by_label("Reply", exact=True).click()
            s.keyboard.type("checking the repro on my machine")
            st.settle(0.5)
            check(rt.mode == "silent", f"not quiet while typing: {rt.mode}")
            s.keyboard.press("Control+/")  # the caret stays in the field: Ctrl+/ shows why without typing anything
            st.settle(0.3)
            check(st.state()["why"], "Ctrl+/ did not open the reason")
            snap(s, "02-quiet-typing-why.png", st)
            s.keyboard.press("Control+/")
            s.get_by_label("Reply", exact=True).fill("")  # drop the draft, then leave the field: the person has paused
            s.locator("#thread-root").click()
            st.settle(0.3)

            check(st.wait(lambda: rt.mode == "offer", 10), f"no offer (last: {rt.reason})")
            snap(s, "03-offer-matched.png", st)
            s.keyboard.press("Tab")
            check(st.wait(lambda: rt.mode == "ask", 5), "no question")
            check(st.state()["chip"].startswith("Add label"), f"first question: {st.state()['chip']!r}")
            snap(s, "04-ask-labels.png", st)
            s.keyboard.press(str(st.state()["options"].index("regression") + 1))
            check(st.wait(lambda: rt.mode == "ask" and "P1 or P2" in st.state()["chip"], 5), "no priority question")
            snap(s, "05-ask-priority.png", st)
            s.keyboard.press("2")
            check(st.wait(lambda: rt.mode == "preview", 5), "no preview")
            check(not st.state()["clipped"], "the preview scrolls: the reply row is below the fold")
            snap(s, "06-preview.png", st)
            n = len(rt.results)
            s.keyboard.press("Tab")  # files the Jira ticket only
            check(st.wait(lambda: rt.mode == "reply", 20), f"no reply confirmation ({rt.errors})")
            st.settle(0.3)
            snap(s, "07-reply-confirm.png", st)
            snap(j, "09-jira-new-ticket.png")
            s.keyboard.press("Tab")  # sends the Slack reply
            check(st.wait(lambda: len(rt.results) > n, 20), "nothing sent")
            st.settle(0.4)
            check(rt.results[-1].ok, rt.results[-1].message)
            snap(s, "08-filed-undo.png", st)

            # a second bug, this time the reply is skipped: Esc on the reply card keeps the ticket, undo is offered
            check(st.wait(lambda: rt.undo_info is None, 8), "undo window never closed")
            mid2 = s.evaluate("window.__slack.post({author: 'Ines Duarte', text: 'Checkout button does nothing on Edge since this morning. "
                              "Steps: 1) add any item to the cart 2) click Checkout 3) nothing happens. Worked yesterday.'})")
            check(st.wait(lambda: rt.mode == "offer" and rt.focus == mid2, 12), f"no offer for {mid2} (last: {rt.reason})")
            s.keyboard.press("Tab")
            for _ in range(4):
                check(st.wait(lambda: rt.mode in ("ask", "preview"), 5), f"no question/preview (mode {rt.mode})")
                if rt.mode != "ask":
                    break
                s.keyboard.press("1")
                st.settle(0.3)
            s.keyboard.press("Tab")
            check(st.wait(lambda: rt.mode == "reply", 20), "no reply confirmation for the second bug")
            s.keyboard.press("Escape")
            st.settle(0.4)
            check("reply skipped" in st.state()["status"], f"after Esc: {st.state()['status']!r}")
            snap(s, "10-reply-skipped.png", st)

            check(st.wait(lambda: rt.undo_info is None, 8), "undo window never closed")
            check(st.wait(lambda: not st.state()["status"], 8), "status line never cleared")
            st.deliver()
            st.settle(2.0)
            check(rt.mode == "silent" and "not a bug report" in rt.reason, f"chatter not silent: {rt.reason}")
            s.keyboard.press("?")
            st.settle(0.3)
            snap(s, "11-chatter-silent-why.png", st)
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
            snap(st.slack, "12-offer-matched-5-seeded.png", st)
            st.slack.keyboard.press("Tab")
            check(st.wait(lambda: rt.mode == "ask", 5), "no question in the seeded pass")
            snap(st.slack, "13-ask-labels-seeded.png", st)
            st.slack.keyboard.press(str(st.state()["options"].index("firefox, regression") + 1))
            check(st.wait(lambda: rt.mode == "ask" and "split 2–1" in st.state()["chip"], 5), f"question: {st.state()['chip']!r}")
            snap(st.slack, "14-ask-priority-seeded-split.png", st)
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
