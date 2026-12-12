"""Typed features per workflow (docs/LEARN_THE_RULE.md 5.1). Perception, not decisions (2b item 3).

``features(facts) -> {name: value}`` turns what is on screen into the vocabulary the learner may write rules over. A
value is a ``bool``, a number, an enum string, or ``Unknown`` (never guessed). ``Scored(value, prob)`` wraps a value a
classifier produced, so the evaluator can fold its probability into the confidence.

``Unknown`` separates two cases the policy treats differently:
- ``waiting=True``: the desk shows it only after a click (budget, vendor list). The evaluator abstains silently.
- ``waiting=False``: it is on screen but unreadable ("1.200"), or absent. The evaluator asks.

The registry connects each workflow to its feature extractor and allowed actions.
Money and vendor parsing stay in ``decider.py`` (perception, tested); this module only maps it onto features.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable, Literal, Mapping

from ..models import INVOICE, PURCHASE, CaseFacts
from ..traces import EXPENSE
from . import features_expense

FeatureKind = Literal["bool", "number", "enum"]


@dataclass(frozen=True)
class Feature:
    name: str
    kind: FeatureKind
    description: str  # what the learner sees
    values: tuple[str, ...] = ()  # enum members


@dataclass(frozen=True)
class Unknown:
    why: str  # what we could not read: "the budget (not on screen)", "the total ('1.200' could be 1.2 or 1200)"
    waiting: bool = False  # revealed by a click the person will make anyway: stay silent instead of asking
    click: str | None = None  # for waiting: the control that reveals it
    question: str | None = None  # optional focused question when asking

    def __repr__(self) -> str:
        return "UNKNOWN"


@dataclass(frozen=True)
class Scored:
    value: Any
    prob: float  # classifier probability of ``value``, 0..1


FeatureValue = Any  # bool | int | float | str | Unknown | Scored
ExtractFn = Callable[[CaseFacts], dict[str, FeatureValue]]


@dataclass(frozen=True)
class Required:
    """A fact the hand policy needs before it routes at all. If it is absent, Unknown, or one of ``unusable``, the
    evaluator abstains and asks before any learned rule can fire (fail closed, docs/LEARN_THE_RULE.md 2b)."""
    feature: str
    what: str  # how the question names it: "the preferred vendor's status"
    unusable: tuple[Any, ...] = ()  # known values that still don't establish the fact
    why_unusable: str = ""  # said when the value is one of ``unusable``: "it isn't in the vendor list"


@dataclass(frozen=True)
class WorkflowFeatures:
    workflow_id: str
    features: tuple[Feature, ...]
    extract: ExtractFn
    # action kind -> {param: allowed values, or None = free}; absent kind / param = not allowed (rules.lint)
    allowed_actions: Mapping[str, Mapping[str, tuple[str, ...] | None]]
    required: tuple[Required, ...] = ()  # facts the hand policy checks before routing; see ``Required``

    @property
    def spec(self) -> dict[str, Feature]:
        return {f.name: f for f in self.features}


_REGISTRY: dict[str, WorkflowFeatures] = {}


def register_workflow(wf: WorkflowFeatures) -> None:
    _REGISTRY[wf.workflow_id] = wf


def workflows() -> dict[str, WorkflowFeatures]:
    return dict(_REGISTRY)


def feature_spec(workflow_id: str) -> dict[str, Feature]:
    wf = _REGISTRY.get(workflow_id)
    return wf.spec if wf else {}


def allowed_actions(workflow_id: str) -> Mapping[str, Mapping[str, tuple[str, ...] | None]]:
    wf = _REGISTRY.get(workflow_id)
    return wf.allowed_actions if wf else {}


def required_facts(workflow_id: str) -> tuple[Required, ...]:
    wf = _REGISTRY.get(workflow_id)
    return wf.required if wf else ()


def features(facts: CaseFacts) -> dict[str, FeatureValue]:
    """Feature values for the case; ``{}`` for a workflow nobody registered (every rule then stays undetermined)."""
    wf = _REGISTRY.get(facts.workflow_id)
    return wf.extract(facts) if wf else {}


def describe(workflow_id: str) -> list[dict[str, Any]]:
    """The feature spec as plain dicts, for the learner prompt."""
    return [{"name": f.name, "kind": f.kind, "description": f.description,
             **({"values": list(f.values)} if f.values else {})} for f in feature_spec(workflow_id).values()]


# --------------------------------------------------------------------------------------------------------------------
# Purchase
# --------------------------------------------------------------------------------------------------------------------

PURCHASE_QUEUES = ("Purchasing", "Vendor review", "Budget review")  # the desk's queue buttons

PURCHASE_FEATURES = (
    Feature("over_budget", "bool", "The request total is strictly greater than the remaining budget."),
    Feature("budget_headroom", "number", "Remaining budget minus the request total (negative when over budget)."),
    Feature("preferred_status", "enum", "Status of the preferred vendor in the vendor list; 'missing' = not listed.",
            ("active", "inactive", "missing")),
    Feature("has_active_alternate", "bool", "Some vendor other than the preferred one is listed as active."),
    Feature("total", "number", "Request total."),
    Feature("budget", "number", "Remaining budget."),
)


def _purchase_features(facts: CaseFacts) -> dict[str, FeatureValue]:
    from .. import decider as D  # lazy: decider may import learn later (L10)

    f = facts.fields or {}
    p = D.parse_purchase(f, facts.case_id)
    money_hidden = "budget" not in f
    vendors_hidden = "vendors" not in f

    total: FeatureValue = p.total if p.total is not None else Unknown(D._unreadable_money("the total", f, "total"))
    if p.budget is not None:
        budget: FeatureValue = p.budget
    elif money_hidden:
        budget = Unknown("the budget", waiting=True, click=D.REVEALED_BY["budget"][1])
    else:
        budget = Unknown(D._unreadable_money("the budget", f, "budget"))

    if isinstance(total, Unknown) or isinstance(budget, Unknown):
        derived = total if isinstance(total, Unknown) else budget
        over, headroom = derived, derived
    else:
        over, headroom = total > budget, round(budget - total, 2)

    non_money = tuple(x for x in p.problems if not x.startswith(("the total", "the budget")))
    if vendors_hidden:
        status: FeatureValue = Unknown("the vendor list", waiting=True, click=D.REVEALED_BY["vendors"][1])
    elif p.preferred_status in ("active", "inactive", "missing") and not non_money:
        status = p.preferred_status
    else:
        status = Unknown(", ".join(non_money) or "the preferred vendor's status")
    if vendors_hidden:
        alternate: FeatureValue = status
    elif not isinstance(f.get("vendors"), list):
        alternate = Unknown("the vendor list")
    else:
        alternate = bool(p.alternates)

    return {"over_budget": over, "budget_headroom": headroom, "preferred_status": status,
            "has_active_alternate": alternate, "total": total, "budget": budget}


# What decider._decide_purchase needs before it routes: a readable total and budget, and a preferred vendor whose
# status the vendor list establishes. An unlisted preferred vendor ("missing") is not established: the hand policy sends
# it to vendor review on its own and asks when it also meets an over-budget total, and no demonstration ever showed it.
PURCHASE_REQUIRED = (
    Required("total", "the request total"),
    Required("budget", "the remaining budget"),
    Required("preferred_status", "the preferred vendor's status", unusable=("missing",),
             why_unusable="the preferred vendor isn't in the vendor list"),
)

register_workflow(WorkflowFeatures(
    PURCHASE, PURCHASE_FEATURES, _purchase_features, {"route": {"queue": PURCHASE_QUEUES}}, PURCHASE_REQUIRED))


# --------------------------------------------------------------------------------------------------------------------
# Invoice follow-up
# --------------------------------------------------------------------------------------------------------------------

REPLY_ISSUES = ("none", "dispute", "already_paid", "bank_details", "not_received", "copy", "wrong_amount", "partial",
                "contact_change", "cant_pay")
PROMISES = ("none", "vague", "dated", "negated")
CASE_STATUSES = ("open", "handled", "closed")
TEXT_FEATURES = ("reply_issue", "promise", "promise_hedged", "promise_conditional")

INVOICE_FEATURES = (
    Feature("reply_issue", "enum", "What, if anything, the customer's reply raises that a person must handle.",
            REPLY_ISSUES),
    Feature("promise", "enum", "What the reply promises about payment: nothing, a vague promise, a dated one, or the "
            "payment/date is negated.", PROMISES),
    Feature("promise_hedged", "bool", "The payment promise is hedged ('hope to', 'should be')."),
    Feature("promise_conditional", "bool", "The payment promise depends on a condition ('once we are paid')."),
    Feature("days_until_promise", "number", "Days from the desk's today to the latest date the reply names "
            "(negative = already past)."),
    Feature("promise_in_past", "bool", "The latest date the reply names is before the desk's today."),
    Feature("date_issue", "bool", "The latest date is ambiguous ('next Tuesday', '11/12') or its weekday and day number "
            "disagree ('Thursday 11 December' when 11 December is a Friday)."),
    Feature("future_dates", "number", "How many different dates, today or later, the reply names."),
    Feature("case_status", "enum", "What the desk's status line says about the case: open (nothing done yet), handled "
            "(a follow-up or reminder is already scheduled or drafted) or closed (paid, disputed, written off, cancelled).",
            CASE_STATUSES),
)

# The learned reply classifier (L11, learn/text.py) plugs in here: reply text -> {feature name: value or Scored}.
TextProvider = Callable[[str], Mapping[str, FeatureValue]]
_TEXT_PROVIDER: TextProvider | None = None


def set_text_provider(fn: TextProvider | None) -> None:
    global _TEXT_PROVIDER
    _TEXT_PROVIDER = fn


def get_text_provider() -> TextProvider | None:
    return _TEXT_PROVIDER


_HANDLED = re.compile(r"\bfollow-?up on\b|\breminder drafted\b|\bdrafted\b|\bscheduled\b", re.I)
_CLOSED = re.compile(r"\b(?<!un)paid\b|\bdisputed\b|\bwritten off\b|\bcancel", re.I)


def case_status(raw: Any) -> str:
    """Reads the desk's status line (perception: what it says, not what to do about it)."""
    text = re.sub(r"^status:\s*", "", " ".join(str(raw or "").split()), flags=re.I)
    return "handled" if _HANDLED.search(text) else "closed" if _CLOSED.search(text) else "open"


