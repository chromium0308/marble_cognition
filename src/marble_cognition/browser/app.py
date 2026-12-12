"""marble-demo: open a practice desk in Chrome with the quiet-coworker overlay.

    uv run marble-demo                         # invoice desk, headed, until the window closes
    uv run marble-demo --desk purchase --case P-104
    uv run marble-demo --desk expense --case E-301   # expense desk (our L4 workflow; E-301..E-304)
    uv run marble-demo --user sam              # start as Sam (alex | sam | new); switch from the overlay's picker
    uv run marble-demo --persist               # use data/profiles/ itself (default: a scratch copy, repo stays clean)
    uv run marble-demo --trust                 # per-rule trust ladder (Ask / Offer / Do); press T for the trust panel
    uv run marble-demo --smoke                 # headless scripted check of both desks, exit 0/1
    uv run marble-demo --teach [--fresh]       # purchase desk in teach mode: learn rules offline (MARBLE_LEARNER=simple)
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

from ..profile import PROFILES_DIR, ProfileStore
from .desks import OUT, VIEWPORT, Desk, desk_url
from .overlay import overlay_state
from .runtime import DeskRuntime

DEFAULT_CASE = {"purchase": "P-104", "expense": "E-301"}  # invoice starts on its queue, with no case open


def open_desk(browser, desk: Desk, case_id: str | None = None, out: Path = OUT, reversible: bool = False,
              teach=None, **parts) -> DeskRuntime:
    ctx = browser.new_context(offline=True, viewport=VIEWPORT[desk], bypass_csp=True)
    page = ctx.new_page()
    rt = DeskRuntime(page, desk, out_dir=out, teach=teach, **parts)
    rt.attach()
    page.goto(desk_url(desk, case_id, out, reversible))
    rt.start()
    return rt


def scratch_profiles(out: Path) -> ProfileStore:
    """A fresh working copy of the two tracked seeded profiles under `out/profiles` (git-ignored), so Forget me, Forget and
    live learning never touch tracked files. Re-copied on every start; `--persist` opts out."""
    dest = out / "profiles"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    for user in ("alex", "sam"):
        if (PROFILES_DIR / user).is_dir():
            shutil.copytree(PROFILES_DIR / user, dest / user)
    return ProfileStore(dest)


def _launch(pw, headless: bool):
    return pw.chromium.launch(channel="chrome", headless=headless)


def _close(browser) -> None:
    """Close every context, then the browser. Tolerates a window the person already closed."""
    for ctx in list(browser.contexts):
        try:
            ctx.close()
        except Exception:
            pass
    try:
        browser.close()
    except Exception:
        pass


def _wait_for_nudge(rt: DeskRuntime, modes: tuple[str, ...], timeout_s: float = 10) -> bool:
    return rt.run(until=lambda: rt.mode in modes, timeout_s=timeout_s)


def smoke_invoice(browser, out: Path) -> tuple[bool, str]:
    rt = open_desk(browser, "invoice", out=out)
    try:
        return _smoke_invoice(rt, out)
    finally:
        rt.page.context.close()


def _smoke_invoice(rt: DeskRuntime, out: Path) -> tuple[bool, str]:
    page = rt.page
    page.get_by_role("button", name="INV-204 · Fern Workshop").click()
    rt.run(timeout_s=0.5)
    page.get_by_role("button", name="Read latest reply").click()
    if not _wait_for_nudge(rt, ("offer", "ask")):
        return False, f"no offer after reading the reply (last: {rt.nudge.reason if rt.nudge else None})"
    if rt.mode == "ask":  # no trained reply model yet: the reply can't be read, so it asks; answer as demo-02's operator did
        page.screenshot(path=str(out / "smoke-invoice-ask.png"))
        page.locator("marble-overlay input").fill("follow up on 14/12")
        page.locator("marble-overlay input").press("Enter")
        if not _wait_for_nudge(rt, ("offer",), timeout_s=5):
            return False, f"answer did not turn into an offer ({rt.nudge.reason})"
    page.screenshot(path=str(out / "smoke-invoice-offer.png"))
    action = rt.nudge.proposal.action if rt.nudge.proposal else None
    if rt.mode != "offer" or action is None or action.kind != "schedule_follow_up":
        return False, f"expected a follow-up offer, got {rt.mode}: {rt.nudge.reason}"
    page.keyboard.press("Tab")  # focus is on "Read latest reply" (not a field), so the overlay takes it
    rt.run(until=lambda: bool(rt.results), timeout_s=10)
    status = " ".join((page.locator("#status").text_content() or "").split())
    card = overlay_state(page)
    page.screenshot(path=str(out / "smoke-invoice-done.png"))
    ok = bool(rt.results) and rt.results[-1][1].ok and status == f"Status: Follow-up on {action.params['date']}"
    return ok, f"offer '{action.label}' -> Tab -> {status!r}; overlay: {card['status']!r}"


def smoke_purchase(browser, out: Path, case_id: str = "P-104", expected: str = "Vendor review") -> tuple[bool, str]:
    rt = open_desk(browser, "purchase", case_id, out=out)
    try:
        return _smoke_purchase(rt, out, case_id, expected)
    finally:
        rt.page.context.close()


def _smoke_purchase(rt: DeskRuntime, out: Path, case_id: str, expected: str) -> tuple[bool, str]:
    page = rt.page
    page.get_by_role("button", name="Check budget").click()
    rt.run(timeout_s=0.4)
    page.get_by_role("button", name="Inspect vendors").click()
    if not _wait_for_nudge(rt, ("offer", "ask")):
        return False, f"no offer/ask after inspecting vendors (last: {rt.nudge.reason if rt.nudge else None})"
    path = rt.mode
    if rt.mode == "ask":  # the agent asked: answer it the way the operator did in the demonstrations
        page.screenshot(path=str(out / "smoke-purchase-ask.png"))
        page.locator("marble-overlay input").fill(expected)
        page.locator("marble-overlay input").press("Enter")
        if not _wait_for_nudge(rt, ("offer",), timeout_s=5):
            return False, f"answer did not turn into an offer ({rt.nudge.reason})"
        path = "ask -> answer -> offer"
    page.screenshot(path=str(out / "smoke-purchase-offer.png"))
    action = rt.nudge.proposal.action if rt.nudge.proposal else None
    if action is None or action.params.get("queue") != expected:
        return False, f"expected an offer to route to {expected}, got {action.label if action else None}"
    page.keyboard.press("Tab")
    rt.run(until=lambda: bool(rt.results), timeout_s=10)
    receipt = " ".join((page.locator("#receipt").text_content() or "").split())
    page.screenshot(path=str(out / "smoke-purchase-done.png"))
    ok = bool(rt.results) and rt.results[-1][1].ok and receipt == f"{case_id} → {expected}"
    return ok, f"{path} '{action.label}' -> Tab -> receipt {receipt!r}"


PROFILE_CASES = [{"id": "INV-311", "name": "Birch Studio", "reply": "We will pay by the end of next week."}]


def smoke_profiles(browser, out: Path) -> tuple[bool, str]:
    """Same case, two people: Alex gets a follow-up on the Monday after, Sam a reminder; each cites their own rule."""
    from ..profile import ProfileStore
    from ..profile.seed import seed

    with TemporaryDirectory() as tmp:
        store = ProfileStore(tmp)
        seed(store)
        rt = open_desk(browser, "invoice", out=out, user_id="alex", store=store)
        try:
            return _smoke_profiles(rt, out, Path(tmp))
        finally:
            rt.page.context.close()


def smoke_teach(browser, out: Path) -> tuple[bool, str]:
    """Teach mode, offline: P-102 asked, answered, routed, then Why -> Learned -> Keep leaves one rule behind."""
    import tempfile

    from ..learn.store import RuleStore
    from ..models import PURCHASE
    from .teach import TeachController

    with tempfile.TemporaryDirectory() as tmp:
        teach = TeachController(RuleStore(PURCHASE, Path(tmp)), log=lambda *_: None)
        rt = open_desk(browser, "purchase", "P-102", out=out, teach=teach)
        try:
            return _smoke_teach(rt, out)
        finally:
            rt.page.context.close()


def _smoke_profiles(rt: DeskRuntime, out: Path, work: Path) -> tuple[bool, str]:
    page = rt.page
    cases = work / "cases.json"
    cases.write_text(json.dumps(PROFILE_CASES), encoding="utf-8")
    page.locator("#load").set_input_files(str(cases))
    page.get_by_role("button", name="INV-311 · Birch Studio").click()
    rt.run(timeout_s=0.5)
    page.get_by_role("button", name="Read latest reply").click()
    got: dict[str, str] = {}
    for user in ("alex", "sam"):
        if user != rt.user_id:
            page.locator("marble-overlay select").select_option(user)
            rt.run(until=lambda: rt.user_id == user, timeout_s=5)
        if not _wait_for_nudge(rt, ("offer",), timeout_s=10):
            return False, f"{user}: no offer ({rt.nudge.reason if rt.nudge else None})"
        p = rt.nudge.proposal
        page.screenshot(path=str(out / f"smoke-profile-{user}.png"))
        if not (p.rule_id or "").startswith("personal:") or "Your rule" not in p.rationale:
            return False, f"{user}: proposal doesn't cite their own rule ({p.rationale})"
        got[user] = p.action.label
        rt.run(timeout_s=0.5)
    ok = got["alex"].startswith("Schedule follow-up") and got["sam"].startswith("Draft reminder")
    return ok, f"alex -> {got['alex']!r}; sam -> {got['sam']!r}"


def _smoke_teach(rt: DeskRuntime, out: Path) -> tuple[bool, str]:
    page = rt.page
    page.get_by_role("button", name="Check budget").click()
    rt.run(timeout_s=0.4)
    page.get_by_role("button", name="Inspect vendors").click()
    if not _wait_for_nudge(rt, ("ask",)):
        return False, f"no question with an empty rule set (last: {rt.nudge.reason if rt.nudge else None})"
    page.locator("marble-overlay input").fill("Vendor review")
    page.locator("marble-overlay input").press("Enter")
    if not _wait_for_nudge(rt, ("offer",), timeout_s=5):
        return False, f"answer did not turn into an offer ({rt.nudge.reason})"
    page.mouse.click(5, 700)
    page.keyboard.press("Tab")
    rt.run(until=lambda: rt.teach.stage == "why", timeout_s=10)
    if rt.teach.stage != "why":
        return False, f"no why prompt after the verified route (stage {rt.teach.stage})"
    page.locator("marble-teach input.why").fill("The preferred vendor is inactive.")
    page.locator("marble-teach button.learn").click()
    rt.run(until=lambda: rt.teach.stage == "learned", timeout_s=5)
    page.screenshot(path=str(out / "smoke-teach-learned.png"))
    card = " ".join(page.evaluate("() => window.__teach.state().card").split())
    page.locator("marble-teach button.keep").click()
    rt.run(until=lambda: bool(rt.teach.store.ruleset.rules), timeout_s=5)
    rules = [r.id for r in rt.teach.store.ruleset.rules]
    ok = rules == ["preferred_inactive"] and card.startswith("Learned: if the preferred vendor is inactive → Vendor review")
    return ok, f"ask -> answer -> Tab -> why -> {card!r} -> Keep -> rules {rules}"


def smoke(out: Path = OUT) -> int:
    out.mkdir(parents=True, exist_ok=True)
    results = []
    with sync_playwright() as pw:
        browser = _launch(pw, headless=True)
        try:
            for name, fn in (("invoice INV-204", smoke_invoice), ("purchase P-104", smoke_purchase),
                             ("profiles alex/sam", smoke_profiles), ("teach P-102", smoke_teach)):
                try:
                    ok, detail = fn(browser, out)
                except Exception as e:
                    ok, detail = False, f"{type(e).__name__}: {e}"
                results.append(ok)
                print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
        finally:
            _close(browser)
    print(f"smoke: {sum(results)}/{len(results)} passed; screenshots in {out}")
    return 0 if all(results) else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="marble-demo", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--desk", choices=["invoice", "purchase", "expense"], default="invoice")
    ap.add_argument("--case", help="purchase (P-101..P-105, default P-104) or expense (E-301..E-304, default E-301)")
    ap.add_argument("--user", default="alex", help="profile to start as: alex | sam | new")
    ap.add_argument("--learn", action="store_true",
                    help="let live use keep updating alex/sam's timing (default: seeded people stay frozen; new people learn)")
    ap.add_argument("--persist", action="store_true",
                    help="work directly on the tracked data/profiles/ (default: a scratch copy under --out, so the repo stays clean)")
    ap.add_argument("--smoke", action="store_true", help="headless scripted check of both desks; exit 0/1")
    ap.add_argument("--teach", action="store_true", help="purchase desk in teach mode (learns rules from your demos, offline)")
    ap.add_argument("--fresh", action="store_true", help="with --teach: forget this person's learned rules first")
    ap.add_argument("--learned-dir", type=Path, default=None, help="with --teach: where rules are kept (default data/learned)")
    ap.add_argument("--trust", action="store_true",
                    help="trust ladder: rules earn Offer then Do from your feedback (kept per person, see --user)")
    ap.add_argument("--trust-file", type=Path, default=None, help="where trust is kept (default data/learned/trust.json)")
    ap.add_argument("--reversible", action="store_true",
                    help="invoice desk variant whose saves Ctrl+Z fully restores, so a rule at Do can act live")
    ap.add_argument("--out", type=Path, default=OUT, help="screenshots go here")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles can't print "→"/"·" in cp1252
        sys.stdout.reconfigure(errors="replace")
    if args.smoke:
        return smoke(args.out)
    teach = None
    if args.teach:
        from .teach import TeachController

        args.desk = "purchase"
        teach = TeachController.per_user(args.learned_dir)
        if args.fresh:
            teach.forget_everything(args.user)
    parts = {"user_id": args.user, "learn_seeded": args.learn, "teach": teach}
    if args.trust:
        from ..policy import QuietPolicy
        from ..trust import DEFAULT_PATH, TrustLedger

        ledger = TrustLedger(args.trust_file or DEFAULT_PATH)
        parts.update(trust=ledger, policy=QuietPolicy(trust=ledger))
    with sync_playwright() as pw:
        browser = _launch(pw, headless=False)
        try:
            parts["store"] = ProfileStore() if args.persist else scratch_profiles(args.out)
            case = (args.case or DEFAULT_CASE[args.desk]) if args.desk in DEFAULT_CASE else None
            rt = open_desk(browser, args.desk, case, out=args.out,
                           reversible=args.reversible and args.desk == "invoice", **parts)
            print(f"Marble overlay on the {args.desk} desk. Tab accepts, Esc dismisses, ? shows why. "
                  + ("Teach mode: route a case, say why, Keep the rule. " if teach else "") + "Close the window to quit.")
            rt.run()
            rt.save_profile()
            print(f"accepts={rt.counts['accepts']} dismissals={rt.counts['dismissals']} actions={len(rt.results)}")
        finally:
            _close(browser)
    return 0


if __name__ == "__main__":
    sys.exit(main())
