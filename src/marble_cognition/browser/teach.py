"""Teach mode on a desk (docs/LEARN_THE_RULE.md 5.6): record a demo at verified DONE, learn, show the Learned card,
keep / edit / discard, list the rules.

``TeachController`` is the only thing that knows about teaching; ``DeskRuntime`` just calls four hooks on it
(``install``, ``on_tick``, ``on_hello``, ``handle`` for ``teach_*`` messages) and ``browser/teach.js`` is its UI, so
L3 can swap the learner (``store.learner``) or the card without touching the runtime.

One controller outlives page loads: the rule store (and the demo in flight) belong to the person, the page does not.
"""
from __future__ import annotations

import re
from dataclasses import replace
from functools import cache
from pathlib import Path
from typing import Any, Callable

from ..learn.features import feature_spec, features
from ..learn.rules import RuleAction
from ..learn.simple import PINNED_STOPS, Demo, LearnResult, rule_text, snapshot
from ..learn.store import LearnedDecider, RuleStore
from .desks import desk_url, purchase_case_ids
from .runtime import _Job, _now_ms

NOTICE_MS = 8000


@cache
def teach_script() -> str:
    return Path(__file__).with_name("teach.js").read_text(encoding="utf-8")


class TeachController:
    def __init__(self, store: RuleStore, cases: list[str] | None = None, log: Callable[[str], None] = print):
        self.store, self.log = store, log
        self.cases = cases if cases is not None else purchase_case_ids()
        self.rt = None
        self.decider = LearnedDecider(store)
        self.pending: Demo | None = None
        self.result: LearnResult | None = None
        self.stage = "idle"  # idle | why | thinking | learned | problem
        self._job: _Job | None = None
        self._problem: list[str] = []
        self._recorded: set[str] = set()  # cases already handled on this page load
        self._snap: dict[str, dict[str, Any]] = {}  # case -> feature snapshot at the decision point
        self._proposed: dict[str, tuple[str, str]] = {}  # case -> (rule id, queue) of a learned offer
        self._notice: tuple[str, bool, int] | None = None
        self._view: dict | None = None

    # --- wiring ----------------------------------------------------------------------------------------------------
    def bind(self, rt) -> None:
        """Attach to a runtime: its decider becomes the learned one, and the page gets the teach panel."""
        self.rt = rt
        rt.decider = self.decider

    def install(self, page) -> None:
        page.add_init_script(script=teach_script())

    def on_hello(self) -> None:
        """A fresh page load (or a desk reset): nothing on screen is routed any more."""
        self._recorded.clear()
        self._snap.clear()
        self._proposed.clear()
        self._view = None

    # --- every tick ----------------------------------------------------------------------------------------------
    def on_tick(self, facts, saved: str | None, nudge) -> None:
        rt = self.rt
        if facts is not None and facts.workflow_id == self.store.workflow_id:
            case = facts.case_id
            snap = snapshot(facts.workflow_id, features(facts))
            if snap is not None and saved is None:
                self._snap[case] = snap
            p = nudge.proposal if nudge else None
            if p is not None and p.action is not None and p.rule_id and not p.question:
                self._proposed[case] = (p.rule_id, p.action.params.get("queue", ""))
            if saved and case not in self._recorded and self.stage == "idle":
                self._on_done(facts, saved, snap)
        if self._job is not None and self._job.done.is_set():
            self._finish_job()
        if self._notice and _now_ms() > self._notice[2]:
            self._notice = None
        self._push()

    def _on_done(self, facts, saved: str, snap) -> None:
        case = facts.case_id
        m = re.fullmatch(rf"{re.escape(case)} → (.+)", saved)
        self._recorded.add(case)
        if m is None:
            return
        queue = m.group(1)
        snap = snap or self._snap.get(case)
        if snap is None:
            self._flash("I couldn't read this case cleanly, so I won't learn from it.", ok=False)
            return
        proposed = self._proposed.get(case)
        if proposed and proposed[1] == queue:
            self._flash(f"Followed {proposed[0].replace('_', ' ')}: nothing new to learn.")
            return
        self.pending = Demo(case, facts.workflow_id, snap, RuleAction(kind="route", params={"queue": queue}))
        self.stage = "why"

    # --- the person's responses (teach_* messages) -----------------------------------------------------------------
    def handle(self, msg: dict) -> None:
        kind = msg.get("kind")
        if kind in ("teach_why", "teach_skip", "teach_edit") and self.pending is not None and self.stage in ("why", "learned"):
            text = " ".join(str(msg.get("text") or "").split()) or None
            if kind != "teach_skip" or self.stage == "why":
                self.pending = replace(self.pending, why=text)
            self.stage, self.result = "thinking", None
            self._job = _Job(self.store.preview, self.pending)  # off the UI thread, like the decider
            self.log(f"[teach] learning from {self.pending.id}: {self.pending.action.params} why={text!r}")
        elif kind == "teach_keep" and self.stage == "learned" and self.result is not None and self.pending is not None:
            self.store.commit(self.result, kept=self.pending.id)
            self.log(f"[teach] kept v{self.store.ruleset.version}: {[r.id for r in self.store.ruleset.rules]}")
            self._flash(f"Kept. {len(self.store.ruleset.rules)} rule(s) saved to {self.store.rules_path.name}")
            self._reset_stage()
            self._refresh_decider()
        elif kind == "teach_discard" and self.stage in ("learned", "problem", "why", "thinking"):
            self.log("[teach] discarded")
            self._flash("Discarded. Nothing was learned." if self.stage != "problem" else "OK, nothing was learned.")
            self._reset_stage()
        elif kind == "teach_forget":
            rid = str(msg.get("id") or "")
            if self.store.forget_rule(rid):
                self.log(f"[teach] forgot {rid}")
                self._flash(f"Forgot {rid.replace('_', ' ')} and the demos behind it.")
                self._refresh_decider()
        elif kind == "teach_goto":
            self.goto(str(msg.get("case") or ""))
        if self.rt is not None:
            self.rt.tick()

    def _reset_stage(self) -> None:
        self.pending = self.result = self._job = None
        self.stage = "idle"

    def _refresh_decider(self) -> None:
        rt = self.rt
        if rt is not None:  # the proposal cache doesn't know the rules changed
            rt._cache.clear()
            rt._proposal = None
            rt._proposal_key = None

    def _finish_job(self) -> None:
        job, self._job = self._job, None
        if job.error is not None:
            self.log(f"[teach] learner failed: {type(job.error).__name__}: {job.error}")
            self.result, self.stage = None, "problem"
            self._problem = [f"I couldn't learn from this ({type(job.error).__name__}). Nothing changed."]
            return
        self.result = job.result
        self.stage = "learned" if self.result.ok and not self.result.rejected else "problem"

    def goto(self, case: str) -> None:
        rt = self.rt
        if rt is None or case not in self.cases or rt.desk != "purchase":
            return
        rt.page.goto(desk_url(rt.desk, case, rt.out_dir))
        self.on_hello()
        rt.start()

    def _flash(self, text: str, ok: bool = True) -> None:
        self._notice = (text, ok, _now_ms() + NOTICE_MS)

    # --- view ------------------------------------------------------------------------------------------------------
    def _lines(self) -> list[str]:
        d, r = self.pending, self.result
        if self.stage == "why" and d is not None:
            return [f"{d.id} is routed to {d.action.params.get('queue')}. Want me to learn from it?"]
        if self.stage == "thinking":
            return ["Learning…"]
        if self.stage == "problem":
            if r is not None and (r.rejected or r.questions):
                return [f"Not learned: {m}" for m in ([m for _, m in r.rejected] + list(r.questions))]
            return [f"Not learned: {m}" for m in self._problem or ["something went wrong."]]
        if self.stage == "learned" and r is not None and r.ruleset is not None and d is not None:
            spec = feature_spec(d.workflow_id)
            out = [f"Learned: {rule_text(x, spec)}. From {', '.join(x.source)}." for x in r.ruleset.rules if d.id in x.source]
            names = {x.id: x for x in r.ruleset.rules}
            for p in r.ruleset.precedence:
                if d.id in names[p.winner].source or d.id in names[p.loser].source:
                    out.append(f"Learned: when both apply, {names[p.winner].action.params.get('queue', 'it')} goes before "
                               f"{names[p.loser].action.params.get('queue', 'it')}. {p.why}.")
            return out or ["Learned: nothing new."]
        return []

    def _push(self) -> None:
        rt = self.rt
        if rt is None:
            return
        stops = [s.say for s in PINNED_STOPS.get(self.store.workflow_id, ())]
        case = rt.facts.case_id if rt.facts else ""
        view = {
            "stage": self.stage, "lines": self._lines(), "case": case if case in self.cases else "", "cases": self.cases,
            "rules": self.store.stats(), "pinned": stops,
            "notice": self._notice[0] if self._notice else "", "ok": self._notice[1] if self._notice else True,
            "why_default": (self.pending.why or "") if self.pending else "",
        }
        if view != self._view:
            self._view = view
            rt.page.evaluate("v => window.__teach && window.__teach.render(v)", view)

    def repaint(self) -> None:
        self._view = None