def _invoice_features(facts: CaseFacts) -> dict[str, FeatureValue]:
    from datetime import date

    from ..dates import find_dates

    f = facts.fields or {}
    status = case_status(f.get("status"))
    reply = f.get("reply")
    if not isinstance(reply, str) or not reply.strip():
        no_reply = Unknown("the customer's latest reply (not on screen)", question="Read the latest reply first?")
        return {**{name: no_reply for name in (*TEXT_FEATURES, "days_until_promise", "promise_in_past", "date_issue",
                                              "future_dates")}, "case_status": status}
    reply = " ".join(reply.split())

    out: dict[str, FeatureValue] = {"case_status": status}
    got = dict(_TEXT_PROVIDER(reply)) if _TEXT_PROVIDER else {}
    for name in TEXT_FEATURES:
        out[name] = got[name] if name in got else Unknown(f"{name.replace('_', ' ')} (no reply classifier available)")

    try:
        today = date.fromisoformat(facts.today)
    except ValueError:
        bad = Unknown(f"the desk date '{facts.today}'", question="What is today's date on the desk?")
        return {**out, "days_until_promise": bad, "promise_in_past": bad, "date_issue": bad, "future_dates": bad}
    dates = find_dates(reply, today)
    if not dates:
        none = Unknown("a date in the reply (it names none)")
        out.update(days_until_promise=none, promise_in_past=none, date_issue=none, future_dates=none)
    else:
        latest = max(d.date for d in dates)  # several dates: the latest is the real promise
        pick = next(d for d in dates if d.date == latest)
        out.update(days_until_promise=(latest - today).days, promise_in_past=latest < today,
                   date_issue=bool(pick.issues), future_dates=len({d.date for d in dates if d.date >= today}))
    return out


