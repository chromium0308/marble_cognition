"""Measured impact and "where to start", from what Marble already keeps: the owner's episodes and the trust ledger.

Display only; nothing here picks an action. Pure functions, so the numbers are easy to test and to explain:

- ``step_seconds``: how long one step takes this person by hand (median gap between their own events).
- ``impact``: runs Marble did that stuck (accepted and not undone), the share approved without an undo or a no,
  and minutes given back = steps Marble did x the person's own seconds per step.
- ``potential``: 0-100 automation potential of a routine: how often it comes back, how long it is, and a halving
  for steps that send, pay, delete or publish (those always need a person, like Marble's "Refund over €500").
"""
from __future__ import annotations

import math
from statistics import median
from typing import Any, Callable, Iterable

from .contracts import Episode, LearnedRoutine

DEFAULT_STEP_S = 4.0
MAX_GAP_S = 30.0  # a longer gap is a break, not a step


def step_seconds(episodes: Iterable[Episode]) -> float:
    gaps = [b.ts - a.ts for ep in episodes for a, b in zip(ep.events, ep.events[1:]) if 0 < b.ts - a.ts <= MAX_GAP_S]
    return round(median(gaps), 2) if len(gaps) >= 5 else DEFAULT_STEP_S


def potential(routine: LearnedRoutine) -> int:
    """0-100. Frequency saturates (5 runs ~ 70%), length saturates at ~6 steps, risky routines are halved."""
    freq = 1 - math.exp(-routine.support / 4)
    length = min(1.0, (len(routine.steps) + 1) / 6)
    score = 100 * (0.6 * freq + 0.4 * length) * (0.5 if routine.risky else 1.0)
    return max(1, min(99, round(score)))


def _minutes(seconds: float) -> str:
    if seconds < 60:
        return f"{round(seconds)} s"
    return f"{seconds / 60:.1f} min" if seconds < 600 else f"{round(seconds / 60)} min"


def impact(routines: list[LearnedRoutine], standing: Callable[[str], Any], step_s: float) -> dict[str, Any]:
    """Totals plus one entry per routine. ``standing(rule_id)`` -> trust.Standing (accepts, outcomes)."""
    per: dict[str, dict[str, Any]] = {}
    done = outcomes = 0
    saved = 0.0
    for r in routines:
        st = standing(r.rule_id)
        s = st.accepts * len(r.steps) * step_s
        per[r.rule_id] = {"done": st.accepts, "saved": _minutes(s) if st.accepts else "", "potential": potential(r)}
        done += st.accepts
        outcomes += st.outcomes
        saved += s
    rate = round(100 * done / outcomes) if outcomes else None
    return {"done": done, "rate": rate, "saved_s": round(saved, 1), "saved": _minutes(saved),
            "step_s": step_s, "per": per}


def summary(imp: dict[str, Any]) -> str:
    """One line for the window: what Marble has given back so far."""
    if not imp["done"]:
        return f"Nothing done for you yet. One step takes you about {imp['step_s']:g} s by hand."
    rate = f" · {imp['rate']}% kept without an undo or a no" if imp["rate"] is not None else ""
    return f"{imp['done']} run{'' if imp['done'] == 1 else 's'} done for you · {imp['saved']} given back{rate}"


__all__ = ["step_seconds", "potential", "impact", "summary", "DEFAULT_STEP_S"]
