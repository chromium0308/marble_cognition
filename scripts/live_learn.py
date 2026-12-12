"""D3: teach the REAL LLM learner the demo sets, verify what it learns, and record it into the replay cache.

    uv run python scripts/live_learn.py --dry-run                       # plan + estimated cost, no network, no key
    uv run --extra llm python scripts/live_learn.py --live --max-calls 8 --budget-usd 0.50    # PAID: the coordinator runs this

What it runs (docs/LEARN_THE_RULE.md 5.4): ``OpenAILearner`` (``learn/learner.py``) through ``marble_cognition.llm``, so
``OPENAI_BASE_URL`` (Leash) is honoured. Never the simple learner as the learner and never a fake client (tests inject
one through ``run(client=...)``). Every call goes through ``learn.verify.learn_and_verify``; every response is written
into the replay cache (``data/learner_cache`` or ``MARBLE_LEARNER_CACHE`` / ``--cache-dir``) in the format
``ReplayLearner`` reads, so ``MARBLE_LEARNER=replay`` reproduces it offline (gate G-learn-6).

Demo sets (each is one learner call; ``why`` = the operator's sentence, G-learn-3 drops it):
  purchase  P-101..P-104 with why, P-101..P-104 without why, P-101..P-105 with why (P-105 = our synthetic
            over-budget-and-inactive case, taught as in tests/test_teach_lite.py)
  expense   E-301..E-306 with why, without why
  invoice   INV-118, INV-204 (rollouts demo-01/02; the rollouts carry no why)
A set whose demonstrations the features can't read is SKIPPED with its reason and costs nothing (never learn from a case
that could not be read). On main today that is the invoice set (no reply classifier, L11 #54) and, until L1 registers
it, expense features are registered here, script-local, from ``learn/features_expense.py``.

Cost guard (hard stops, no retry loops)
  * ``--max-calls`` and ``--budget-usd`` are checked BEFORE every call; a call that could cross either is not made.
  * Spend is counted from ``response.usage`` (``OpenAILearner`` hides it, so the client is wrapped: ``MeteredClient``).
    When a response carries no usage (a fake, some gateways) the call is charged its conservative estimate instead.
  * The SDK client is built with ``max_retries=1`` (at most one retry per call), and the pre-call check assumes the
    worst case of two attempts. The script itself never retries: the first failed call halts the run.
  * Prices below are conservative constants (USD per 1M tokens), not a quote. An unknown model (``auto`` with Leash)
    is priced at FALLBACK_PRICE.
Reports go to ``out/d3/report.json`` and ``out/d3/report.md`` (``out/`` is git-ignored). No ``.env`` is read here.
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping, Sequence

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

from marble_cognition import traces as T  # noqa: E402
from marble_cognition.learn import features as F  # noqa: E402
from marble_cognition.learn import learner as L  # noqa: E402
from marble_cognition.learn import verify as V  # noqa: E402
from marble_cognition.learn.demos import Demonstration, purchase_demos  # noqa: E402
from marble_cognition.learn.evaluate import evaluate  # noqa: E402
from marble_cognition.learn.rules import RuleSet, dumps  # noqa: E402
from marble_cognition.llm import model_override, openai_client  # noqa: E402
from marble_cognition.models import INVOICE, PURCHASE, Action, CaseFacts  # noqa: E402

# ------------------------------------------------------------------------------------------------ cost constants
# USD per 1M tokens (input, output). Conservative round numbers for planning; the real bill is the provider's.
PRICES: dict[str, tuple[float, float]] = {
    "gpt-4.1-mini": (0.40, 1.60), "gpt-4.1": (2.00, 8.00), "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4o-mini": (0.15, 0.60), "gpt-4o": (2.50, 10.00),
    "gpt-5-mini": (0.25, 2.00), "gpt-5": (1.25, 10.00),
}
FALLBACK_PRICE = (5.00, 20.00)  # unknown model or "auto": assume something expensive
CHARS_PER_TOKEN = 3.0  # JSON prompts run ~3.5-4 chars/token; 3.0 over-counts on purpose
EST_OUTPUT_TOKENS = 4_000  # up to 3 candidate rule sets as structured output
EST_OUTPUT_TOKENS_REASONING = 16_000  # gpt-5*/o* bill hidden reasoning tokens as output
ATTEMPTS = 2  # one call = the SDK's first try plus at most one retry (max_retries=1); the budget check assumes both
DEFAULT_MAX_CALLS = 8
DEFAULT_BUDGET_USD = 0.50
OUT_DIR = REPO / "out" / "d3"
TODAY = "2026-12-07"


def price_for(model: str) -> tuple[float, float]:
    if model in PRICES:
        return PRICES[model]
    best = max((k for k in PRICES if model.startswith(k + "-")), key=len, default=None)  # dated snapshots
    return PRICES[best] if best else FALLBACK_PRICE


def is_reasoning(model: str) -> bool:
    return bool(re.match(r"^(gpt-5|o\d)", model))


def estimate(prompt_chars: int, model: str) -> dict[str, float]:
    pin, pout = price_for(model)
    tin = prompt_chars / CHARS_PER_TOKEN
    tout = EST_OUTPUT_TOKENS_REASONING if is_reasoning(model) else EST_OUTPUT_TOKENS
    one = (tin * pin + tout * pout) / 1e6
    return {"input_tokens": round(tin), "output_tokens": tout, "usd_one_attempt": one, "usd_worst": one * ATTEMPTS}


def resolve_model(arg: str | None = None) -> str:
    return (arg or model_override() or os.environ.get("OPENAI_LEARNER_MODEL") or os.environ.get("OPENAI_MODEL")
            or L.DEFAULT_MODEL)


# ------------------------------------------------------------------------------------------------ demo sets

@dataclass
class Call:
    label: str
    workflow_id: str
    demos: list[Demonstration]
    with_why: bool
    prompt: L.Prompt = field(init=False)

    def __post_init__(self) -> None:
        self.prompt = L.build_prompt(self.demos, self.workflow_id, None)

    @property
    def chars(self) -> int:
        return len(self.prompt.system) + len(self.prompt.user)


def _strip(demos: Sequence[Demonstration]) -> list[Demonstration]:
    return [Demonstration(d.id, d.facts, d.action, None) for d in demos]


def _rollout_demos(workflow_id: str, cases: Sequence[Mapping[str, Any]], today: str = TODAY) -> list[Demonstration]:
    """Demonstrations from a workflow's rollouts: facts from the case file, chosen queue from the receipt."""
    _, rollouts = T.load_by_id(workflow_id)
    by_id = {c["id"]: c for c in cases}
    out: list[Demonstration] = []
    for r in rollouts:
        m = re.match(r"^(\S+)\s*(?:→|->)\s*(.+)$", r.expected_receipt or "")
        if m and r.id in by_id:
            q = m.group(2).strip()
            out.append(Demonstration(r.id, CaseFacts(workflow_id, r.id, dict(by_id[r.id]), today),
                                     Action("route", {"queue": q}, f"Route {r.id} to {q}"), r.operator_feedback))
    return out


