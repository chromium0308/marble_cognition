"""personal/impact.py and the "What Marble learned" window: measured impact, where to start."""
from __future__ import annotations

from marble_cognition.personal import impact, view
from marble_cognition.personal.contracts import Episode, PageEvent
from marble_cognition.trust import ASK, TrustLedger
from test_personal_app import routine


def ep(gaps):
    t, evs = 100.0, []
    for g in [0.0, *gaps]:
        t += g
        evs.append(PageEvent(ts=t, tab_id="t", url="https://x.example/", origin="https://x.example", kind="click"))
    return Episode(id="e", tab_id="t", origin="https://x.example", started=evs[0].ts, ended=evs[-1].ts, events=evs)


def test_step_seconds_is_the_persons_own_median_and_ignores_breaks():
    assert impact.step_seconds([ep([2, 3, 3, 4, 300, 5])]) == 3.0
    assert impact.step_seconds([ep([2])]) == impact.DEFAULT_STEP_S


def test_potential_rises_with_frequency_and_halves_when_risky():
    few, many = routine(), routine()
    few.support, many.support = 2, 12
    assert impact.potential(many) > impact.potential(few)
    assert impact.potential(routine(risky=True)) < impact.potential(routine()) / 1.5
    assert 1 <= impact.potential(many) <= 99


def test_impact_counts_kept_runs_rate_and_minutes_given_back():
    ledger = TrustLedger()
    for case in ("a", "b", "c"):
        ledger.record("me", "r1", "accept", case)
    ledger.record("me", "r1", "undo", "d")
    r = routine()  # two steps
    imp = impact.impact([r], lambda k: ledger.standing("me", k), step_s=6.0)
    assert imp["done"] == 3 and imp["rate"] == 75 and imp["saved_s"] == 36.0
    assert imp["per"]["r1"]["saved"] == "36 s"
    assert impact.summary(imp) == "3 runs done for you · 36 s given back · 75% kept without an undo or a no"
    empty = impact.impact([r], lambda k: TrustLedger().standing("me", k), step_s=4.0)
    assert empty["rate"] is None and impact.summary(empty).startswith("Nothing done for you yet")


def test_learned_view_ranks_by_potential_and_shows_the_summary():
    low, high = routine("low"), routine("high", title="Triage the inbox")
    low.support, high.support = 2, 20
    ledger = TrustLedger()
    ledger.record("me", "high", "accept", "x")
    imp = impact.impact([low, high], lambda k: ledger.standing("me", k), 5.0)
    state = view.learned([low, high], lambda _r: ASK, False, False, imp)
    assert [r["id"] for r in state["rows"]] == ["high", "low"]
    assert state["rows"][0]["saved"] == "10 s" and state["rows"][1]["saved"] == ""
    assert state["impact"].startswith("1 run done for you")
    plain = view.learned([low, high], lambda _r: ASK, False, False)  # old callers: unchanged order, no impact
    assert [r["id"] for r in plain["rows"]] == ["low", "high"] and plain["impact"] == ""
