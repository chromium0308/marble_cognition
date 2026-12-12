"""The agent's state -> the one window Marble Glass shows (the kit's table, "Agent moment -> Window").

Pure: it reads a ``Snapshot`` and returns plain JSON for ``ui/renderer.js``. Nothing here decides anything about the
case; the runtime's nudge is taken as given and only given a shape. "The smallest shape that holds the task."
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..gaps import ReviewCard
from ..models import Action, CaseFacts, Proposal
from ..trust import RUNG_NAMES, Standing

# Guardrail topics that always open Stop (kit README, "Trust ladder"). Other issues are ordinary questions (Ask).
STOP_ISSUES = ("bank_details", "already_paid", "wrong_amount", "dispute", "preferred_missing")
_STOP_TITLES = {
    "bank_details": "{name} mentions new bank details.",
    "already_paid": "{name} says this is already paid.",
    "wrong_amount": "{name} questions the amount.",
    "dispute": "{name} disputes this.",
    "preferred_missing": "There is no preferred vendor on this order.",
}
STOP_BODY = "I don't act on this, however often you've approved the rule. Left untouched for you."
GUARDRAIL_LINE = "Bank details, disputes, wrong amounts and \"already paid\" always stop, whatever the rung."
QUEUES = {"purchase": ("Vendor review", "Budget review", "Purchasing"),
          "expense": ("Approve", "Manager review", "Return to employee")}
_ACCEPT = {"draft_reminder": "Draft it", "schedule_follow_up": "Schedule it", "route": "Route it",
           "open_case": "Open it"}
_HINT_MAX = 70
_MAX_ROWS = 6


@dataclass
class Snapshot:
    """What the window needs to know, read off the runtime by ``desktop.sink``."""

    view: dict[str, Any]  # the runtime's own overlay view (mode, reason, status, undo, card, trust, ...)
    proposal: Proposal | None = None
    facts: CaseFacts | None = None
    standing: Standing | None = None  # the trust ladder's row for this proposal, when the ladder is on
    promote_streak: int = 3
    user_name: str = ""
    card: ReviewCard | None = None  # the "finish for you" plan, once the person is back
    your_steps: list[str] = field(default_factory=list)  # what they had already done on that case
    undo: tuple[Action, str, int] | None = None  # action, case, ms left in the 5 s window
    done_now: tuple[Action, str] | None = None  # just done, with no undo path
    run: list[tuple[Action, str]] = field(default_factory=list)  # earlier Do-rung steps of the current streak
    run_elapsed_s: int = 0
    away: bool = False
    open_count: int = 0
    welcome: dict[str, Any] | None = None  # {"minutes": n, "done": [(action, case, ok), ...]}
    teach: dict[str, Any] | None = None  # {"stage", "lines", "demo_id", "rules", "questions", "why_default"}
    notice: str = ""  # a one-line message from teach mode
    paused: bool = False


def guardrail_of(proposal: Proposal | None) -> str | None:
    """The guardrail topic behind a question, or None: a pinned stop, or an issue the decider never handles alone."""
    if proposal is None or proposal.action is not None:
        return None
    for e in proposal.evidence:
        topic = e.removeprefix("issue: ") if e.startswith("issue: ") else None
        if e.startswith("pinned stop "):
            return e.removeprefix("pinned stop ")
        if topic in STOP_ISSUES:
            return topic
        if e.startswith("status: ") and any(w in e.casefold() for w in ("paid", "disputed")):
            return "already_paid" if "paid" in e.casefold() else "dispute"
    return None


def done_text(action: Action) -> str:
    """What happened, in the past tense."""
    if action.kind == "draft_reminder":
        return "Drafted reminder"
    if action.kind == "schedule_follow_up":
        return "Follow-up set" + action.label.removeprefix("Schedule follow-up")
    if action.kind == "route":
        return f"Routed to {action.params.get('queue', 'the queue')}"
    return f"Opened {action.params.get('case', 'the case')}"


def quote_of(proposal: Proposal | None, facts: CaseFacts | None) -> str:
    """The text Marble decided on: the quoted reply, or the order or claim on screen."""
    for e in proposal.evidence if proposal else ():
        if e.startswith('reply: "') and e.endswith('"'):
            return e[len('reply: "'):-1]
    f = facts.fields if facts else {}
    if f.get("reply"):
        return str(f["reply"])
    if f.get("item"):
        parts = [str(f["item"])]
        if f.get("total") not in (None, ""):
            parts.append(f"{f['total']} of {f.get('budget') or '?'} budget")
        for v in f.get("vendors") or []:
            if v.get("name") == f.get("preferred"):
                parts.append(f"{v['name']} {v.get('status', '')}".strip())
        return " · ".join(parts)
    if f.get("amount") not in (None, ""):
        limit = f", limit {f['policy_limit']}" if f.get("policy_limit") not in (None, "") else ""
        return f"{f.get('category', 'Claim')} {f['amount']}{limit}"
    return ""


def _case(s: Snapshot) -> str:
    return s.facts.case_id if s.facts else ""


def _name(s: Snapshot) -> str:
    f = s.facts.fields if s.facts else {}
    return str(f.get("name") or f.get("employee") or "")


def _clip(text: str, limit: int = _HINT_MAX) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _reason(view: dict) -> str:
    text = " ".join(str(view.get("reason") or "").split())
    head, sep, tail = text.partition(": ")
    return tail if sep and head.casefold() in ("quiet", "waiting", "asking", "offering", "hint", "why") else text


def _title(s: Snapshot, action: Action) -> str:
    label, name = action.label, _name(s)
    if action.kind == "schedule_follow_up" and name:
        return f"Schedule {name}'s follow-up{label.removeprefix('Schedule follow-up')}?"
    return f"{label}?"


def _why(s: Snapshot) -> dict[str, Any]:
    """The Why window's content; every window carries it so ``?`` opens it without a round trip."""
    st, mode = s.standing, s.view.get("mode")
    action = s.proposal.action if s.proposal else None
    rows = [{"text": r["say"], "badge": r["badge"], "progress": r["progress"]} for r in s.view.get("trust") or []]
    if st is None:
        rung = 0 if mode in ("ask", "silent", "hint") else 1
        text = "The trust ladder is off, so every rule asks or offers and none acts alone."
        title = action.label if action else "Why I'm quiet" if mode == "silent" else "Why I'm asking"
    else:
        rung = st.rung
        text = f"{st.accepts} approvals so far."
        if rung < st.max_rung:
            text += f" {max(1, s.promote_streak - st.streak)} more in a row moves it to {RUNG_NAMES[rung + 1]}."
        text += " One dismissal or undo puts it back to Ask."
        title = st.say or (action.label if action else st.key)
    return {"title": title, "rung": rung, "text": text, "reason": _reason(s.view), "guardrail": GUARDRAIL_LINE,
            "tag": f"{s.user_name}'s trust" if s.user_name else "Your trust", "case": _case(s), "rows": rows[:4]}