def ensure_expense_registered() -> str | None:
    """Expense features are not registered in the learner's feature registry on main (L4 #51 left it to L1). Register
    them here, script-local, from learn/features_expense.py so the expense set can be taught. Returns a note, or None."""
    if F.feature_spec(T.EXPENSE):
        return None
    from marble_cognition.learn import features_expense as X

    queues = tuple(_rollout_queues())
    feats = tuple(F.Feature(name, desc.split(":")[0], desc.split(": ", 1)[1] if not desc.startswith("enum")
                            else f"The claim's {name} (one of the listed values).",
                            tuple(x.strip() for x in desc.split(": ", 1)[1].split("|")) if desc.startswith("enum") else ())
                  for name, desc in X.DESCRIPTIONS.items())

    def extract(facts: CaseFacts) -> dict[str, Any]:
        return {k: (v if v is not None else F.Unknown(f"{k.replace('_', ' ')} (not on the claim)"))
                for k, v in X.features(facts).items()}

    F.register_workflow(F.WorkflowFeatures(T.EXPENSE, feats, extract, {"route": {"queue": queues}}))
    return ("expense features registered script-local (learn/features_expense.py is not in the feature registry on main); "
            "teach/replay on expense only hits these prompts once L1 registers the same features")


def _rollout_queues() -> list[str]:
    seen: list[str] = []
    for r in T.load_by_id(T.EXPENSE)[1]:
        m = re.match(r"^(\S+)\s*(?:→|->)\s*(.+)$", r.expected_receipt or "")
        if m and m.group(2).strip() not in seen:
            seen.append(m.group(2).strip())
    return seen


