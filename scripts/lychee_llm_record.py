"""Record Lychee's LLM-drafted tickets (through Leash) into data/lychee_llm_cache/ so the demo can replay them offline.

    uv run python scripts/lychee_llm_record.py --dry-run                 # print the plan; no key needed, no call
    uv run python scripts/lychee_llm_record.py [--max-calls 5] [--budget-usd 0.50]

Drafts a summary + description for each synthetic bug message the Lychee demo uses (src/marble_cognition/lychee/desks/
messages.json). Needs Leash Local running and OPENAI_API_KEY in the environment (read from there only, never printed).
Each call is stored with the usage and the readout Leash itself reports at GET /api/stats; nothing is estimated here.
Stops at --max-calls, or as soon as the cost Leash reports has reached --budget-usd. Replay later with LYCHEE_LLM=replay.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from marble_cognition.lychee import draft as D
from marble_cognition.lychee.desks import DESKS_DIR
from marble_cognition.lychee.matcher import is_task

BUDGET_DEFAULT = 0.50


def demo_messages() -> list[dict]:
    data = json.loads((DESKS_DIR / "messages.json").read_text(encoding="utf-8"))
    return [m for m in data["seed"] + data["queue"] if is_task(m["text"])[0]]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="lychee_llm_record", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="print what would be sent; make no call")
    ap.add_argument("--max-calls", type=int, default=5, help="hard cap on model calls (default 5)")
    ap.add_argument("--budget-usd", type=float, default=BUDGET_DEFAULT, help="stop once Leash-reported cost reaches this (default 0.50)")
    ap.add_argument("--cache-dir", type=Path, default=None, help=f"default {D.CACHE_DIR}")
    args = ap.parse_args(argv)

    msgs = demo_messages()[: max(0, args.max_calls)]
    drafter = D.Drafter("live", cache_dir=args.cache_dir, log=print)
    print(f"lychee LLM record: {len(msgs)} call(s) planned, max {args.max_calls}, budget ${args.budget_usd:.2f}")
    print(f"  endpoint {drafter.base_url}  model {drafter.model}  stats {D.stats_url(drafter.base_url)}")
    print(f"  cache    {drafter.cache_dir}")
    print(f"  key      {'set in OPENAI_API_KEY' if os.environ.get('OPENAI_API_KEY', '').strip() else 'NOT SET (OPENAI_API_KEY)'}")
    for m in msgs:
        print(f"  - {m['id']} {drafter.path(D.cache_key(drafter.model, m['text'])).name}: {m['text'][:70]}")
    if args.dry_run:
        print("dry run: no call made, nothing written")
        return 0
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        print("error: OPENAI_API_KEY is not set; nothing recorded", file=sys.stderr)
        return 2

    calls = ok = 0
    spent = 0.0
    tok = {"input_tokens": 0, "output_tokens": 0}
    reported = {"cost": 0.0, "baseline": 0.0, "saved": 0.0}
    seen = {k: False for k in reported}
    for m in msgs:
        if spent >= args.budget_usd:
            print(f"budget reached (Leash reported ${spent:.4f} >= ${args.budget_usd:.2f}): stopping")
            break
        calls += 1
        d = drafter.draft(m["text"])
        if d is None:
            print(f"  {m['id']}: no draft (see the log line above)")
            continue
        ok += 1
        leash = d.get("leash") or {}
        for k in tok:
            tok[k] += int(d.get("usage", {}).get(k, 0))
        for k in reported:
            if isinstance(leash.get(k), (int, float)):
                reported[k] += leash[k]
                seen[k] = True
        spent += leash.get("cost", 0) if isinstance(leash.get("cost"), (int, float)) else 0
        print(f"  {m['id']}: {d['summary']!r}\n      {drafter.line(d)}")
    print(f"summary: {calls} call(s), {ok} recorded -> {drafter.cache_dir}")
    print(f"  API usage (response.usage): input {tok['input_tokens']} / output {tok['output_tokens']} tokens")
    parts = [f"{k} ${v:.4f}" for k, v in reported.items() if seen[k]]
    print("  Leash-reported (sum of its per-call entries): " + (", ".join(parts) if parts else "nothing (no lychee entries found in /api/stats)"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
