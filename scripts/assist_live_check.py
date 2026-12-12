"""D4: one live call per personal/llm_assist.py helper on SYNTHETIC routines. The coordinator runs this, never CI.

    uv run python scripts/assist_live_check.py --dry-run                      # shows exactly what would be sent; no network, no key
    uv run --extra llm python scripts/assist_live_check.py --live --max-calls 3 --budget-usd 0.10    # PAID, tiny

Reads OPENAI_API_KEY (and OPENAI_BASE_URL for Leash) from the environment only; the key is never printed. Uses its own
cache and spend file under ``out/assist_live_check/`` so the check starts from $0 and leaves ``~/.marble`` alone.
Without ``--live`` it is a dry run.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from marble_cognition.personal import llm_assist as A  # noqa: E402
from marble_cognition.personal.contracts import Episode, LearnedRoutine, PageEvent, Step, Target  # noqa: E402

OUT = REPO / "out" / "assist_live_check"
GH = "https://github.com"
BILLING = "https://billing.example.test"
PLANTED = ("PLANTED-DO-NOT-SEND", "4111-FAKE-CARD", "secret-selector", "token=abc")


def _ev(ts: float, kind: str, path: str, name: str = "", role: str = "button", title: str = "", **kw) -> PageEvent:
    tg = Target(role=role, name=name, tag="button", selector="#secret-selector") if name else None
    return PageEvent(ts=ts, tab_id="t1", url=f"{GH}{path}", origin=GH, title=title, kind=kind, target=tg, **kw)  # type: ignore[arg-type]


def github_routine() -> LearnedRoutine:
    return LearnedRoutine(
        rule_id="syn-gh-triage", origin=GH, title="", support=5, evidence=["e1", "e2"],
        trigger=[Step(kind="navigate", url=f"{GH}/acme-demo/widgets/issues/412")],
        steps=[Step(kind="click", target=Target(role="button", name="Labels")),
               Step(kind="click", target=Target(role="menuitem", name="triage"))])


def invoice_routine() -> LearnedRoutine:
    return LearnedRoutine(
        rule_id="syn-inv-download", origin=BILLING, title="Download each new invoice as a PDF", support=3, evidence=["e3"],
        trigger=[Step(kind="navigate", url=f"{BILLING}/invoices/INV-204?tab=details")],
        steps=[Step(kind="click", target=Target(role="link", name="Download PDF", href=f"{BILLING}/invoices/INV-204.pdf?token=abc")),
               Step(kind="click", target=Target(role="button", name="Send payment", selector="#secret-selector"),
                    value="4111-FAKE-CARD")])


def ambiguous_episodes() -> list[Episode]:
    def ep(i: str, end: str) -> Episode:
        evs = [_ev(1, "navigate", "/acme-demo/widgets/issues/new", title="New issue"),
               _ev(2, "input", "/acme-demo/widgets/issues/new", "Title", "textbox", value_class="text", value="PLANTED-DO-NOT-SEND"),
               _ev(3, "click", "/acme-demo/widgets/issues/new", end, "button")]
        return Episode(id=i, tab_id="t1", origin=GH, started=1, ended=3, events=evs)
    return [ep("a", "Submit new issue"), ep("b", "Save as draft"), ep("c", "Submit new issue")]


def plans() -> list[A.Plan]:
    """One per helper: name (GitHub triage), ambiguity (two endings), risky (invoice 'Send payment' step)."""
    inv = invoice_routine()
    out = [A.plan_name_routine(github_routine()), A.plan_explain_ambiguity(ambiguous_episodes()),
           A.plan_classify_risky(inv.steps[1], inv)]
    return [p for p in out if p is not None]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print the sanitised payloads and the cost estimate; no network (default)")
    ap.add_argument("--live", action="store_true", help="make the paid calls")
    ap.add_argument("--max-calls", type=int, default=3)
    ap.add_argument("--budget-usd", type=float, default=0.10)
    ap.add_argument("--cache-dir", default=str(OUT / "cache"))
    a = ap.parse_args(argv)
    live = a.live and not a.dry_run
    assist = A.LLMAssist(cache_dir=a.cache_dir, budget_usd=a.budget_usd, max_calls=a.max_calls)
    todo = plans()[: a.max_calls]
    est = sum(A.estimate_usd(assist.model, p) for p in todo)
    print(f"mode: {'LIVE' if live else 'dry run (no network)'}  model: {assist.model}  helpers: {len(todo)}")
    print(f"max calls: {a.max_calls}  budget: ${a.budget_usd:.2f}  worst-case estimate: ${est:.4f}  cache: {a.cache_dir}")
    print(f"OPENAI_BASE_URL set: {bool(os.environ.get('OPENAI_BASE_URL'))}  key present: {bool(os.environ.get('OPENAI_API_KEY'))}")
    for p in todo:
        print(f"\n[{p.helper}] worst-case ${A.estimate_usd(assist.model, p):.4f}\n  user payload (sanitised): {p.user}")
    leaked = [s for s in PLANTED if any(s in p.user or s in p.system for p in todo)]
    print(f"\nprivacy check: planted values found in payloads: {leaked or 'none'}")
    if leaked:
        return 1
    if not live:
        return 0
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        print("no OPENAI_API_KEY in the environment: nothing sent", file=sys.stderr)
        return 2
    results = [(p.helper, assist.run(p)) for p in todo]
    print()
    for name, r in results:
        print(f"{name}: {r!r}")
    print(f"\ncalls: {assist.calls}  spent: ${assist.spent_usd():.5f} of ${a.budget_usd:.2f}")
    return 0 if all(r is not None for _, r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