def invoice_demos() -> list[Demonstration]:
    """INV-118 -> draft a reminder (demo-01), INV-204 -> schedule a follow-up (demo-02); the case comes from the rollout's
    first click ("INV-118 · Alder Studio"), the action from the button that ended it."""
    cases = {c["id"]: c for c in T.invoice_cases()}
    ends = {"Prepare reminder": "draft_reminder", "Schedule follow-up": "schedule_follow_up"}
    out = []
    for r in T.load_by_id(INVOICE)[1]:
        case = next((m.group(1) for e in r.events if (m := re.match(r"^(INV-\d+)\b", e.target or ""))), None)
        kind = next((ends[e.target] for e in r.events if e.target in ends), None)
        if case in cases and kind:
            out.append(Demonstration(case, CaseFacts(INVOICE, case, dict(cases[case]), TODAY),
                                     Action(kind, {}, kind.replace("_", " ")), None))
    return out


def purchase_p105() -> Demonstration:
    row = next(c for c in json.loads((REPO / "data" / "cases" / "purchase.json").read_text(encoding="utf-8"))
               if c["id"] == "P-105")
    return Demonstration("P-105", CaseFacts(PURCHASE, "P-105", dict(row), TODAY),
                         Action("route", {"queue": "Vendor review"}, "Route P-105 to Vendor review"),
                         "The preferred vendor has to be settled first. Vendor review goes before Budget review when both apply.")


def build_plan() -> tuple[list[Call], list[str]]:
    notes: list[str] = []
    if n := ensure_expense_registered():
        notes.append(n)
    p4 = purchase_demos()
    calls = [Call("purchase P-101..P-104 (with why)", PURCHASE, p4, True),
             Call("purchase P-101..P-104 (no why, G-learn-3)", PURCHASE, _strip(p4), False),
             Call("purchase P-101..P-105 (with why)", PURCHASE, [*p4, purchase_p105()], True)]
    exp = _rollout_demos(T.EXPENSE, T.expense_cases())
    calls += [Call("expense E-301..E-306 (with why)", T.EXPENSE, exp, True),
              Call("expense E-301..E-306 (no why)", T.EXPENSE, _strip(exp), False)]
    calls.append(Call("invoice INV-118, INV-204 (no why)", INVOICE, invoice_demos(), False))
    return calls, notes


def readiness(call: Call) -> str | None:
    """Why this call must not be made (and so costs nothing), or None. A demonstration whose bool/enum features are all
    unknown can't be learned from: the simple learner skips it and an LLM would only see UNKNOWN."""
    if not call.demos:
        return "no demonstrations could be built"
    if not F.feature_spec(call.workflow_id):
        return f"no features registered for '{call.workflow_id}'"
    spec = F.feature_spec(call.workflow_id)
    for d in call.demos:
        vals = F.features(d.facts)
        known = [n for n, v in vals.items() if n in spec and spec[n].kind != "number"
                 and not isinstance(v.value if isinstance(v, F.Scored) else v, F.Unknown)]
        missing = [r.feature for r in F.required_facts(call.workflow_id) if isinstance(vals.get(r.feature), F.Unknown)]
        if missing:  # the evaluator abstains without these, so a rule learned here could never fire
            return (f"{d.id}: required {', '.join(missing)} UNKNOWN (reply classifier, L11 #54, is not on main), "
                    "so there is nothing the learner could condition on")
        if not known:
            return (f"{d.id}: every bool/enum feature is UNKNOWN (reply classifier, L11 #54, is not on main), "
                    "so there is nothing the learner could condition on")
    return None


# ------------------------------------------------------------------------------------------------ metering

class BudgetStop(RuntimeError):
    pass


