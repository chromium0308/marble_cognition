"""Lychee LLM ladder: at most 3 REAL calls through Leash on SYNTHETIC data, printing tokens and the model that answered.
Run it on the demo machine with Leash Local up. Never in CI.

Each call is ``POST {OPENAI_BASE_URL}/chat/completions`` with ``model=auto`` (Leash routes only Chat Completions). The
model, Leash's reason and its saving come from the ``x-leash-model`` / ``x-leash-reason`` / ``x-leash-saved-usd``
response headers (the model falls back to ``response.model``).

    uv run --extra llm python scripts/llm_ladder_live_check.py              # dry run: Leash check + what would be sent
    uv run --extra llm python scripts/llm_ladder_live_check.py --live       # 3 calls max, budget $0.10

Calls: (1) name a new routine (title + question + risky, one call), (2) the question for a branch, (3) extract issue
fields from a messy chat message. Refuses unless OPENAI_BASE_URL is a Leash gateway on this machine. Uses its own
empty cache under out/llm_ladder_live_check/ (so every call is real) and leaves ~/.marble alone. The key is never printed.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from marble_cognition.personal import ladder as L  # noqa: E402
from marble_cognition.personal import llm_assist as A  # noqa: E402
from marble_cognition.personal.contracts import LearnedRoutine, Step, Target  # noqa: E402

OUT = REPO / "out" / "llm_ladder_live_check"
SITE = "https://linear.example.test"
MESSY = ("hey can you file this one for me, the budget alert fires twice when a call is retried after a 429 so the "
         "dashboard counts the cost twice. pretty urgent, it's a bug. ping me at jane.doe@example.com if unclear")


def routine() -> LearnedRoutine:
    return LearnedRoutine(
        rule_id="syn-triage", origin=SITE, title="", support=3, evidence=["e1", "e2", "e3"],
        trigger=[Step(kind="click", target=Target(role="link", name="Inbox"))],
        steps=[Step(kind="click", target=Target(role="button", name="Labels")),
               Step(kind="click", target=Target(role="option", name="triage"))])


def branch() -> tuple[list[Step], list[list[Step]]]:
    return ([Step(kind="click", target=Target(role="button", name="Priority"))],
            [[Step(kind="click", target=Target(role="option", name=n))] for n in ("High", "Low")])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--live", action="store_true", help="make the (max 3) real calls; otherwise a dry run")
    ap.add_argument("--budget-usd", type=float, default=0.10)
    args = ap.parse_args(argv)

    problem = L.leash_problem()
    print(f"OPENAI_BASE_URL   {os.environ.get('OPENAI_BASE_URL', '(unset)')}")
    print(f"MARBLE_LLM_MODEL  {os.environ.get('MARBLE_LLM_MODEL', '(unset)')}")
    print(f"OPENAI_API_KEY    {'set' if os.environ.get('OPENAI_API_KEY') else '(unset)'}")
    print(f"Leash             {'OK' if not problem else 'REFUSED: ' + problem}")
    trig, opts = branch()
    plans = [("name a new routine", A.plan_describe_routine(routine())),
             ("branch question", A.plan_explain_branch(trig, opts)),
             ("messy message -> issue fields", A.plan_extract_message(MESSY))]
    for what, plan in plans:
        print(f"\n--- {what} ({plan.helper}): {len(plan.system) + len(plan.user)} chars sent")
        print(f"user: {plan.user}")
    if not args.live:
        print("\nDry run: nothing was sent. Add --live to make the calls.")
        return 0
    if problem:
        print("\nNot calling: Lychee only calls a model through Leash.")
        return 2

    shutil.rmtree(OUT, ignore_errors=True)
    assist = A.LLMAssist(cache_dir=OUT, budget_usd=args.budget_usd, max_calls=3)
    if not assist.enabled():
        print("\nNot calling: OPENAI_API_KEY unset or the openai package missing (use `uv run --extra llm`).")
        return 2
    total = 0
    for what, plan in plans:
        result, usage = assist.run_metered(plan)
        print(f"\n=== {what}")
        print(f"result : {json.dumps(result, ensure_ascii=False)}")
        print(f"usage  : {usage}")
        print(f"window : {L.label(usage)}")
        total += usage.tokens if usage else 0
    print(f"\ncalls made: {assist.calls} (max 3)   tokens: {total}   spend.json: {assist.spend_path.read_text() if assist.spend_path.exists() else '{}'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