def _tag(s: Snapshot) -> str:
    st = s.standing
    if st is None:
        return "Offer"
    if st.rung >= st.max_rung:
        return RUNG_NAMES[st.rung]
    return f"{RUNG_NAMES[st.rung]} · {min(st.streak, s.promote_streak)}/{s.promote_streak}"


def _presence(s: Snapshot) -> dict[str, Any]:
    if s.away and s.open_count > 0 and not s.paused:
        n = s.open_count
        return {"kind": "presence", "variant": "pill", "title": f"{n} thing{'s' if n != 1 else ''} I can take",
                "sub": "while you're away"}
    return {"kind": "presence", "variant": "dot", "paused": s.paused}


def _hint(text: str) -> dict[str, Any]:
    return {"kind": "hint", "text": _clip(text)}


def _stop(s: Snapshot, issue: str, proposal: Proposal) -> dict[str, Any]:
    title = _STOP_TITLES.get(issue, "This one needs you.").format(name=_name(s) or "The reply")
    return {"kind": "stop", "case": _case(s) or (s.card.case_id if s.card else ""), "title": title,
            "quote": quote_of(proposal, s.facts), "body": STOP_BODY, "tag": "Always asks"}


def _ask(s: Snapshot) -> dict[str, Any]:
    p, mode_q = s.proposal, str(s.view.get("question") or "")
    workflow = s.facts.workflow_id if s.facts else ""
    desk = "purchase" if "purchase" in workflow else "expense" if "expense" in workflow else "invoice"
    action = p.action if p else None
    if action is not None:
        chips = [{"label": "Yes, do it", "send": "yes", "selected": True}]
        others = [q for q in QUEUES.get(desk, ()) if q != action.params.get("queue")][:2]
        chips += [{"label": q, "send": q, "selected": False} for q in others]
        if desk == "invoice" and action.kind != "draft_reminder":
            chips.append({"label": "Draft a reminder", "send": "Draft a reminder", "selected": False})
        title, accept = _title(s, action), _ACCEPT[action.kind]
    else:
        texts = QUEUES.get(desk) or ("Draft a reminder", "Follow up Monday")
        chips = [{"label": t, "send": t, "selected": False} for t in texts]
        title, accept = mode_q.split(" Say yes,")[0], "Answer" if desk == "invoice" else "Route it"
    return {"kind": "ask", "caption": "Need your call", "case": _case(s), "title": title,
            "body": p.rationale if p else _reason(s.view), "chips": chips, "input": True, "accept": accept,
            "tag": "Ask"}


