"""lychee: open the offline Slack and Jira desks with the Lychee overlay; learn a task from one demonstration.

    uv run lychee                 # headed, two windows side by side; do the task once, then deliver the next bug
    uv run lychee --fresh         # forget the seed runs (and earlier live runs): Lychee knows nothing yet
    uv run lychee --smoke         # headless scripted end-to-end story, exit 0/1, screenshots in out/lychee/
    uv run lychee --llm-draft     # opt-in: an LLM drafts the summary + steps via Leash (LYCHEE_LLM=replay: recorded, offline)
    uv run lychee --status-file PATH
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import time
from datetime import datetime
from pathlib import Path

from .desks import jira_url, slack_url
from .draft import Drafter
from .overlay import install
from .recipe import RecipeStore
from .runtime import OUT, SEEDS, VIEWPORT, LycheeRuntime, write_not_running

HEADED_HINT = (
    "Lychee: Slack (left) and Jira (right) are open. Do the task once yourself: open a bug thread, copy the link, "
    "Create issue in Jira, fill it, Create, then reply in the thread with the key. Lychee learns it. Then click "
    "'Deliver next message' and pause on the new bug: Tab accepts, Esc dismisses, ? (or Ctrl+/ inside a text field) says why, 1-9 answer, u undoes. "
    "Close a window or press Ctrl+C to quit.")


class Logger:
    """stdout plus out/lychee/lychee.log."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, text: str) -> None:
        line = f"{datetime.now().strftime('%H:%M:%S')} {text}"
        print(line, flush=True)
        try:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def load_recipes(fresh: bool, runs_dir: Path, seeds: Path = SEEDS):
    return RecipeStore([] if fresh else [seeds, runs_dir]).all()


def launch(pw, headless: bool, log=print):
    try:
        return pw.chromium.launch(channel="chrome", headless=headless)
    except Exception as e:
        log(f"[browser] Chrome not available ({str(e).splitlines()[0][:80]}); using Playwright's Chromium")
        return pw.chromium.launch(headless=headless)


def close_browser(browser) -> None:
    for ctx in list(browser.contexts):
        try:
            ctx.close()
        except Exception:
            pass
    try:
        browser.close()
    except Exception:
        pass


def place_windows(ctx, slack, jira, log=print) -> bool:
    """Headed only: Slack on the left half of the screen, Jira on the right (Chrome DevTools window bounds)."""
    try:
        w, h, left, top = slack.evaluate("[screen.availWidth, screen.availHeight, screen.availLeft || 0, screen.availTop || 0]")
        half, ids = w // 2, []
        for i, page in enumerate((slack, jira)):
            cdp = ctx.new_cdp_session(page)
            wid = cdp.send("Browser.getWindowForTarget")["windowId"]
            ids.append(wid)
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {
                "left": left + i * half, "top": top, "width": half, "height": h, "windowState": "normal"}})
        if ids[0] == ids[1]:
            log("[browser] both desks share one window (tabs): side by side is not possible here")
            return False
        return True
    except Exception as e:
        log(f"[browser] could not place the windows side by side: {type(e).__name__}: {str(e).splitlines()[0][:100]}")
        return False


def open_desks(browser, recipes, *, out_dir: Path, runs_dir: Path | None = None, status_file: Path | None = None,
               headless: bool = True, slow_ms: int = 0, log=print, validate: bool = True, drafter=None) -> LycheeRuntime:
    """One offline context, two pages (Slack, Jira), overlay on both, runtime attached."""
    opts = {"viewport": {"width": VIEWPORT[0], "height": VIEWPORT[1]}} if headless else {"no_viewport": True}
    ctx = browser.new_context(offline=True, bypass_csp=True, **opts)
    inbox: list[dict] = []
    install(ctx, inbox.append)
    slack, jira = ctx.new_page(), ctx.new_page()
    for page in (slack, jira):
        page.set_default_timeout(8000)
    rt = LycheeRuntime(slack, jira, recipes, out_dir=out_dir, runs_dir=runs_dir, status_file=status_file, log=log,
                       slow_ms=slow_ms, validate=validate, viewport=VIEWPORT, drafter=drafter)
    rt.inbox = inbox
    slack.goto(slack_url())
    jira.goto(jira_url())
    if not headless:
        place_windows(ctx, slack, jira, log)
        slack.bring_to_front()
    rt.tick()
    return rt


