"""Which Marble Glass window a suggestion gets, and the JSON each window is drawn from. Pure."""
from __future__ import annotations

from typing import Any

from ..trust import ASK, DO, RUNG_NAMES, Standing
from .contracts import LearnedRoutine, Suggestion

HINT_BELOW = 0.5  # under this confidence Marble only mentions it
UNDO_S = 5
GUARDRAIL = ("Everything stays on this computer. Steps that send, pay, delete or publish are never done "
             "on their own.")


def decide(confidence: float, rung: int, risky: bool, ambiguous: bool) -> str:
    """-> "hint" | "ask" | "offer" | "do" | "stop" """
    if confidence < HINT_BELOW:
        return "hint"
    if risky and rung >= DO:
        return "stop"  # earned or not, Marble won't do this one by itself
    if ambiguous:
        return "ask"
    if risky:
        return "offer"
    return "do" if rung >= DO else "ask" if rung == ASK else "offer"


def _times(n: int) -> str:
    return f"{n} time{'' if n == 1 else 's'}"


def _site(origin: str) -> str:
    return origin.split("://", 1)[-1] or "this site"


def explain(routine: LearnedRoutine | None = None, standing: Standing | None = None) -> dict[str, Any]:
    """The Why window."""
    if routine is None:
        return {"title": "Watching and learning", "rung": ASK, "reason": "", "rows": [], "case": "",
                "text": "I offer help once I've seen you do the same thing more than once.",
                "guardrail": GUARDRAIL, "tag": "Your trust"}
    rung = standing.rung if standing else ASK
    text = (f"You've done this {_times(routine.support)} on {_site(routine.origin)} "
            f"({len(routine.evidence)} episodes of evidence). Trust: {RUNG_NAMES[rung]}.")
    reason = "It can send, pay, delete or publish, so I only ever offer it." if routine.risky else ""
    return {"title": routine.title, "rung": rung, "text": text, "reason": reason, "rows": [], "case": "",
            "guardrail": GUARDRAIL, "tag": "Your trust"}


def presence(paused: bool) -> dict[str, Any]:
    return {"kind": "presence", "variant": "dot", "paused": paused}


def notice(text: str) -> dict[str, Any]:
    """A one-line hint that is not about any routine (for example, after Option+L found nothing)."""
    return {"kind": "hint", "text": text}


def suggestion_window(kind: str, s: Suggestion, standing: Standing) -> dict[str, Any]:
    """The window for decide()'s "hint", "ask", "offer" or "stop"."""
    why = f"You've done this {_times(s.routine.support)} on {_site(s.routine.origin)}."
    if kind == "hint":
        return {"kind": "hint", "text": s.routine.title}
    if kind == "ask":
        return {"kind": "ask", "caption": "Need your call", "case": "", "title": s.question, "body": why,
                "chips": [{"label": "Yes, do it", "send": "yes", "selected": True},
                          {"label": "Not this time", "send": "no", "selected": False}],
                "input": False, "accept": "Do it", "tag": "Ask"}
    if kind == "stop":
        return {"kind": "stop", "case": "", "title": "I won't do this one by myself.", "quote": s.routine.title,
                "body": "It can send, pay, delete or publish. From now on I'll only offer it.",
                "tag": "Never automatic", "open_label": "Show me"}
    tag = "Offer" if s.routine.risky else f"{RUNG_NAMES[standing.rung]} · {standing.progress()}"
    return {"kind": "offer", "caption": "Next step", "case": "", "title": s.question, "quote": "", "why": why,
            "accept": "Do it", "tag": tag}


def choose_window(question: str, options: list) -> dict[str, Any]:
    """Ask which of the person's usual choices to make; nothing is preselected, because Marble doesn't know."""
    return {"kind": "ask", "caption": "Need your call", "case": "", "title": question,
            "body": "You don't always do the same thing here, so I won't guess.",
            "chips": [{"label": label, "send": f"option:{i}", "selected": False}
                      for i, (label, _s) in enumerate(options)],
            "input": False, "accept": "Do it", "tag": "Ask"}


def doing(title: str) -> dict[str, Any]:
    return {"kind": "undo", "text": f"Doing: {title}", "case": "", "can_undo": False, "seconds": UNDO_S,
            "remaining_ms": UNDO_S * 1000, "busy": True}


def done(text: str, remaining_ms: int, can_undo: bool) -> dict[str, Any]:
    return {"kind": "undo", "text": text, "case": "", "can_undo": can_undo, "seconds": UNDO_S,
            "remaining_ms": remaining_ms}


def stopped(error: str, steps_done: int, total: int) -> dict[str, Any]:
    return {"kind": "stop", "case": "", "title": "I stopped.", "quote": "",
            "body": f"{error}. {steps_done} of {total} steps done.", "tag": "Nothing else done", "open_label": "Show me"}


def learned(routines: list[LearnedRoutine], rung_of, confirm: bool, paused: bool) -> dict[str, Any]:
    """"What Marble learned": every routine with Forget, plus Pause and Forget everything."""
    n = len(routines)
    return {"kind": "learned", "confirm": confirm, "paused": paused,
            "title": f"{n} routine{'' if n == 1 else 's'} learned" if n else "Nothing learned yet",
            "rows": [{"id": r.rule_id, "text": r.title, "count": r.support,
                      "badge": "Offer only" if r.risky else RUNG_NAMES[rung_of(r.rule_id)]} for r in routines]}



def handoff_window(s: Suggestion, site: str, issue_title: str, why: str) -> dict[str, Any]:
    """A message just arrived that the person usually files elsewhere. Always an Offer: creating it publishes."""
    return {"kind": "offer", "caption": "Next step", "case": "", "title": s.question, "quote": issue_title,
            "why": why, "accept": f"Create in {site}", "tag": "Offer"}


def handoff_explain(title: str, text: str) -> dict[str, Any]:
    return {"title": title, "rung": ASK, "text": text,
            "reason": "Creating an issue publishes it, so I fill it in and you press Create.", "rows": [], "case": "",
            "guardrail": GUARDRAIL, "tag": "Your trust"}


def handoff_paused(n_fields: int, sender: str, commit: str, used_prefill: bool) -> dict[str, Any]:
    word = commit.split()[0] if commit else "Create"
    title = f"Filled {n_fields} field{'' if n_fields == 1 else 's'} from {sender}'s message. Review and press {word}."
    body = ("I opened the new-issue form from its address with the title and description" if used_prefill
            else "I stopped before") + f" '{commit}'. I won't press it."
    return {"kind": "stop", "case": "", "title": title, "quote": "", "body": body, "tag": "Paused before write",
            "open_label": "Show me"}