def _offer(s: Snapshot) -> dict[str, Any]:
    p = s.proposal
    action = p.action
    return {"kind": "offer", "caption": "Next step", "case": _case(s), "title": _title(s, action),
            "quote": "" if action.kind == "open_case" else quote_of(p, s.facts), "why": p.rationale,
            "accept": _ACCEPT[action.kind], "tag": _tag(s)}


def _undo(action: Action, case: str, remaining_ms: int, can_undo: bool) -> dict[str, Any]:
    return {"kind": "undo", "text": done_text(action), "case": case, "can_undo": can_undo, "seconds": 5,
            "remaining_ms": remaining_ms}


def _run(s: Snapshot) -> dict[str, Any]:
    now = s.proposal.action
    n = len(s.run) + 1
    rows = [{"state": "done", "text": done_text(a), "case": c} for a, c in s.run]
    more = max(0, len(rows) - (_MAX_ROWS - 1))
    rows = rows[more:] + [{"state": "now", "text": now.label, "case": _case(s)}]
    m, sec = divmod(s.run_elapsed_s, 60)
    return {"kind": "run", "caption": f"Working · {n} of {n}", "elapsed": f"{m:02d}:{sec:02d}",
            "title": "Doing the steps you trust me with", "progress": round(100 * len(s.run) / n), "rows": rows,
            "more": more, "footer": "Any input hands control back to you."}


def _finish(s: Snapshot) -> dict[str, Any]:
    card = s.card
    rows = [{"state": "done", "text": t, "who": "you"} for t in s.your_steps[-2:]]
    for i, step in enumerate(card.steps):
        row = {"state": "now" if i == 0 else "todo", "text": step.label}
        if i == 0:
            row["who"] = "next"
        rows.append(row)
    ready = card.kind == "ready"
    buttons = ([{"choice": "merge", "label": "Finish it", "primary": True},
                {"choice": "checkout", "label": "Check out"},
                {"choice": "close", "label": "Leave it"}] if ready else [{"choice": "close", "label": "Leave it"}])
    done = len(s.your_steps[-2:])
    habit = next((step.habit for step in card.steps if step.habit), None)
    return {"kind": "finish_for_you", "case": card.case_id,
            "caption": f"You stopped at step {done} of {done + len(card.steps)}" if done else "You stopped mid-case",
            "title": f"Finish {card.case_id} the way you would?" if ready else f"{card.case_id} needs you",
            "rows": rows[-_MAX_ROWS:],
            "diff": [{"field": d.field, "before": d.before or "(empty)", "after": d.after} for d in card.diff],
            "checks": [{"text": f"{c.name}: {c.detail}"} for c in card.checks if not c.ok],
            "provenance": habit or (card.proposal.rationale if card.proposal else ""),
            "question": card.question or "", "buttons": buttons}