# What decider._decide_invoice needs: the reply on screen, read for anything a person must handle and for its promise.
INVOICE_REQUIRED = (
    Required("reply_issue", "what the customer's reply raises"),
    Required("promise", "what the reply promises about payment"),
)

register_workflow(WorkflowFeatures(
    INVOICE, INVOICE_FEATURES, _invoice_features,
    # body and date are filled at run time (the person's habits, next business day by default), not written in rules
    {"draft_reminder": {}, "schedule_follow_up": {}}, INVOICE_REQUIRED))


register_workflow(WorkflowFeatures(
    EXPENSE,
    (
        Feature("over_limit", "bool", features_expense.DESCRIPTIONS["over_limit"]),
        Feature("receipt_matches", "bool", features_expense.DESCRIPTIONS["receipt_matches"]),
        Feature("receipt_attached", "bool", features_expense.DESCRIPTIONS["receipt_attached"]),
        Feature("category", "enum", features_expense.DESCRIPTIONS["category"], features_expense.CATEGORIES),
        Feature("amount", "number", features_expense.DESCRIPTIONS["amount"]),
        Feature("policy_limit", "number", features_expense.DESCRIPTIONS["policy_limit"]),
    ),
    features_expense.features,
    {"route": {"queue": features_expense.QUEUES}},
))