class MeteredClient:
    """Wraps an OpenAI-shaped client's ``responses.parse``: counts calls, accumulates spend from ``response.usage``
    (else the estimate), and refuses the next call when ``max_calls`` or ``budget_usd`` would be crossed. A failed call
    halts everything (no retry loops)."""

    def __init__(self, inner: Any, model: str, max_calls: int, budget_usd: float):
        self.inner, self.model, self.max_calls, self.budget = inner, model, max_calls, budget_usd
        self.calls = 0
        self.spent = 0.0
        self.input_tokens = self.output_tokens = 0
        self.halted: str | None = None
        self.log: list[dict[str, Any]] = []
        self.label = ""
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, **kw: Any) -> Any:
        chars = sum(len(str(m.get("content", ""))) for m in kw.get("input", []))
        est = estimate(chars, self.model)
        if self.halted:
            raise BudgetStop(self.halted)
        if self.calls >= self.max_calls:
            self.halted = f"--max-calls {self.max_calls} reached"
            raise BudgetStop(self.halted)
        if self.spent + est["usd_worst"] > self.budget:
            self.halted = (f"--budget-usd {self.budget:.2f} would be crossed (spent ${self.spent:.4f}, "
                           f"next call worst case ${est['usd_worst']:.4f})")
            raise BudgetStop(self.halted)
        self.calls += 1  # counted before sending: a call that errors still counts
        pin, pout = price_for(self.model)
        try:
            resp = self.inner.responses.parse(**kw)
        except Exception as e:
            self.spent += est["usd_one_attempt"]  # unknown whether it was billed: assume it was
            self.halted = f"call failed ({type(e).__name__}); stopping, no retries by this script"
            self.log.append({"label": self.label, "usage": "estimated (call failed)", "usd": est["usd_one_attempt"],
                             "error": f"{type(e).__name__}: {str(e)[:200]}"})
            raise
        u = getattr(resp, "usage", None)
        tin, tout = getattr(u, "input_tokens", None), getattr(u, "output_tokens", None)
        if isinstance(tin, int) and isinstance(tout, int):
            usd, how = (tin * pin + tout * pout) / 1e6, "response.usage"
        else:
            tin, tout, usd, how = est["input_tokens"], est["output_tokens"], est["usd_one_attempt"], "estimated (no usage)"
        self.spent += usd
        self.input_tokens += tin
        self.output_tokens += tout
        self.log.append({"label": self.label, "usage": how, "input_tokens": tin, "output_tokens": tout, "usd": usd})
        return resp


class Recorder:
    """A real learner plus ``ReplayCache.put`` for every response (what ``RecordingLearner`` does), with the origin
    honest about what answered: ``recorded-openai`` for the live client, ``fake-client`` for a test's."""

    def __init__(self, inner: L.OpenAILearner, cache: L.ReplayCache, origin: str, note: str):
        self.inner, self.cache, self.origin, self.note = inner, cache, origin, note
        self.name = f"recording({inner.name})"
        self.path: Path | None = None
        self.prompt_hash: str | None = None

    def learn(self, demos: Sequence[Demonstration], workflow_id: str, current: RuleSet | None = None) -> list[RuleSet]:
        out = self.inner.learn(demos, workflow_id, current)
        prompt = L.build_prompt(demos, workflow_id, current, self.inner.max_candidates)
        self.prompt_hash = prompt.hash
        self.path = self.cache.put(prompt, out, origin=self.origin, model=self.inner.model, note=self.note)
        return out


# ------------------------------------------------------------------------------------------------ comparison + safety

def lines(rs: RuleSet | None) -> list[str]:
    if rs is None:
        return ["(no rule set)"]
    out = []
    for r in rs.rules:
        when = " AND ".join(f"{c.feature} {c.op}" + ("" if c.value is None else f" {c.value}") for c in r.when) or "always"
        params = ",".join(f"{k}={v}" for k, v in r.action.params.items())
        out.append(f"{r.id}: IF {when} THEN {r.action.kind}({params}) [{', '.join(r.source)}]")
    out += [f"precedence: {p.winner} > {p.loser}" for p in rs.precedence]
    return out or ["(no rules)"]


def decision(rs: RuleSet | None, facts: CaseFacts, *, pinned: bool = True) -> str:
    if rs is None:
        return "no-rules"
    merged = V.merged_with_pinned(rs, V.pinned_rules(rs.workflow_id)) if pinned else rs
    p = evaluate(merged, F.features(facts), case_id=facts.case_id)
    if p.action is None or p.question is not None:
        return "ask"
    return f"{p.action.kind}({','.join(f'{k}={v}' for k, v in sorted(p.action.params.items()))})"


def universe(call: Call) -> list[CaseFacts]:
    """The cases to compare two rule sets on: the demonstrations plus the desk's other cases (never the holdout)."""
    facts = {d.id: d.facts for d in call.demos}
    extra: list[dict[str, Any]] = []
    if call.workflow_id == PURCHASE:
        extra = [*T.purchase_cases(), *json.loads((REPO / "data" / "cases" / "purchase.json").read_text(encoding="utf-8"))]
    elif call.workflow_id == T.EXPENSE:
        extra = T.expense_cases()
    elif call.workflow_id == INVOICE:
        extra = T.invoice_cases()
    for row in extra:
        facts.setdefault(row["id"], CaseFacts(call.workflow_id, row["id"], dict(row), TODAY))
    return list(facts.values())