def _welcome(s: Snapshot) -> dict[str, Any]:
    done = s.welcome["done"]
    needs, rows = [], []
    if s.card is not None:
        needs.append({"icon": "halt" if guardrail_of(s.card.proposal) else "warn",
                      "text": "Needs your answer" if s.card.kind != "ready" else "A case you left half done",
                      "case": s.card.case_id, "button": "Open", "act": "close_local"})
    undoable = (s.undo[0], s.undo[1]) if s.undo else None
    for action, case, ok in done:
        row = {"icon": "ok" if ok else "warn", "text": done_text(action) if ok else f"Not done: {action.label}",
               "case": case}
        if (action, case) == undoable:
            row.update(button="Undo", act="undo")
        rows.append(row)
    n_done = sum(1 for *_, ok in done if ok)
    out = {"kind": "welcome_back", "caption": f"While you were away · {s.welcome['minutes']} min",
           "title": "Welcome back. Here's what moved.",
           "stats": {"done": n_done, "needs": len(needs), "left": len(done) - n_done},
           "rows": (needs + rows)[:_MAX_ROWS], "more": max(0, len(needs + rows) - _MAX_ROWS), "accept": "Keep all"}
    if needs:
        out["open_case"] = needs[0]["case"]
    return out


def _teach(s: Snapshot) -> dict[str, Any]:
    t = s.teach
    stage, demo = t["stage"], t.get("demo_id") or ""
    out: dict[str, Any] = {"kind": "teach", "stage": stage, "case": demo, "rows": []}
    if stage == "why":
        out.update(caption="Teach me", title=" ".join(t["lines"]), placeholder="Why this one? (optional, one line)")
    elif stage == "thinking":
        out.update(caption="Teach me", title="Learning…")
    elif stage == "problem":
        out.update(caption="Not learned", title="I couldn't turn that into a rule",
                   rows=[{"icon": "warn", "text": line} for line in t["lines"]])
    else:
        rules = [r for r in t["rules"] if demo in r["source"]] or t["rules"]
        sources = list(dict.fromkeys(c for r in rules for c in r["source"]))
        out.update(caption=f"New rule · from {len(sources)} demo{'' if len(sources) == 1 else 's'}",
                   title="Here's the rule I think you're using",
                   rule=" ".join(f"{r['text'].rstrip('.')}." for r in rules) or " ".join(t["lines"]),
                   rows=[{"icon": "ok", "text": "Matches your demo", "case": c} for c in sources[-3:]]
                   + [{"icon": "warn", "text": q} for q in t.get("questions") or []],
                   tag="Starts at Ask", edit_default=t.get("why_default") or "")
    return out


def _shape(s: Snapshot) -> dict[str, Any]:
    mode = s.view.get("mode", "silent")
    p = s.proposal
    action = p.action if p else None
    if s.paused:
        return _presence(s)
    if s.undo is not None and not (mode == "review" and s.welcome):
        return _undo(*s.undo, can_undo=True)
    if s.welcome and s.welcome["done"] and not (s.away or mode == "act"):
        return _welcome(s)
    if s.teach and s.teach.get("stage") not in (None, "idle"):
        return _teach(s)
    if mode == "review" and s.card is not None:
        if s.card.kind != "ready" and (issue := guardrail_of(s.card.proposal)):
            return _stop(s, issue, s.card.proposal)
        return _finish(s)
    if mode == "act" and action is not None:
        return _run(s) if s.run else {"kind": "undo", "text": f"Doing: {action.label}", "case": _case(s),
                                      "can_undo": False, "seconds": 5, "remaining_ms": 5000, "busy": True}
    if s.done_now is not None and mode in ("silent", "hint"):
        return _undo(*s.done_now, remaining_ms=5000, can_undo=False)
    if mode == "ask":
        issue = guardrail_of(p)
        return _stop(s, issue, p) if issue else _ask(s)
    if mode == "offer" and action is not None:
        return _offer(s)
    if mode == "hint" and (action is not None or s.view.get("label")):
        label = action.label if action else s.view["label"]
        return _hint(f"{_case(s)}: likely next, {label[:1].lower()}{label[1:]}." if _case(s) else f"Likely next: {label}.")
    status = str(s.view.get("status") or "")
    if status and (not s.view.get("ok", True) or status.startswith(("Closed", "Undone"))):
        return _hint(status)
    if s.notice:
        return _hint(s.notice)
    return _presence(s)


def window_state(s: Snapshot) -> dict[str, Any]:
    """The window to show: exactly one."""
    out = _shape(s)
    out["explain"] = _why(s)  # not "why": that is the offer's own reason line
    return out
