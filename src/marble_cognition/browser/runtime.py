"""Per-page runtime: events -> tracker, facts -> decider, activity -> policy, nudge -> overlay, accept -> executor."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from ..models import (Action, Activity, CaseFacts, Decider, Mode, Nudge, Phase, Policy, Proposal, Tracker,
                      TrackerState, UIEvent)
from .answers import answer_to_action
from .desks import OUT, WORKFLOW, Desk, extract_facts, facts_from_dom, read_page, saved_result
from .executor import Result, execute
from .overlay import install, normalise_event, render

TICK_MS = 250
STATUS_MS = 6000
ANSWER_CONFIDENCE = 0.95  # the person said it, but we may have misread them
NEXT_CASE_CONFIDENCE = 0.9
_TERMINAL = {"draft_reminder": "Save draft", "schedule_follow_up": "Save follow-up"}


def default_parts(desk: Desk) -> tuple[Tracker, Decider, Policy]:
    """The real tracker/decider/policy, imported lazily so this module loads without them."""
    try:
        from ..decider import make_decider
        from ..policy import QuietPolicy
        from ..tracker import WorkflowTracker
    except ImportError as e:
        raise RuntimeError(
            f"marble-demo needs marble_cognition.tracker, .decider and .policy ({e}). "
            "Those lanes may not have landed yet."
        ) from e
    from ..traces import load_all

    workflow, _ = load_all()[WORKFLOW[desk]]
    return WorkflowTracker(workflow), make_decider(), QuietPolicy()


def quiet_limits(policy: Policy) -> tuple[int, int]:
    """(typing_quiet_ms, max_dismissals_per_case): the policy's own numbers, so answer offers obey the same rules."""
    config = getattr(policy, "config", None)
    if config is not None:
        return config.typing_quiet_ms, config.max_dismissals_per_case
    try:
        from ..policy import MAX_DISMISSALS_PER_CASE, TYPING_QUIET_MS
    except ImportError:
        return 2500, 2
    return TYPING_QUIET_MS, MAX_DISMISSALS_PER_CASE


def _now_ms() -> int:
    return int(time.time() * 1000)  # same epoch as the page's Date.now()


