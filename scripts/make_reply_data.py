"""Make synthetic training data for the reply classifier (brief 5.1b §1). Run once; commit the output.

    uv run python scripts/make_reply_data.py --dry-run --model gpt-4o-mini        # FREE: plan, tokens, cost; no key, no network
    uv run --extra llm python scripts/make_reply_data.py --model gpt-4o-mini --n 400 --max-calls 70 --budget-usd 2
    uv run --extra llm python scripts/make_reply_data.py --list-models   # preflight: print the model ids the key can call

Every client comes from ``marble_cognition.llm.openai_client`` (honours ``OPENAI_BASE_URL``, so the Leash gateway works);
``MARBLE_LLM_MODEL`` overrides the model when set. The model is otherwise ``--model`` or ``OPENAI_DATA_MODEL``.

Two separate passes, both structured outputs with the model in ``OPENAI_DATA_MODEL``:
1. **Generate**: batches of short fictional customer replies aimed at one target each (every reply_issue and promise
   value, plus hard cases: negations, "paid last Friday", sarcasm, two issues at once). The generator labels its own
   replies.
2. **Label**: a fresh call that sees only the reply text labels it again.
Only rows where both passes agree on all four labels are kept (``data/reply_data/replies.jsonl``); the rest go to
``disagreements.jsonl`` for spot checks. Token usage and estimated cost are printed and a spend row is appended to
``LEDGER.md``. The run stops before any call that could take spend past ``--budget-usd`` (cost so far comes from the
``usage`` of every response, plus the worst case of the next call) and before call number ``--max-calls`` + 1.
Output goes to a NEW file (default ``data/reply_data/replies_llm.jsonl``, next to the template data
``replies_offline.jsonl``); the script refuses to overwrite an existing file. A manifest ``<out stem>.manifest.json``
records the model, the call count, the total usage and the estimated cost. Rows that contain an email address, URL or
phone number are dropped, so the data stays synthetic.

The client is injectable (``run(client=...)``) so tests use a fake and CI never touches the network.
Fictional data only: no real companies or people.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from marble_cognition.llm import model_override, openai_client
from marble_cognition.learn.text import LABEL_GUIDE, LABELS, ReplyIssue, ReplyLabels, Promise, normalize

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "data" / "reply_data" / "replies_llm.jsonl"
TEMPLATE_DATA = ROOT / "data" / "reply_data" / "replies_offline.jsonl"  # never written here
DEFAULT_MODEL = "gpt-4o-mini"  # dry-run default only; a paid run needs --model or OPENAI_DATA_MODEL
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
FALLBACK_PRICE = (5.0, 20.0)  # unknown model (incl. the Leash alias "auto"): assume an expensive one

# Dry-run token model. Input counts chars/3 (generous); output is per reply: the JSON for one reply plus its labels
# is ~70 tokens for generation (reply text + 4 labels), ~25 for the separate label pass. The worst case is the
# per-call ``max_completion_tokens`` cap.
IN_CHARS_PER_TOKEN = 3
GEN_OUT_TOKENS_PER_REPLY = 70
LABEL_OUT_TOKENS_PER_REPLY = 25
DEFAULT_MAX_CALLS = 100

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

# D1b: harder guardrail specs, only reachable through --focus (the default run is unchanged).
# Written from the DEV set's misses (heldout_paraphrases), never from the blind set.
EXTRA_SPECS: tuple[str, ...] = (
    "reply_issue=already_paid: 'already_paid' hard v2: settled/remitted/cleared/sent the money with a past date "
    "('remitted on the 3rd', 'already settled', 'cleared ages ago, check your bank statement'); some sarcastic or irritated.",
    "reply_issue=already_paid: 'already_paid' hard v2: payment already made PLUS a second complaint (wrong amount, missing "
    "copy, dispute); the label stays already_paid by priority. Some mix in a few German, French or Spanish words.",
    "reply_issue=dispute: 'dispute' hard v2: contesting the charge without the word dispute ('we contest this', 'void it', "
    "'the consultant never turned up', 'project was cancelled', 'escalating to legal', 'unjustified'); some sarcastic.",
    "reply_issue=dispute: 'dispute' hard v2: partial disputes (one line item contested, the rest fine) and disputes "
    "combined with cash being tight or a refusal to pay; some mix in a few German, French or Spanish words.",
    "reply_issue=bank_details: 'bank_details' hard v2: new or revised account details mentioned in passing or as an aside "
    "('by the way, our bank has changed', 'use the revised IBAN for this and future payments', with a made-up IBAN), "
    "sometimes alongside another request.",
)


def focus_specs(focus: str) -> tuple[str, ...]:
    """The specs that name one of the comma-separated issues; all specs when ``focus`` is empty."""
    names = [f.strip() for f in focus.split(",") if f.strip()]
    if not names:
        return SPECS
    chosen = tuple(s for s in (*SPECS, *EXTRA_SPECS) if any(f"'{n}'" in s or f"{n}," in s or f"({n}" in s for n in names))
    if not chosen:
        raise SystemExit(f"--focus {focus!r} matches no spec")
    return chosen


GEN_SYSTEM = ("You write short fictional customer replies to an overdue-invoice reminder from a small supplier, "
              "for training a classifier. Today is Monday 7 December 2026. Use made-up company and person names "
              "only: no real people, companies, email addresses, URLs or phone numbers. Each reply is 1 to 3 sentences, plain email text, varied tone and wording. Label every reply "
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


class CallLimitReached(BudgetExceeded):
    pass


_REAL_WORLD = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+|https?://|www\.|\+?\d[\d ()-]{8,}\d", re.I)


def looks_real(text: str) -> bool:
    """True for replies carrying an email address, URL or phone number: not synthetic, so never kept."""
    return bool(_REAL_WORLD.search(text))


@dataclass
class Spend:
    model: str
    budget: float
    price_in: float
    price_out: float
    max_calls: int = DEFAULT_MAX_CALLS
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    log: list[str] = field(default_factory=list)

    @property
    def cost(self) -> float:
        return (self.input_tokens * self.price_in + self.output_tokens * self.price_out) / 1e6

    def worst_case(self, prompt_chars: int, max_tokens: int) -> float:
        est_in = prompt_chars / IN_CHARS_PER_TOKEN  # generous chars-per-token
        return (est_in * self.price_in + max_tokens * self.price_out) / 1e6

    def check(self, prompt_chars: int, max_tokens: int) -> None:
        if self.calls >= self.max_calls:
            raise CallLimitReached(f"--max-calls {self.max_calls} reached")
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
        price_out: float | None = None, max_calls: int = DEFAULT_MAX_CALLS,
        specs: tuple[str, ...] = SPECS) -> dict:
    """Generate, label, keep agreements, write files + manifest, log spend. Returns a summary dict.

    Refuses to overwrite ``out_path`` (or the template data): paid output always goes to a new file."""
    out_path = Path(out_path)
    if out_path.exists() or out_path.resolve() == TEMPLATE_DATA.resolve():
        raise FileExistsError(f"{out_path} already exists; choose a new --out (this script never overwrites data)")
    pin, pout = prices_for(model, price_in, price_out)
    spend = Spend(model=model, budget=budget, price_in=pin, price_out=pout, max_calls=max_calls)
    kept: list[dict] = []
    rejected: list[dict] = []
    seen: set[str] = set()
    aborted = ""
    generated = 0
    calls = math.ceil(n / batch)
    try:
        for c in range(calls):
            spec = specs[c % len(specs)]
            k = min(batch, n - c * batch)
            gen = [g for g in generate_batch(client, spend, spec, k) if g.reply.strip()]
            fresh = []
            for g in gen:
                if looks_real(g.reply):
                    continue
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

    out_path.parent.mkdir(parents=True, exist_ok=True)
    for i, row in enumerate(kept):
        row["id"] = f"R{i + 1:04d}"
    with out_path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in kept:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    dis_path = out_path.with_name(out_path.stem + "_disagreements.jsonl")
    with dis_path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rejected:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    agreement = len(kept) / generated if generated else 0.0
    counts = {lab: {v: sum(1 for r in kept if r[lab] == v) for v in vals} for lab, vals in LABELS.items()}
    summary = {
        "model": model, "generated": generated, "kept": len(kept), "agreement": round(agreement, 3),
        "calls": spend.calls, "input_tokens": spend.input_tokens, "output_tokens": spend.output_tokens,
        "est_cost_usd": round(spend.cost, 4), "price_per_m": [pin, pout], "budget": budget,
        "aborted": aborted, "counts": counts, "max_calls": max_calls, "out": out_path.name,
    }
    manifest = {
        "model": model, "script": "scripts/make_reply_data.py", "created_utc": datetime.now(timezone.utc).isoformat(),
        "synthetic": True, "n_requested": n, "batch": batch, "calls": spend.calls, "max_calls": max_calls,
        "input_tokens": spend.input_tokens, "output_tokens": spend.output_tokens,
        "est_cost_usd": round(spend.cost, 6), "price_per_m_usd": [pin, pout], "budget_usd": budget,
        "generated": generated, "kept": len(kept), "rejected": len(rejected), "aborted": aborted,
        "output": out_path.name, "disagreements": dis_path.name,
    }
    out_path.with_name(out_path.stem + ".manifest.json").write_text(json.dumps(manifest, indent=1) + "\n",
                                                                     encoding="utf-8")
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
           f"data/reply_data/{s['out']} |\n")
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        if text and not text.endswith("\n"):
            fh.write("\n")
        fh.write(row)


def plan(model: str, n: int, batch: int, budget: float, max_calls: int, price_in: float | None = None,
         price_out: float | None = None) -> dict:
    """The dry run: what a paid run would do, from the same prompts and prices. No client, no network."""
    pin, pout = prices_for(model, price_in, price_out)
    gens = math.ceil(n / batch)
    in_tok = out_tok = worst_out = 0
    for c in range(gens):
        k = min(batch, n - c * batch)
        g_user = f"Write {k} replies. Target: {SPECS[c % len(SPECS)]}"
        l_user = "Label these replies:\n" + "\n".join(f"{i}. " + "x" * 160 for i in range(k))
        in_tok += math.ceil((len(GEN_SYSTEM) + len(g_user)) / IN_CHARS_PER_TOKEN)
        in_tok += math.ceil((len(LABEL_SYSTEM) + len(l_user)) / IN_CHARS_PER_TOKEN)
        out_tok += k * (GEN_OUT_TOKENS_PER_REPLY + LABEL_OUT_TOKENS_PER_REPLY)
        worst_out += GEN_MAX_TOKENS + LABEL_MAX_TOKENS
    calls = 2 * gens

    def cost(i: int, o: int) -> float:
        return (i * pin + o * pout) / 1e6

    return {
        "model": model, "planned_calls": calls, "calls_allowed": min(calls, max_calls),
        "capped_by_max_calls": calls > max_calls, "est_input_tokens": in_tok, "est_output_tokens": out_tok,
        "est_cost_usd": round(cost(in_tok, out_tok), 4), "worst_case_cost_usd": round(cost(in_tok, worst_out), 4),
        "price_per_m_usd": [pin, pout], "budget_usd": budget,
        "worst_case_within_budget": cost(in_tok, worst_out) <= budget,
    }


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
    ap.add_argument("--budget-usd", "--budget", dest="budget", type=float, default=5.0,
                    help="hard stop in USD: no call starts that could take spend past it (default 5)")
    ap.add_argument("--max-calls", type=int, default=DEFAULT_MAX_CALLS,
                    help=f"hard stop on the number of API calls (default {DEFAULT_MAX_CALLS})")
    ap.add_argument("--model", default=None, help="model id (default: MARBLE_LLM_MODEL, else OPENAI_DATA_MODEL)")
    ap.add_argument("--dry-run", action="store_true",
                    help="print planned calls, model, estimated tokens and cost, then exit; no key, no network")
    ap.add_argument("--batch", type=int, default=BATCH)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--ledger", type=Path, default=DEFAULT_LEDGER)
    ap.add_argument("--price-in", type=float, default=None, help="USD per 1M input tokens (estimate)")
    ap.add_argument("--price-out", type=float, default=None, help="USD per 1M output tokens (estimate)")
    ap.add_argument("--focus", default="",
                    help="comma-separated reply_issue names: only use the specs that target them "
                         "(e.g. bank_details,already_paid,dispute)")
    ap.add_argument("--list-models", action="store_true", help="print the model ids this key can call, then exit")
    args = ap.parse_args(argv)

    load_dotenv()
    specs = focus_specs(args.focus)
    model = model_override() or args.model or os.environ.get("OPENAI_DATA_MODEL")
    if args.dry_run:
        p = plan(model or DEFAULT_MODEL, args.n, args.batch, args.budget, args.max_calls, args.price_in, args.price_out)
        p["model_source"] = "set" if model else f"default {DEFAULT_MODEL} (pass --model; a paid run requires one)"
        print("DRY RUN: no API call made.")
        print(json.dumps(p, indent=1))
        return 0
    if client is None:
        if not os.environ.get("OPENAI_API_KEY"):
            print("OPENAI_API_KEY is not set (put it in the git-ignored .env).", file=sys.stderr)
            return 2
        client = openai_client()  # `uv run --extra llm`; honours OPENAI_BASE_URL (Leash)
    if args.list_models:
        for m in sorted(m.id for m in client.models.list()):
            print(m)
        return 0
    if not model:
        print("No model: pass --model or set OPENAI_DATA_MODEL.", file=sys.stderr)
        return 2
    try:
        s = run(client, model, n=args.n, budget=args.budget, out_path=args.out, ledger_path=args.ledger,
                batch=args.batch, price_in=args.price_in, price_out=args.price_out, max_calls=args.max_calls,
                specs=specs)
    except FileExistsError as e:
        print(e, file=sys.stderr)
        return 2
    return 1 if s["aborted"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
