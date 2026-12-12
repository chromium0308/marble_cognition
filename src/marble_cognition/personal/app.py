"""marble: Marble watches the owner's own work in their Marble Chrome window, learns their routines and offers help.

    uv run --extra desktop marble              # opens Marble Chrome and the glass window, bottom-right
    uv run --extra desktop marble --no-tray
    uv run --extra desktop marble --attach     # use the Chrome you already have open (started with remote debugging)

Press Option+L (Alt+L on Windows) in the Marble Chrome window to make Marble do what it learned right now,
without waiting for a pause. Steps that send, pay, delete or publish are still only offered.

Sign into your sites once in the Marble Chrome window. Click the dot for what Marble learned, Pause, Forget
everything and Quit. Everything stays in ~/.marble/personal/. See docs/PERSONAL.md.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from ..desktop import win_glass
from ..desktop.host import WebviewWindow
from ..desktop.tray import start_tray
from ..trust import TrustLedger
from .brain import Marble

HOME = Path.home() / ".marble" / "personal"
DEFAULT_CDP_URL = "http://127.0.0.1:9222"  # == capture.DEFAULT_CDP_URL (not imported: keeps this import light)
ACTIVITY = Path(__file__).with_name("activity.js")
TICK_S = 0.2


@dataclass
class Parts:
    """The eyes and the learner (builders A and B), swappable in tests."""

    open_chrome: Callable[..., Any]
    capture: Callable[..., Any]
    store: Callable[..., Any]
    learner: Any
    attach_chrome: Callable[..., Any] | None = None  # marble --attach: the person's own, already open Chrome


def real_parts() -> Parts:
    from . import routines
    from .capture import Capture, EpisodeStore, attach_chrome, open_chrome

    return Parts(open_chrome, Capture, EpisodeStore, routines, attach_chrome)


async def watch_activity(context: Any, on_activity: Callable[[Any, str], None], hooks: Any = None) -> None:
    async def report(source, kind) -> None:
        on_activity(source["page"], str(kind))

    script = ACTIVITY.read_text(encoding="utf-8")
    if hooks is not None:  # attach mode: installed tab by tab, watched origins only (capture.PageHooks)
        hooks.add("marblePersonalActivity", report, script)
        return
    await context.expose_binding("marblePersonalActivity", report)
    await context.add_init_script(script=script)
    for page in list(context.pages):
        try:  # pages already open don't run init scripts until they reload
            await page.evaluate(script)
        except Exception:
            pass


async def agent(pw: Any, window: Any, home: Path, stop: threading.Event, parts: Parts,
                ready: Callable[[Marble], None] = lambda _marble: None, cdp_url: str | None = None) -> None:
    """Open Marble Chrome, watch it, and run the loop until Quit or until Chrome closes.

    With ``cdp_url`` (marble --attach) Marble borrows the person's already open Chrome instead: it hooks only tabs on
    origins it may watch, and on the way out it disconnects, leaving Chrome and every tab open.
    """
    hooks = None
    closed = asyncio.Event()
    if cdp_url is None:
        context = await parts.open_chrome(pw, home / "chrome-profile")
        context.on("close", lambda _context=None: closed.set())
    else:
        from .capture import PageHooks, load_settings

        context = await parts.attach_chrome(pw, cdp_url)
        context.browser.on("disconnected", lambda _browser=None: closed.set())  # Chrome quit
        hooks = PageHooks(context, load_settings(home))
    try:
        store = parts.store(home)
        marble = Marble(store=store, learner=parts.learner, window=window, ledger=TrustLedger(home / "trust.json"),
                        home=home)
        # What Marble does itself (and anything while paused) must not be learned as the person's habit.
        append = store.append
        store.append = lambda e: None if marble.muted(e.tab_id, e.ts) else append(e)
        if hooks is None:
            capture = parts.capture(context, store, marble.on_event)
        else:
            capture = parts.capture(context, store, marble.on_event, hooks=hooks)
        marble.paused = capture.paused
        marble.on_pause = capture.pause
        await watch_activity(context, marble.activity, hooks)
        await capture.start()
        if hooks is not None:
            await hooks.start()
        ready(marble)
        await marble.relearn()
        while not (stop.is_set() or marble.quit or closed.is_set()):
            await marble.tick()
            await asyncio.sleep(TICK_S)
    finally:
        if hooks is not None:  # not ours: hand Ctrl+Z back, then only disconnect
            await hooks.release()
            try:
                await context.browser.close()  # a connected browser: disconnects, Chrome and its tabs stay open
            except Exception:  # already gone
                pass
        else:
            try:
                await context.close()
            except Exception:  # already gone
                pass


class _TrayRemote:
    """What the tray needs: whether Marble is paused, and somewhere to send its menu choices."""

    def __init__(self) -> None:
        self.marble: Marble | None = None

    @property
    def paused(self) -> bool:
        return self.marble is not None and self.marble.paused

    def on_action(self, msg: dict) -> None:
        if self.marble is not None:
            self.marble.on_action(msg)


def run(args: argparse.Namespace, webview: Any, parts: Parts | None = None, os_: Any = None) -> int:
    """The window on this (the GUI) thread, the agent on its own. -> exit code."""
    from playwright.async_api import async_playwright

    window = WebviewWindow(webview, os_=os_ if os_ is not None else win_glass.system())
    stop, done, remote = threading.Event(), threading.Event(), _TrayRemote()
    window.on_closed = stop.set
    window.create()
    tray = None if args.no_tray else start_tray(remote, extra=[("What Marble learned", "learned"),
                                                               ("Forget everything…", "forget_all")])
    failed: list[BaseException] = []

    async def main_loop() -> None:
        async with async_playwright() as pw:
            await agent(pw, window, args.home, stop, parts or real_parts(),
                        ready=lambda marble: setattr(remote, "marble", marble),
                        cdp_url=args.cdp_url if getattr(args, "attach", False) else None)

    def work() -> None:
        try:
            asyncio.run(main_loop())
        except BaseException as e:
            failed.append(e)
            print(f"marble: {type(e).__name__}: {e}", file=sys.stderr)
            if "ProcessSingleton" in str(e) or "already in use" in str(e):
                print("marble: Marble Chrome is already open. Close it (or the other `marble`) and try again.",
                      file=sys.stderr)
            if getattr(args, "attach", False) and ("connect" in str(e).lower() or isinstance(e, ValueError)):
                print(f"marble: couldn't use the Chrome at {args.cdp_url}. Quit Chrome, start it with "
                      "--remote-debugging-port (see docs/PERSONAL.md), then run `marble --attach` again.",
                      file=sys.stderr)
        finally:
            window.close()
            done.set()

    webview.start(work)
    stop.set()  # the window is gone: let the agent finish
    done.wait(20)
    if tray is not None:
        tray.stop()
    return 1 if failed else 0


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="marble", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--home", type=Path, default=HOME, help="where everything is kept (default ~/.marble/personal)")
    ap.add_argument("--no-tray", action="store_true", help="no system tray icon")
    ap.add_argument("--attach", action="store_true",
                    help="use the Chrome you already have open (started with --remote-debugging-port) instead of "
                         "Marble Chrome; quitting Marble leaves it and its tabs open. See docs/PERSONAL.md")
    ap.add_argument("--cdp-url", default=DEFAULT_CDP_URL,
                    help=f"with --attach: where that Chrome listens, on this computer (default {DEFAULT_CDP_URL})")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles can't print everything in cp1252
        sys.stdout.reconfigure(errors="replace")
    try:
        import webview
    except ImportError:
        raise SystemExit("marble needs the desktop extra: uv run --extra desktop marble") from None
    args.home.mkdir(parents=True, exist_ok=True)
    if args.attach:
        print(f"Marble is attaching to your Chrome at {args.cdp_url}. It watches your tabs there, except sites in "
              f"deny_origins ({args.home / 'settings.json'}). Quit Marble to disconnect; Chrome stays open.")
    else:
        print("Marble is starting. Work in the Marble Chrome window; Marble speaks up bottom-right.")
    return run(args, webview)


if __name__ == "__main__":
    sys.exit(main())