class DeskRuntime:
    def __init__(self, page, desk: Desk, tracker: Tracker | None = None, decider: Decider | None = None,
                 policy: Policy | None = None, out_dir: Path = OUT, log: Callable[[str], None] = print):
        if tracker is None or decider is None or policy is None:
            t, d, p = default_parts(desk)
            tracker, decider, policy = tracker or t, decider or d, policy or p
        self.page, self.desk, self.tracker, self.decider, self.policy = page, desk, tracker, decider, policy
        self.out_dir, self.log = out_dir, log
        self.typing_quiet_ms, self.max_dismissals = quiet_limits(policy)
        self.inbox: list[dict] = []
        self.events: list[UIEvent] = []  # the person's events, as seen
        self.results: list[tuple[Action, Result]] = []
        self.counts = {"dismissals_case": 0, "dismissals": 0, "accepts": 0}
        self.last_key_ms: int | None = None
        self.last_pointer_ms: int | None = None
        self.editable = False
        self.facts: CaseFacts | None = None
        self.nudge: Nudge | None = None
        self.completed: dict[str, str] = {}  # case id -> saved result seen on screen
        self._case: str | None = None
        self._reasked = False  # asked again after an unusable answer, this case
        self._override: Nudge | None = None  # an offer (or silence) from the person's answer; this case only
        self._dismissed: set[str] = set()  # action labels dismissed on this case
        self._done: set[str] = set()  # action labels already carried out on this case
        self._proposal: Proposal | None = None
        self._proposal_key: Any = None
        self._status: tuple[str, bool, int] | None = None  # text, ok, until_ms
        self._view: dict | None = None

    # --- setup ---------------------------------------------------------------------------------------------------
    def attach(self) -> None:
        """Install the bridge + overlay. Call before page.goto."""
        install(self.page, self.inbox.append)

    def start(self) -> None:
        """After goto. The purchase desk opens on its case (no case button), so start the tracker on it."""
        facts = extract_facts(self.page, self.desk)
        if facts is not None and self.desk == "purchase":
            self.tracker.reset(facts.case_id)
        self.tick()

    # --- loop ----------------------------------------------------------------------------------------------------
    def run(self, until: Callable[[], bool] | None = None, timeout_s: float | None = None) -> bool:
        """Pump events and tick until `until()` is true (-> True), timeout (-> False) or the page closes (-> False)."""
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        last_tick = 0.0
        while not self.page.is_closed():
            try:
                self.page.wait_for_timeout(50)  # lets binding callbacks run
                busy = self.pump()
                if busy or time.monotonic() - last_tick >= TICK_MS / 1000:
                    self.tick()
                    last_tick = time.monotonic()
            except Exception:
                if self.page.is_closed():
                    break
                raise
            if until is not None and until():
                return True
            if deadline is not None and time.monotonic() > deadline:
                return False
        return False

    def pump(self) -> bool:
        busy = bool(self.inbox)
        while self.inbox:
            self.handle(self.inbox.pop(0))
        return busy

    def handle(self, msg: dict) -> None:
        kind = msg.get("kind") if isinstance(msg, dict) else None
        if kind == "event":
            if (ev := normalise_event(msg.get("event"))) is not None:
                self.feed(ev)
        elif kind == "activity":
            self.last_key_ms = msg.get("last_key_ms") or self.last_key_ms
            self.last_pointer_ms = msg.get("last_pointer_ms") or self.last_pointer_ms
            self.editable = bool(msg.get("editable"))
        elif kind == "accept":
            self.accept()
        elif kind == "dismiss":
            self.dismiss()
        elif kind == "answer":
            self.answer(str(msg.get("text", "")))
        elif kind == "hello":
            self._view = None  # fresh page (reload): repaint
        elif kind == "why":
            self.log(f"[why] {'shown' if msg.get('open') else 'hidden'}: {self.nudge.reason if self.nudge else ''}")

    def feed(self, ev: UIEvent) -> None:
        self.events.append(ev)
        if ev.type in ("type", "select"):
            self.last_key_ms = ev.t_ms
        if ev.type == "click":
            self.last_pointer_ms = ev.t_ms
        self.tracker.observe(ev)
        self._sync_case()

    def _sync_case(self) -> None:
        case = self.tracker.state.case_id
        if case != self._case:
            self._case = case
            self.counts["dismissals_case"] = 0
            self._override, self._dismissed, self._done, self._reasked = None, set(), set(), False
            self.last_key_ms = None  # "no keystroke yet in this case"

    # --- one decision ---------------------------------------------------------------------------------------------
    def tick(self) -> None:
        if self.page.is_closed():
            return
        self._sync_case()
        now = _now_ms()
        raw = read_page(self.page)
        self.facts = facts = facts_from_dom(self.desk, raw)
        state = self.tracker.state
        saved = saved_result(facts)
        if facts is not None and saved:
            self.completed[facts.case_id] = saved
        case_done = state.phase is Phase.DONE or saved is not None
        if case_done:
            # Never offer this case's action again: it would overwrite what was saved. Only a genuinely next case.
            self._override = None
            proposal = self._next_case(raw, facts)
        else:
            proposal = self._propose(facts, state)
        activity = Activity(
            now_ms=now,
            ms_since_keystroke=None if self.last_key_ms is None else now - self.last_key_ms,
            ms_since_pointer=None if self.last_pointer_ms is None else now - self.last_pointer_ms,
            focused_editable=self.editable,
            dismissals_this_case=self.counts["dismissals_case"],
            dismissals_total=self.counts["dismissals"],
            accepts_total=self.counts["accepts"],
        )
        nudge = self.policy.decide(state, activity, proposal)
        if case_done and nudge.proposal is not None and nudge.proposal is not proposal:
            nudge = Nudge(Mode.SILENT, f"Quiet: {facts.case_id if facts else 'this case'} is done", None)
        if self._override is not None:
            nudge = self._answer_nudge(state, activity)
        label = nudge.proposal.action.label if nudge.proposal and nudge.proposal.action else None
        if label and label in self._done:
            nudge = Nudge(Mode.SILENT, f"Already done on this case: {label}", nudge.proposal)
        elif label and label in self._dismissed and nudge.mode in (Mode.OFFER, Mode.HINT):
            nudge = Nudge(Mode.SILENT, f"You dismissed '{label}', so I'll wait for your next step", nudge.proposal)
        self.nudge = nudge
        if self._status and now > self._status[2]:
            self._status = None
        self._push(nudge)

    def _answer_nudge(self, state: TrackerState, a: Activity) -> Nudge:
        """The person's answer, held to the same quiet rules the policy applies."""
        o = self._override
        if o.mode is Mode.SILENT:
            return o
        if a.dismissals_this_case >= self.max_dismissals:
            return Nudge(Mode.SILENT, f"Quiet: you dismissed {a.dismissals_this_case} suggestions on this case")
        if state.phase is Phase.ACTING:
            return Nudge(Mode.SILENT, "Quiet: you're carrying out a step yourself; your answer will wait", o.proposal)
        if a.focused_editable or (a.ms_since_keystroke is not None and a.ms_since_keystroke < self.typing_quiet_ms):
            return Nudge(Mode.SILENT, "Quiet: you're typing; your answer will wait", o.proposal)
        return o

    def _propose(self, facts: CaseFacts | None, state) -> Proposal | None:
        if facts is None:
            return None
        key = (facts.case_id, repr(sorted(facts.fields.items())), state.phase, state.node_id)
        if key != self._proposal_key:
            self._proposal_key = key
            try:
                self._proposal = self.decider.propose(facts, state)
            except Exception as e:  # a decider failure must never break the page
                self.log(f"[decider] {type(e).__name__}: {e}")
                self._proposal = None
        return self._proposal

    def _next_case(self, raw: dict, facts: CaseFacts | None) -> Proposal | None:
        """'Next: INV-118 · Alder Studio' for the next open invoice in the queue, or None."""
        if facts is None or self.desk != "invoice":
            return None
        queue = [" ".join(t.split()) for t in raw.get("queue") or []]
        ids = [t.split(" · ", 1)[0] for t in queue]
        here = ids.index(facts.case_id) if facts.case_id in ids else -1
        for i in range(1, len(queue) + 1):
            j = (here + i) % len(queue)
            if ids[j] != facts.case_id and ids[j] not in self.completed:
                saved = self.completed.get(facts.case_id, "done")
                action = Action("open_case", {"case": ids[j], "target": queue[j]}, f"Next: {queue[j]}")
                return Proposal(action, NEXT_CASE_CONFIDENCE, f"{facts.case_id} is saved ({saved}); {ids[j]} is still open",
                                (f"{facts.case_id}: {saved}",))
        return None

    def _push(self, nudge: Nudge) -> None:
        p = nudge.proposal
        action = p.action if p else None
        view = {
            "mode": nudge.mode.value,
            "label": action.label if action else "",
            "verb": "open" if action and action.kind == "open_case" else "accept",
            "question": (p.question if p and p.question else "") or "Which way should this case go?",
            "reason": nudge.reason,
            "status": self._status[0] if self._status else "",
            "ok": self._status[1] if self._status else True,
        }
        if view != self._view:
            self._view = view
            render(self.page, view)

    def _flash(self, text: str, ok: bool = True) -> None:
        self._status = (text, ok, _now_ms() + STATUS_MS)

    # --- the person's responses ------------------------------------------------------------------------------------
    @property
    def mode(self) -> str | None:
        return self.nudge.mode.value if self.nudge else None

    def accept(self) -> None:
        n = self.nudge
        if n is None or n.mode is not Mode.OFFER or n.proposal is None or n.proposal.action is None:
            return
        if self.facts is None:
            return
        self.counts["accepts"] += 1
        self.execute(n.proposal.action, self.facts.case_id)

    def execute(self, action: Action, case_id: str) -> Result:
        self._flash(f"Working: {action.label}…")
        self._push(self.nudge or Nudge(Mode.SILENT, "working"))
        result = execute(self.page, self.desk, action, case_id)
        self.results.append((action, result))
        self.log(f"[exec] {case_id}: {action.label} -> {'OK' if result.ok else 'FAILED'}: {result.message}")
        if result.ok and action.kind == "open_case":
            self._flash(f"Done · verified: {result.message}")
            # The agent opened the case for the person: the tracker must know which case is on screen.
            self.tracker.observe(UIEvent(t_ms=_now_ms(), type="click", target=action.params["target"]))
            self._sync_case()
        elif result.ok:
            self._flash(f"Done · verified: {result.message}")
            self._done.add(action.label)
            self._override = None
            # Tell the tracker the case's terminal step happened (an observation, not the person's click).
            target = _TERMINAL.get(action.kind) or action.params.get("queue", "Read receipt")
            self.tracker.observe(UIEvent(t_ms=_now_ms(), type="observe", target=target))
            self._screenshot(f"{self.desk}-{case_id}-done.png")
        else:
            self._flash(f"Not done: {result.message}", ok=False)
        self.tick()
        return result

    def dismiss(self) -> None:
        self.counts["dismissals_case"] += 1
        self.counts["dismissals"] += 1
        n = self.nudge
        if self._override is not None and self._override.mode is Mode.OFFER:
            self._dismissed.add(self._override.proposal.action.label)  # Esc on the answer's offer: drop it
            self._override = None
        elif n and n.mode is Mode.ASK:
            self._override = Nudge(Mode.SILENT, "You skipped the question, so I'll stay out of this case")
        elif n and n.proposal and n.proposal.action:
            self._dismissed.add(n.proposal.action.label)
        self.tick()

    def answer(self, text: str) -> None:
        if self.facts is None or not text.strip():
            return
        case = self.facts.case_id
        action = answer_to_action(text, self.facts, self._proposal)
        if action is None and not self._reasked:  # none or several readings: ask once more, never guess
            self._reasked = True
            q = "Sorry, I couldn't tell which one action you meant. " + (
                "Purchasing, Vendor review or Budget review?" if self.desk == "purchase"
                else "Draft a reminder, or a follow-up date (a weekday, from today on)?")
            self._override = Nudge(Mode.ASK, f"Your answer '{text}' didn't name exactly one usable action",
                                   Proposal(None, 0.0, "ambiguous answer", question=q))
        elif action is None:
            self._override = Nudge(Mode.SILENT, f"You said '{text}': I couldn't turn that into one action for "
                                                f"{case}, so I'll stay quiet")
        else:
            reason = f"You said '{text}' (applies to {case} only)"
            self._override = Nudge(Mode.OFFER, reason, Proposal(action, ANSWER_CONFIDENCE, reason, (f"operator: {text}",)))
        self.log(f"[answer] {case}: {text!r} -> {action.label if action else 'stay quiet'}")
        self.tick()

    def _screenshot(self, name: str) -> None:
        try:
            self.out_dir.mkdir(parents=True, exist_ok=True)
            self.page.screenshot(path=str(self.out_dir / name))
        except Exception as e:
            self.log(f"[screenshot] {e}")