def _parent_pid() -> int | None:
    try:
        return int(os.environ.get("LYCHEE_PARENT_PID", "")) or None
    except ValueError:
        return None


# Shared with the signal handler, which is installed first thing in main() (before any slow import or the browser launch).
_FLAG: dict[str, int] = {}
_HOLDER: dict[str, LycheeRuntime] = {}


def _stop(signum, _frame):
    # No I/O here: this runs between two bytecodes of the main thread, possibly inside its own print() (a
    # reentrant stdout write raises). Only set flags; the loop notices, closes the browser and exits 0.
    _FLAG["signum"] = signum
    rt = _HOLDER.get("rt")
    if rt is not None:
        rt.stop()


def install_signal_handlers() -> None:
    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)


def run_live(args) -> int:
    out = args.out
    log = Logger(out / "lychee.log")
    runs_dir = out / "runs"
    recipes = load_recipes(args.fresh, runs_dir)
    status_file = args.status_file or out / "status.json"
    holder, flag = _HOLDER, _FLAG
    parent_pid = _parent_pid()
    log(f"lychee: {len(recipes)} past run(s) loaded{' (--fresh: none)' if args.fresh else ''}; status file {status_file}")
    if flag:  # signalled before anything slow started
        log(f"[signal] {signal.Signals(flag['signum']).name}: shut down during startup")
        write_not_running(status_file)
        return 0
    from playwright.sync_api import sync_playwright  # slow import: after the signal handlers are in place

    with sync_playwright() as pw:
        browser = launch(pw, args.headless, log)
        rt = None
        try:
            if flag:  # SIGTERM during browser start: do not even open the desks
                log(f"[signal] {signal.Signals(flag['signum']).name}: shut down during startup")
                return 0
            drafter = Drafter.from_env(flag=args.llm_draft, log=log)
            if drafter is not None:
                log(f"lychee: LLM draft step on ({drafter.mode}, model {drafter.model}, {drafter.base_url if drafter.mode == 'live' else 'recorded drafts only'})")
            rt = open_desks(browser, recipes, out_dir=out, runs_dir=runs_dir, status_file=status_file,
                            headless=args.headless, slow_ms=0 if args.headless else 250, log=log, drafter=drafter)
            rt.parent_pid = parent_pid
            holder["rt"] = rt
            if flag:
                rt.stop()  # a signal arrived while the browser was starting
            else:
                log(HEADED_HINT)
            rt.run()
            if flag:
                log(f"[signal] {signal.Signals(flag['signum']).name}: shut down")
            elif rt.stop_reason:
                log(f"lychee: {rt.stop_reason}; shutting down")
            log(f"lychee: bye. accepts={rt.accepts} dismissals={rt.dismissals} filed={len(rt.results)}")
        finally:
            if rt is not None:
                rt.close()
            else:
                write_not_running(status_file)  # interrupted or failed during startup
            close_browser(browser)
    return 0


def main(argv: list[str] | None = None) -> int:
    if not (argv is not None and "--smoke" in argv) and not (argv is None and "--smoke" in sys.argv[1:]):
        install_signal_handlers()  # first thing: a SIGTERM during startup sets a flag instead of killing the process mid-import
    ap = argparse.ArgumentParser(prog="lychee", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--smoke", action="store_true", help="headless scripted end-to-end story; exit 0/1")
    ap.add_argument("--fresh", action="store_true", help="ignore the seed runs and earlier live runs")
    ap.add_argument("--status-file", type=Path, default=None, help="where the menu bar reads the status (default out/lychee/status.json)")
    ap.add_argument("--llm-draft", action="store_true", help="let an LLM (via Leash) draft the Jira summary and steps; you still confirm in the preview (or LYCHEE_LLM=1; LYCHEE_LLM=replay serves recorded drafts offline)")
    ap.add_argument("--headless", action="store_true", help="no visible windows (the smoke test always is)")
    ap.add_argument("--out", type=Path, default=OUT, help="runs, log, status and screenshots go here")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if args.smoke:
        from .smoke import smoke

        t0 = time.monotonic()
        code = smoke(args.out, args.status_file)
        print(f"smoke: {'OK' if code == 0 else 'FAILED'} in {time.monotonic() - t0:.1f} s")
        return code
    return run_live(args)


if __name__ == "__main__":
    sys.exit(main())
