"""Teach mode on a desk (docs/LEARN_THE_RULE.md 5.6): record a demo at verified DONE, learn, show the Learned card,
keep / edit / discard, list the rules.

``TeachController`` is the only thing that knows about teaching; ``DeskRuntime`` just calls four hooks on it
(``install``, ``on_tick``, ``on_hello``, ``handle`` for ``teach_*`` messages) and ``browser/teach.js`` is its UI, so
L3 can swap the learner (``store.learner``) or the card without touching the runtime.

One controller outlives page loads: the rule store (and the demo in flight) belong to the person, the page does not.

L3 (#40) on top of that:
* learned rules are kept per person (``data/learned/<user_id>/``): ``per_user`` builds a controller whose store follows
  the runtime's ``user_id`` (``on_user``), so Alex's rules never reach Sam;
* learning goes ``store.preview`` -> ``make_learner()`` backend -> ``verify.learn_and_verify`` on a worker thread
  (``_Job``), so the desk and the page stay live while it runs; a failure keeps the last good rules;
* accepting a learned offer (and finishing the route) records one more demo for that rule, quietly;
* the "why?" field never takes focus: it appears, and waits for the person to click or Tab to it.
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
from ..learn.store import DATA_LEARNED, LearnedDecider, RuleStore
from ..models import PURCHASE
from .desks import desk_url, purchase_case_ids
from .runtime import _Job, _now_ms

NOTICE_MS = 8000


def _safe(user_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", user_id or "default").strip(".") or "default"


@cache
def teach_script() -> str:
    return Path(__file__).with_name("teach.js").read_text(encoding="utf-8")


class TeachController:
    def __init__(self, store: RuleStore, cases: list[str] | None = None, log: Callable[[str], None] = print,
                 store_for: Callable[[str], RuleStore] | None = None):
        self.store, self.log, self.store_for = store, log, store_for  # store_for(user_id): per-person rules (on_user)
        self.user_id: str | None = None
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
        self._snap_facts: dict[str, dict[str, Any]] = {}  # case -> the facts those features were read from
        self._auto = False  # the demo in flight is a followed offer: learn it quietly, no card
        self._proposed: dict[str, tuple[str, str]] = {}  # case -> (rule id, queue) of a learned offer
        self._notice: tuple[str, bool, int] | None = None
        self._view: dict | None = None

    # --- wiring ----------------------------------------------------------------------------------------------------
    @classmethod
    def per_user(cls, root: Path | None = None, learner: Any = None, **kw) -> "TeachController":
        """A controller whose rules live in ``<root>/<user_id>/`` (default ``data/learned``): one folder per person.
        ``learner``: an L2 ``Learner`` (default ``MARBLE_LEARNER``, else the offline simple one)."""
        base = Path(root) if root is not None else DATA_LEARNED
        make = lambda uid: RuleStore(PURCHASE, base / _safe(uid), learner=learner)  # noqa: E731
        return cls(make("default"), store_for=make, **kw)

    def forget_everything(self, user_id: str | None = None) -> None:
        """Demo reset: forget every learned rule (and demo) for this person."""
        if self.store_for is not None:
            self.store = self.store_for(user_id or "default")
            self.decider.store = self.store
        self.store.clear()

    def bind(self, rt) -> None:
        """Attach to a runtime: the learned rules become its base decider (the profile's personal rules still layer on
        top, and the old decider answers other workflows), and the page gets the teach panel."""
        self.rt = rt
        self.decider.fallback = rt._base_decider
        rt._base_decider = rt.decider = self.decider

    def describe(self, rule_id: str) -> tuple[int | None, str | None]:
        """(supporting demos, plain-words text) of a learned rule, for the trust ladder's evidence cap and its panel."""
        rule = next((r for r in self.store.ruleset.rules if r.id == rule_id), None)
        if rule is None:
            return None, None
        return len(rule.source), rule_text(rule, feature_spec(self.store.workflow_id))

    def on_user(self, user_id: str) -> None:
        """The person on screen changed: swap in their rules. Whatever was being taught belongs to the last person."""
        if user_id == self.user_id:
            return
        self.user_id = user_id
        if self.store_for is not None:
            self.store = self.store_for(user_id)
            self.decider.store = self.store
        self._job = None  # an older job finishes into the void
        self._reset_stage()
        self.on_hello()
        self._refresh_decider()

    def install(self, page) -> None:
        page.add_init_script(script=teach_script())

    def on_hello(self) -> None:
        """A fresh page load (or a desk reset): nothing on screen is routed any more."""
        self._recorded.clear()
        self._snap.clear()
        self._snap_facts.clear()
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
                self._snap_facts[case] = {"fields": dict(facts.fields), "today": facts.today}
            p, clean = (nudge.proposal if nudge else None), self.decider.clean.get(case)
            # a learned rule's proposal, however the ladder dresses it (offer, or a question at the Ask rung)
            if p is not None and p.action is not None and clean is not None and p.rule_id == clean[0]:
                self._proposed[case] = clean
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
        demo = Demo(case, facts.workflow_id, snap, RuleAction(kind="route", params={"queue": queue}),
                    facts=self._snap_facts.get(case) or {"fields": dict(facts.fields), "today": facts.today})
        if proposed and proposed[1] == queue:
            # the person took the agent's learned offer: that is one more example for the rule, no question asked
            rule = next((r for r in self.store.ruleset.rules if r.id == proposed[0]), None)
            theirs = self.store.feedback()  # the person's own sentence behind that rule: the new example shares its reading
            why = next((theirs[s] for s in (rule.source if rule else ()) if s in theirs), None)
            demo = replace(demo, why=why)
            self.pending, self._auto, self.stage = demo, True, "thinking"
            self._job = _Job(self.store.preview, demo)
            self.log(f"[teach] {case} followed {proposed[0]}: recording it as a demo")
            return
        self.pending = demo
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
            before = {r.id: (r.when, r.action) for r in self.store.ruleset.rules}
            self.store.commit(self.result, kept=self.pending.id)
            self._relearned(before)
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

    def _relearned(self, before: dict) -> None:
        """Keep the L7 ladder in step with the rules: a rule whose condition or action changed has to earn trust again
        from Ask, and a rule the ladder already tracks gets its current evidence (supporting demos) and wording."""
        rt = self.rt
        if rt is None or getattr(rt, "trust", None) is None:
            return
        tracked = {s.key for s in rt.trust.standings(rt.user_id)}
        for r in self.store.ruleset.rules:
            if r.id in before and before[r.id] != (r.when, r.action):
                rt.trust.relearn(rt.user_id, r.id)
            if r.id in tracked:
                demos, say = self.describe(r.id)
                rt.trust.configure(rt.user_id, r.id, demos=demos, say=say)

    def _reset_stage(self) -> None:
        self.pending = self.result = self._job = None
        self.stage, self._auto = "idle", False

    def _refresh_decider(self) -> None:
        rt = self.rt
        if rt is not None:  # the proposal cache doesn't know the rules changed
            rt._cache.clear()
            rt._proposal = None
            rt._proposal_key = None

    def _finish_job(self) -> None:
        job, self._job = self._job, None
        if self._auto:
            return self._finish_auto(job)
        if job.error is not None:
            self.log(f"[teach] learner failed: {type(job.error).__name__}: {job.error}")
            self.result, self.stage = None, "problem"
            self._problem = [f"I couldn't learn from this ({type(job.error).__name__}). Nothing changed."]
            return
        self.result = job.result
        self.stage = "learned" if self.result.ok and not self.result.rejected else "problem"

    def _finish_auto(self, job: _Job) -> None:
        demo, res = self.pending, job.result
        if job.error is None and res is not None and res.ok and not res.rejected and demo is not None:
            before = {r.id: (r.when, r.action) for r in self.store.ruleset.rules}
            self.store.commit(res, kept=None)
            self._relearned(before)
            rule = next((r for r in self.store.ruleset.rules if demo.id in r.source), None)
            self.log(f"[teach] recorded {demo.id} (v{self.store.ruleset.version}); {rule.id if rule else '?'} now has "
                     f"{len(rule.source) if rule else 0} demos")
            self._flash(f"Followed the offer: recorded {demo.id} as another example"
                        + (f" for {rule.id.replace('_', ' ')} ({len(rule.source)} demos)." if rule else "."))
            self._reset_stage()
            self._refresh_decider()
        else:  # not clean: keep the rules as they were, don't pester
            self.log(f"[teach] couldn't record {demo.id if demo else '?'}; rules unchanged")
            self._flash("Followed the offer. I couldn't add it as an example, so the rules stay as they were.", ok=False)
            self._reset_stage()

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
