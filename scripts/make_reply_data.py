"""Make synthetic training data for the reply classifier (brief 5.1b §1). Run once; commit the output.

    uv run --extra llm python scripts/make_reply_data.py                 # ~400 replies, $5 hard cap
    uv run --extra llm python scripts/make_reply_data.py --budget 2 --n 120
    uv run --extra llm python scripts/make_reply_data.py --list-models   # preflight: print the model ids the key can call

Two separate passes, both structured outputs with the model in ``OPENAI_DATA_MODEL``:
1. **Generate**: batches of short fictional customer replies aimed at one target each (every reply_issue and promise
   value, plus hard cases: negations, "paid last Friday", sarcasm, two issues at once). The generator labels its own
   replies.
2. **Label**: a fresh call that sees only the reply text labels it again.
Only rows where both passes agree on all four labels are kept (``data/reply_data/replies.jsonl``); the rest go to
``disagreements.jsonl`` for spot checks. Token usage and estimated cost are printed and a spend row is appended to
``LEDGER.md``. The run stops before any call that could take spend past ``--budget``.

The client is injectable (``run(client=...)``) so tests use a fake and CI never touches the network.
Fictional data only: no real companies or people.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from marble_cognition.learn.text import LABEL_GUIDE, LABELS, ReplyIssue, ReplyLabels, Promise, normalize

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data" / "reply_data" / "replies.jsonl"
DEFAULT_LEDGER = ROOT / "LEDGER.md"

# USD per 1M tokens (input, output). Estimates only; unknown models use the conservative fallback so the budget cap
# errs on the safe side. Override with --price-in / --price-out (or OPENAI_DATA_PRICE_IN / _OUT).
PRICES: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-5-nano": (0.05, 0.40),
    "gpt-5-mini": (0.25, 2.00),
}
FALLBACK_PRICE = (5.0, 20.0)

BATCH = 12
GEN_MAX_TOKENS = 6000
LABEL_MAX_TOKENS = 4000

# One target per generation call; cycled until --n replies are requested.
SPECS: tuple[str, ...] = (
    *(f"reply_issue={i}: the reply clearly raises '{i}'. Mix in a promise in some of them." for i in
      ("bank_details", "already_paid", "not_received", "copy", "wrong_amount", "dispute", "partial",
       "contact_change", "cant_pay")),
    *(f"reply_issue={i}: hard cases for '{i}': indirect wording, no obvious keywords, polite or curt." for i in
      ("bank_details", "already_paid", "not_received", "copy", "wrong_amount", "dispute", "partial",
       "contact_change", "cant_pay")),
    "reply_issue=none, promise=dated: a concrete pay-by day (weekday and/or date), no hedging, no condition.",
    "reply_issue=none, promise=dated, promise_hedged=true: a concrete date but softened (hope to, should, aim to).",
    "reply_issue=none, promise=dated, promise_conditional=true: a concrete date that depends on something "
    "(once approved, if the PO clears, pending sign-off).",
    "reply_issue=none, promise=vague: will pay but no concrete day (soon, next week, looking into it, payment run).",
    "reply_issue=none, promise=vague, promise_hedged=true: vague and softened (hopefully soon, should go out shortly).",
    "reply_issue=none, promise=vague, promise_conditional=true: vague and conditional (once finance approves).",
    "reply_issue=none, promise=negated: explicitly will NOT pay by the date asked, or says the Friday date won't happen.",
    "reply_issue=none, promise=negated: negation traps like \"we can't do Friday\" or \"not this week, sorry\".",
    "reply_issue=none, promise=none: acknowledgements, out-of-context questions, 'received, thanks' with no promise.",
    "hard: 'paid last Friday' style replies: a past date when payment was ALREADY made (already_paid, promise none).",
    "hard: negations that are NOT refusals ('no problem, we'll pay on the 14th', 'not a worry, paying Friday').",
    "hard: sarcasm or irritation ('oh great, another reminder') with the real meaning labelled.",
    "hard: two issues at once (e.g. a dispute plus new bank details, a copy request plus a new contact); "
    "reply_issue is the first in the priority order.",
    "hard: two issues at once mixed with a promise (e.g. partial payment Friday, rest after the credit note).",
)

GEN_SYSTEM = ("You write short fictional customer replies to an overdue-invoice reminder from a small supplier, "
              "for training a classifier. Today is Monday 7 December 2026. Use made-up company and person names "
              "only. Each reply is 1 to 3 sentences, plain email text, varied tone and wording. Label every reply "
              "you write.\n\n" + LABEL_GUIDE)
LABEL_SYSTEM = ("You label short customer replies to an overdue-invoice reminder. Today is Monday 7 December 2026. "
                "Label each numbered reply on its own.\n\n" + LABEL_GUIDE)


class GeneratedReply(BaseModel):
    reply: str
    reply_issue: ReplyIssue
    promise: Promise
    promise_hedged: bool
    promise_conditional: bool


class GeneratedBatch(BaseModel):
    replies: list[GeneratedReply]


class LabeledReply(ReplyLabels):
    index: int


class LabeledBatch(BaseModel):
    labels: list[LabeledReply]


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Spend:
    model: str
    budget: float
    price_in: float
    price_out: float
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    log: list[str] = field(default_factory=list)

    @property
    def cost(self) -> float:
        return (self.input_tokens * self.price_in + self.output_tokens * self.price_out) / 1e6

    def worst_case(self, prompt_chars: int, max_tokens: int) -> float:
        est_in = prompt_chars / 3  # generous chars-per-token
        return (est_in * self.price_in + max_tokens * self.price_out) / 1e6

    def check(self, prompt_chars: int, max_tokens: int) -> None:
        nxt = self.worst_case(prompt_chars, max_tokens)
        if self.cost + nxt > self.budget:
            raise BudgetExceeded(f"next call could cost up to ${nxt:.4f}; spent ${self.cost:.4f} of ${self.budget:.2f}")

    def add(self, usage: Any, what: str) -> None:
        self.calls += 1
        i = int(getattr(usage, "prompt_tokens", 0) or 0)
        o = int(getattr(usage, "completion_tokens", 0) or 0)
        self.input_tokens += i
        self.output_tokens += o
        line = f"call {self.calls:3d} {what:<9} in={i:6d} out={o:6d}  total est ${self.cost:.4f}"
        self.log.append(line)
        print(line, flush=True)


def prices_for(model: str, price_in: float | None = None, price_out: float | None = None) -> tuple[float, float]:
    env_in, env_out = os.environ.get("OPENAI_DATA_PRICE_IN"), os.environ.get("OPENAI_DATA_PRICE_OUT")
    base = PRICES.get(model)
    if base is None:  # longest known prefix (dated snapshots like gpt-4o-mini-2024-07-18)
        known = sorted((k for k in PRICES if model.startswith(k)), key=len, reverse=True)
        base = PRICES[known[0]] if known else FALLBACK_PRICE
    pin = price_in if price_in is not None else float(env_in) if env_in else base[0]
    pout = price_out if price_out is not None else float(env_out) if env_out else base[1]
    return pin, pout


def _parse(client: Any, spend: Spend, system: str, user: str, schema: type[BaseModel], max_tokens: int,
           what: str) -> BaseModel | None:
    spend.check(len(system) + len(user), max_tokens)
    resp = client.chat.completions.parse(
        model=spend.model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        response_format=schema,
        max_completion_tokens=max_tokens,
    )
    spend.add(getattr(resp, "usage", None), what)
    msg = resp.choices[0].message
    return getattr(msg, "parsed", None)


def generate_batch(client: Any, spend: Spend, spec: str, k: int) -> list[GeneratedReply]:
    user = f"Write {k} replies. Target: {spec}"
    out = _parse(client, spend, GEN_SYSTEM, user, GeneratedBatch, GEN_MAX_TOKENS, "generate")
    return list(out.replies) if out is not None else []


def label_batch(client: Any, spend: Spend, replies: list[str]) -> dict[int, dict[str, str]]:
    user = "Label these replies:\n" + "\n".join(f"{i}. {r}" for i, r in enumerate(replies))
    out = _parse(client, spend, LABEL_SYSTEM, user, LabeledBatch, LABEL_MAX_TOKENS, "label")
    if out is None:
        return {}
    return {lab.index: ReplyLabels(**lab.model_dump(exclude={"index"})).as_strings() for lab in out.labels}


def _strings(g: GeneratedReply) -> dict[str, str]:
    return ReplyLabels(**g.model_dump(exclude={"reply"})).as_strings()


def run(client: Any, model: str, n: int = 400, budget: float = 5.0, out_path: Path = DEFAULT_OUT,
        ledger_path: Path | None = DEFAULT_LEDGER, batch: int = BATCH, price_in: float | None = None,
        price_out: float | None = None) -> dict:
    """Generate, label, keep agreements, write files, log spend. Returns a summary dict."""
    pin, pout = prices_for(model, price_in, price_out)
    spend = Spend(model=model, budget=budget, price_in=pin, price_out=pout)
    kept: list[dict] = []
    rejected: list[dict] = []
    seen: set[str] = set()
    aborted = ""
    generated = 0
    calls = math.ceil(n / batch)
    try:
        for c in range(calls):
            spec = SPECS[c % len(SPECS)]
            k = min(batch, n - c * batch)
            gen = [g for g in generate_batch(client, spend, spec, k) if g.reply.strip()]
            fresh = []
            for g in gen:
                key = normalize(g.reply).lower()
                if key not in seen:
                    seen.add(key)
                    fresh.append(g)
            generated += len(fresh)
            if not fresh:
                continue
            second = label_batch(client, spend, [normalize(g.reply) for g in fresh])
            for i, g in enumerate(fresh):
                first = _strings(g)
                row = {"reply": normalize(g.reply), **first, "spec": spec}
                other = second.get(i)
                if other == first:
                    kept.append(row)
                else:
                    rejected.append({**row, "second_pass": other})
    except BudgetExceeded as e:
        aborted = str(e)
        print(f"ABORTED: {aborted}", file=sys.stderr)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for i, row in enumerate(kept):
        row["id"] = f"R{i + 1:04d}"
    with out_path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in kept:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    with (out_path.parent / "disagreements.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for row in rejected:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    agreement = len(kept) / generated if generated else 0.0
    counts = {lab: {v: sum(1 for r in kept if r[lab] == v) for v in vals} for lab, vals in LABELS.items()}
    summary = {
        "model": model, "generated": generated, "kept": len(kept), "agreement": round(agreement, 3),
        "calls": spend.calls, "input_tokens": spend.input_tokens, "output_tokens": spend.output_tokens,
        "est_cost_usd": round(spend.cost, 4), "price_per_m": [pin, pout], "budget": budget,
        "aborted": aborted, "counts": counts,
    }
    print(json.dumps(summary, indent=1))
    if ledger_path is not None:
        append_ledger(Path(ledger_path), summary)
    return summary


def append_ledger(path: Path, s: dict) -> None:
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    status = f"ABORTED ({s['aborted']})" if s["aborted"] else "spend"
    row = (f"| L11-data | {when} | reply data: generate + independent label pass, keep agreements "
           f"(scripts/make_reply_data.py) | est ${s['est_cost_usd']:.4f} of ${s['budget']:.2f} cap; {s['calls']} calls, "
           f"{s['input_tokens']} in / {s['output_tokens']} out tokens, model {s['model']} @ "
           f"${s['price_per_m'][0]}/${s['price_per_m'][1]} per 1M | both passes agree on all 4 labels | "
           f"kept {s['kept']}/{s['generated']} (pass agreement {s['agreement']:.1%}) | {status} | "
           f"data/reply_data/replies.jsonl |\n")
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        if text and not text.endswith("\n"):
            fh.write("\n")
        fh.write(row)


def load_dotenv(path: Path = ROOT / ".env") -> None:
    """Set missing env vars from a git-ignored .env. Never prints values."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip().removeprefix("export ").strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def main(argv: list[str] | None = None, client: Any = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--n", type=int, default=400, help="replies to request (default 400)")
    ap.add_argument("--budget", type=float, default=5.0, help="hard cap in USD (default 5)")
    ap.add_argument("--batch", type=int, default=BATCH)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    ap.add_argument("--price-in", type=float, default=None, help="USD per 1M input tokens (estimate)")
    ap.add_argument("--price-out", type=float, default=None, help="USD per 1M output tokens (estimate)")
    ap.add_argument("--list-models", action="store_true", help="print the model ids this key can call, then exit")
    args = ap.parse_args(argv)

    load_dotenv()
    if client is None:
        if not os.environ.get("OPENAI_API_KEY"):
            print("OPENAI_API_KEY is not set (put it in the git-ignored .env).", file=sys.stderr)
            return 2
        from openai import OpenAI  # `uv run --extra llm`

        client = OpenAI()
    if args.list_models:
        for m in sorted(m.id for m in client.models.list()):
            print(m)
        return 0
    model = os.environ.get("OPENAI_DATA_MODEL")
    if not model:
        print("OPENAI_DATA_MODEL is not set.", file=sys.stderr)
        return 2
    s = run(client, model, n=args.n, budget=args.budget, out_path=args.out, ledger_path=args.ledger,
            batch=args.batch, price_in=args.price_in, price_out=args.price_out)
    return 1 if s["aborted"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
