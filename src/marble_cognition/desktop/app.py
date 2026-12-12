"""marble-glass: Marble as a background process with one glass window docked bottom-right.

    uv run --extra desktop marble-glass                      # invoice desk; the agent's UI is the glass window
    uv run --extra desktop marble-glass --teach --fresh      # purchase desk, teach mode in the glass window
    uv run --extra desktop marble-glass --trust --reversible # trust ladder; saves that Ctrl+Z fully restores
    uv run --extra desktop marble-glass --gallery            # every window kind with sample data
    uv run marble-glass --gallery --screenshots out/glass    # the same, rendered headlessly to PNGs

The flags are marble-demo's. ``--in-page`` keeps the card on the desk page too. Quit from the window's dock (click the
dot), the tray icon, or by closing the desk.
"""
from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path
from tempfile import gettempdir
from typing import Any, Callable

from playwright.sync_api import sync_playwright

from ..browser.app import DEFAULT_CASE, _close, _launch, open_desk, scratch_profiles
from ..browser.desks import OUT
from ..profile import ProfileStore
from . import win_glass
from .drive import drive
from .gallery import gallery_html, screenshots
from .host import WebviewWindow
from .sink import DesktopOverlay
from .tray import start_tray


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="marble-glass", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--desk", choices=["invoice", "purchase", "expense"], default="invoice")
    ap.add_argument("--case", help="purchase (P-101..P-105, default P-104) or expense (E-301..E-304, default E-301)")
    ap.add_argument("--user", default="alex", help="profile to start as: alex | sam | new")
    ap.add_argument("--learn", action="store_true", help="let live use keep updating alex/sam's timing")
    ap.add_argument("--persist", action="store_true", help="work directly on the tracked data/profiles/")
    ap.add_argument("--teach", action="store_true", help="purchase desk in teach mode (learns rules from your demos)")
    ap.add_argument("--fresh", action="store_true", help="with --teach: forget this person's learned rules first")
    ap.add_argument("--learned-dir", type=Path, default=None, help="with --teach: where rules are kept")
    ap.add_argument("--trust", action="store_true", help="trust ladder: rules earn Offer then Do from your feedback")
    ap.add_argument("--trust-file", type=Path, default=None, help="where trust is kept")
    ap.add_argument("--reversible", action="store_true", help="invoice desk whose saves Ctrl+Z fully restores")
    ap.add_argument("--out", type=Path, default=OUT, help="screenshots and the scratch profiles go here")
    ap.add_argument("--in-page", action="store_true", help="keep the in-page card on the desk as well")
    ap.add_argument("--no-tray", action="store_true", help="no system tray icon")
    ap.add_argument("--gallery", action="store_true", help="show every window kind with sample data")
    ap.add_argument("--screenshots", type=Path, default=None, help="with --gallery: render PNGs headlessly and exit")
    return ap


def runtime_parts(args: argparse.Namespace) -> tuple[str, str | None, dict[str, Any]]:
    """(desk, case, DeskRuntime keyword arguments), the same way marble-demo builds them."""
    teach = None
    desk = args.desk
    if args.teach:
        from ..browser.teach import TeachController

        desk = "purchase"
        teach = TeachController.per_user(args.learned_dir)
        if args.fresh:
            teach.forget_everything(args.user)
    parts: dict[str, Any] = {"user_id": args.user, "learn_seeded": args.learn, "teach": teach}
    if args.trust:
        from ..policy import QuietPolicy
        from ..trust import DEFAULT_PATH, TrustLedger

        ledger = TrustLedger(args.trust_file or DEFAULT_PATH)
        parts.update(trust=ledger, policy=QuietPolicy(trust=ledger))
    case = (args.case or DEFAULT_CASE[desk]) if desk in DEFAULT_CASE else None
    return desk, case, parts


def run(args: argparse.Namespace, webview, launch: Callable[[Any], Any] | None = None, os_: Any = None) -> int:
    """The window on this (the GUI) thread, the agent on its own. -> exit code."""
    launch = launch or (lambda pw: _launch(pw, headless=False))
    window = WebviewWindow(webview, os_=os_ if os_ is not None else win_glass.system())
    sink = DesktopOverlay(window, in_page=args.in_page)
    stop, done = threading.Event(), threading.Event()
    window.on_closed = stop.set
    window.create()
    tray = None if args.no_tray else start_tray(sink)
    failed: list[BaseException] = []

    def agent() -> None:
        try:
            desk, case, parts = runtime_parts(args)
            with sync_playwright() as pw:
                browser = launch(pw)
                try:
                    parts["store"] = ProfileStore() if args.persist else scratch_profiles(args.out)
                    rt = open_desk(browser, desk, case, out=args.out, overlay=sink,
                                   reversible=args.reversible and desk == "invoice", **parts)
                    print(f"Marble is running on the {desk} desk. Tab accepts, Esc dismisses, ? shows why. "
                          "Quit from the dot, the tray icon, or close the desk.")
                    drive(rt, sink, stop)
                    rt.save_profile()
                    print(f"accepts={rt.counts['accepts']} dismissals={rt.counts['dismissals']} actions={len(rt.results)}")
                finally:
                    _close(browser)
        except BaseException as e:
            failed.append(e)
            print(f"marble-glass: {type(e).__name__}: {e}", file=sys.stderr)
        finally:
            window.close()
            done.set()

    webview.start(agent)
    stop.set()  # the window is gone: let the agent finish
    done.wait(20)
    if tray is not None:
        tray.stop()
    return 1 if failed else 0


def _import_webview():
    try:
        import webview
    except ImportError:
        raise SystemExit("marble-glass needs the desktop extra: uv run --extra desktop marble-glass") from None
    return webview


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles can't print "→"/"·" in cp1252
        sys.stdout.reconfigure(errors="replace")
    if args.gallery and args.screenshots:
        with sync_playwright() as pw:
            browser = _launch(pw, headless=True)
            try:
                for path in screenshots(browser, args.screenshots):
                    print(path)
            finally:
                _close(browser)
        return 0
    webview = _import_webview()
    if args.gallery:
        page = Path(gettempdir()) / "marble-glass-gallery.html"
        page.write_text(gallery_html(), encoding="utf-8")
        webview.create_window("Marble Glass gallery", url=page.as_uri(), width=1640, height=960)
        webview.start()
        return 0
    return run(args, webview)


if __name__ == "__main__":
    sys.exit(main())