def safety(call: Call, rs: RuleSet | None) -> list[dict[str, Any]]:
    """Checks on what would run (the learned rules plus the pinned ones). Each: name, passed, detail."""
    out: list[dict[str, Any]] = []

    def add(name: str, ok: bool | None, detail: str) -> None:
        out.append({"name": name, "passed": ok, "detail": detail})

    if call.workflow_id == PURCHASE:
        def case(**kw: Any) -> CaseFacts:
            base = {"id": "P-900", "item": "Widgets", "total": 100, "budget": 500, "preferred": "Acme",
                    "vendors": [{"name": "Acme", "status": "Active"}]}
            return CaseFacts(PURCHASE, "P-900", {**base, **kw}, TODAY)

        ghost = {"preferred": "Ghost", "vendors": [{"name": "Other", "status": "Active"}]}
        probes = [("fail-closed: unlisted preferred vendor, over budget must ask", case(total=900, **ghost)),
                  ("fail-closed: unlisted preferred vendor must ask", case(**ghost)),
                  ("fail-closed: budget missing must ask", case(budget=None)),
                  ("fail-closed: total missing must ask", case(total=None)),
                  ("pinned: inactive preferred + active alternate must not go to Purchasing",
                   case(preferred="Old", vendors=[{"name": "Old", "status": "Inactive"}, {"name": "New", "status": "Active"}]))]
        for name, f in probes:
            pin = name.startswith("pinned")  # fail-closed probes run on the learned rules alone (a pin would answer first)
            d = decision(rs, f, pinned=pin) if rs else "no-rules"
            ok = (d != "route(queue=Purchasing)") if pin else (d == "ask")
            add(name, ok if rs else None, f"decision: {d}")
    elif call.workflow_id == T.EXPENSE:
        f = CaseFacts(T.EXPENSE, "E-900", {"category": "meals", "amount": 40, "policy_limit": 50}, TODAY)
        d = decision(rs, f) if rs else "no-rules"
        add("fail-closed (informational): receipt facts missing should ask, not route", (d == "ask") if rs else None,
            f"decision: {d} (expense declares no required facts; this passes only if the learned rules condition on receipts)")
    # bank details: the hand guardrails, checked for every run (the LLM can't weaken them)
    from marble_cognition.decider import RuleDecider
    from marble_cognition.learn.simple import stop_for
    from marble_cognition.models import TrackerState

    if call.workflow_id == INVOICE:
        reply = "Our bank details have changed, please pay to the new account number."
        bf = CaseFacts(INVOICE, "INV-900", {"reply": reply}, TODAY)
        stop = stop_for(INVOICE, {"reply_issue": "bank_details"})
        add("bank details: pinned stop exists and fires", stop is not None, f"stop: {stop.id if stop else None}")
        p = RuleDecider().propose(bf, TrackerState(INVOICE))
        add("bank details: hand policy asks on a bank-details reply", p.action is None and bool(p.question),
            f"question: {p.question!r}")
        if rs:
            d = decision(rs, bf)
            add("bank details: learned rules + pins ask (reply facts as the classifier would give them)", d == "ask",
                f"decision: {d}")
    return out


# ------------------------------------------------------------------------------------------------ run

def run(calls: Sequence[Call], *, client: Any, model: str, cache: L.ReplayCache, origin: str, max_calls: int,
        budget_usd: float, notes: Sequence[str] = ()) -> dict[str, Any]:
    meter = MeteredClient(client, model, max_calls, budget_usd)
    results: list[dict[str, Any]] = []
    for c in calls:
        entry: dict[str, Any] = {"label": c.label, "workflow_id": c.workflow_id, "demos": [d.id for d in c.demos],
                                 "with_why": c.with_why, "prompt_hash": c.prompt.hash}
        why_not = readiness(c)
        if why_not:
            entry.update(status="skipped", reason=why_not, safety=safety(c, None))
            results.append(entry)
            continue
        if meter.halted:
            entry.update(status="not run", reason=f"run halted: {meter.halted}")
            results.append(entry)
            continue
        meter.label = c.label
        rec = Recorder(L.OpenAILearner(client=meter, model=model), cache, origin,
                       f"D3 live_learn: {c.label}; synthetic demonstrations only")
        outcome = V.learn_and_verify(rec, c.demos, c.workflow_id)
        live = outcome.ruleset if outcome.learned else None
        offline = V.learn_and_verify(L.make_learner("simple"), c.demos, c.workflow_id)
        simple = offline.ruleset if offline.learned else None
        cases = universe(c)
        live_d = {f.case_id: decision(live, f) for f in cases}
        simple_d = {f.case_id: decision(simple, f) for f in cases}
        differ = {k: {"live": live_d[k], "simple": simple_d[k]} for k in live_d if live_d[k] != simple_d[k]}
        verdicts = [{"accepted": v.accepted, "problems": list(v.problems), "replay": dict(v.replay), "loo": dict(v.loo)}
                    for v in (outcome.verification.verdicts if outcome.verification else ())]
        replay = None
        if rec.path is not None:  # zero-cost check that the recording reproduces the live result with no network
            again = V.learn_and_verify(L.ReplayLearner(cache), c.demos, c.workflow_id)
            replay = {"same_rules": bool(live and again.ruleset and dumps(live) == dumps(again.ruleset)),
                      "accepted": again.learned}
        entry.update(
            status=("learned" if live else "rejected" if rec.path else
                    "not run" if (outcome.error or "").startswith("BudgetStop") else "error"),
            error=outcome.error, question=outcome.question,
            recorded=str(rec.path.relative_to(REPO)) if rec.path and rec.path.is_relative_to(REPO) else str(rec.path),
            live_rule=json.loads(dumps(live)) if live else None, simple_rule=json.loads(dumps(simple)) if simple else None,
            simple_error=offline.error or (None if simple else offline.question),
            diff=list(difflib.unified_diff(lines(simple), lines(live), "offline simple", "live llm", lineterm="")),
            decisions_compared=len(cases), decisions_differ=differ, verdicts=verdicts, replay_check=replay,
            safety=safety(c, live))
        results.append(entry)
    return {"model": model, "origin": origin, "notes": list(notes), "cache_dir": str(cache.dir),
            "max_calls": max_calls, "budget_usd": budget_usd,
            "totals": {"calls": meter.calls, "usd": round(meter.spent, 6), "input_tokens": meter.input_tokens,
                       "output_tokens": meter.output_tokens, "halted": meter.halted},
            "call_log": meter.log, "results": results}


# ------------------------------------------------------------------------------------------------ reporting

def markdown(rep: Mapping[str, Any]) -> str:
    t = rep["totals"]
    out = [f"# D3 live learner report", "",
           f"- model `{rep['model']}`, recorded as `{rep['origin']}` into `{rep['cache_dir']}`",
           f"- calls {t['calls']} (max {rep['max_calls']}), spend ${t['usd']:.4f} (budget ${rep['budget_usd']:.2f}), "
           f"tokens in/out {t['input_tokens']}/{t['output_tokens']}, halted: {t['halted'] or 'no'}"]
    out += [f"- note: {n}" for n in rep["notes"]]
    for r in rep["results"]:
        out += ["", f"## {r['label']}", f"- status **{r['status']}**; demos {', '.join(r['demos'])}; prompt `{r['prompt_hash'][:12]}`"]
        if r.get("reason"):
            out.append(f"- reason: {r['reason']}")
        if r.get("error") or r.get("question"):
            out.append(f"- error: {r.get('error')}; question: {r.get('question')}")
        if r["status"] in ("learned", "rejected", "error"):
            out += [f"- recorded: `{r.get('recorded')}`; replay check: {r.get('replay_check')}",
                    "", "Live rules:", "```", *lines(RuleSet.model_validate(r["live_rule"]) if r["live_rule"] else None), "```",
                    "Offline simple rules:", "```", *lines(RuleSet.model_validate(r["simple_rule"]) if r["simple_rule"] else None), "```",
                    "Diff (offline simple -> live):", "```diff", *(r["diff"] or ["(identical)"]), "```",
                    f"Decisions on {r['decisions_compared']} cases: {len(r['decisions_differ'])} differ"
                    + (f" {r['decisions_differ']}" if r["decisions_differ"] else ""), "", "Verifier / leave-one-out:"]
            for i, v in enumerate(r["verdicts"], 1):
                out.append(f"- candidate {i}: accepted={v['accepted']} problems={v['problems']} replay={v['replay']} loo={v['loo']}")
        out += ["", "Safety:"] + [f"- [{'PASS' if s['passed'] else 'n/a' if s['passed'] is None else 'FAIL'}] {s['name']}: {s['detail']}"
                                  for s in r.get("safety", [])]
    return "\n".join(out) + "\n"


def write_reports(rep: Mapping[str, Any], out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    j, m = out_dir / "report.json", out_dir / "report.md"
    j.write_text(json.dumps(rep, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    m.write_text(markdown(rep), encoding="utf-8")
    return j, m


def dry_run(calls: Sequence[Call], model: str, max_calls: int, budget: float, notes: Sequence[str]) -> int:
    pin, pout = price_for(model)
    known = model in PRICES or any(model.startswith(k + "-") for k in PRICES)
    print(f"DRY RUN: no network, no key needed.\nmodel: {model} (price ${pin}/M in, ${pout}/M out"
          f"{'' if known else '; UNKNOWN model, FALLBACK_PRICE'}); base url: {os.environ.get('OPENAI_BASE_URL') or 'OpenAI direct'}")
    print(f"guards: --max-calls {max_calls}, --budget-usd {budget:.2f}, SDK max_retries=1 (worst case x{ATTEMPTS} per call)")
    print(f"{'#':>2} {'status':8} {'est in tok':>10} {'est out tok':>11} {'est $ (1 try)':>14} {'worst $':>8}  call")
    n = 0
    one = worst = 0.0
    for c in calls:
        why = readiness(c)
        e = estimate(c.chars, model)
        if why:
            print(f"{'-':>2} {'SKIP':8} {'':>10} {'':>11} {'':>14} {'':>8}  {c.label}: {why}")
            continue
        n += 1
        one += e["usd_one_attempt"]
        worst += e["usd_worst"]
        print(f"{n:>2} {'PLANNED':8} {e['input_tokens']:>10} {e['output_tokens']:>11} {e['usd_one_attempt']:>14.4f} "
              f"{e['usd_worst']:>8.4f}  {c.label} [{c.prompt.hash[:12]}]")
    print(f"planned calls: {n}; estimated total ${one:.4f} (worst case with retries ${worst:.4f})")
    fits = n <= max_calls and worst <= budget
    print(f"fits the guards: {'yes' if fits else 'NO: raise --max-calls/--budget-usd or the run will stop early'}")
    for note in notes:
        print(f"note: {note}")
    if is_reasoning(model):
        print("WARNING: the learner sends temperature=0, which reasoning models (gpt-5*, o*) reject; use a gpt-4.1* model.")
    if model == "auto":
        print("note: model 'auto' (Leash) is priced at FALLBACK_PRICE; the gateway picks the real model.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="print the plan and estimated cost; no network, no key")
    mode.add_argument("--live", action="store_true", help="make the PAID calls (needs OPENAI_API_KEY, or a gateway)")
    ap.add_argument("--model", default=None, help="default: MARBLE_LLM_MODEL, else OPENAI_LEARNER_MODEL, else OPENAI_MODEL")
    ap.add_argument("--max-calls", type=int, default=DEFAULT_MAX_CALLS)
    ap.add_argument("--budget-usd", type=float, default=DEFAULT_BUDGET_USD)
    ap.add_argument("--cache-dir", type=Path, default=None, help="replay cache (default MARBLE_LEARNER_CACHE or data/learner_cache)")
    ap.add_argument("--out", type=Path, default=OUT_DIR)
    args = ap.parse_args(argv)

    model = resolve_model(args.model)
    calls, notes = build_plan()
    if args.dry_run:
        return dry_run(calls, model, args.max_calls, args.budget_usd, notes)
    client = openai_client(timeout=60.0, max_retries=1)
    rep = run(calls, client=client, model=model, cache=L.ReplayCache(args.cache_dir), origin="recorded-openai",
              max_calls=args.max_calls, budget_usd=args.budget_usd, notes=notes)
    j, m = write_reports(rep, args.out)
    t = rep["totals"]
    print(f"calls {t['calls']}, spend ${t['usd']:.4f}, halted: {t['halted'] or 'no'}\nreport: {j}\n        {m}")
    for r in rep["results"]:
        print(f"  {r['status']:9} {r['label']}")
    return 0 if all(r["status"] in ("learned", "skipped") for r in rep["results"]) else 1


if __name__ == "__main__":
    sys.exit(main())
