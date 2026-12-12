"""Per-page runtime: events -> tracker, facts -> decider, activity -> policy, nudge -> overlay, accept -> executor."""
from __future__ import annotations

import threading
import time
from dataclasses import replace
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable

from ..models import (Action, Activity, CaseFacts, Decider, Mode, Nudge, Phase, Policy, Proposal, Tracker,
                      TrackerState, UIEvent)
from .. import gaps
from ..trust import DO as RUNG_DO, OFFER as RUNG_OFFER, TrustLedger, rule_key
from .answers import answer_to_action, is_confirmation
from .desks import OUT, WORKFLOW, Desk, extract_facts, facts_from_dom, read_page, saved_result
from .executor import KEEPS_SAVED, NO_UNDO, WRITES, Result, execute, fill, restorable, snapshot, undo
from .overlay import normalise_event
from .sink import InPageOverlay, OverlaySink
from ..profile import ProfileNotFound, ProfileStore, RhythmTracker, UserProfile, timing_note
from ..profile import resume
from ..profile.habits import outcome_of, sign_off_of

TICK_MS = 250
STATUS_MS = 6000
ANSWER_CONFIDENCE = 0.95  # the person said it, but we may have misread them
NEXT_CASE_CONFIDENCE = 0.9
_TERMINAL = {"draft_reminder": "Save draft", "schedule_follow_up": "Save follow-up"}
UNDO_MS = 5000  # DESIGN.md: the undo hint stays on screen for 5 s
UNDO_HINT = "Ctrl+Z to undo (5 s)"
DECIDER_WAIT_S = 0.05  # a fast decider (the rules) answers within the same tick
DECIDER_TIMEOUT_S = 3.0  # a slow one (LLM second opinion) gets this long; then the rules answer instead
_CACHE_SIZE = 64
_SAY = {"draft_reminder": "Draft a reminder", "schedule_follow_up": "Schedule a follow-up", "route": "Route to"}
_RESET = "reset practice desk"
_REVEALS = {"check budget": "budget", "inspect vendors": "vendors"}  # purchase desk: click -> panel it opens


class _Job:
    """One decider call on a daemon thread, so a slow or hung backend never stalls the ticker (or process exit)."""

    def __init__(self, fn: Callable[..., Proposal], *args: Any):
        self.result: Proposal | None = None
        self.error: BaseException | None = None
        self.started = time.monotonic()
        self.done = threading.Event()
        threading.Thread(target=self._run, args=(fn, args), daemon=True, name="marble-decider").start()

    def _run(self, fn, args) -> None:
        try:
            self.result = fn(*args)
        except BaseException as e:  # reported on the ticker thread
            self.error = e
        finally:
            self.done.set()


def _rules_for(decider: Decider) -> Decider:
    """The deterministic fallback: the decider's own rules if it wraps some, else RuleDecider."""
    rules = getattr(decider, "rules", None)
    if rules is not None and callable(getattr(rules, "propose", None)):
        return rules
    from ..decider import RuleDecider
    return RuleDecider()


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
    from ..traces import load_by_id

    workflow, _ = load_by_id(WORKFLOW[desk])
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
                 policy: Policy | None = None, out_dir: Path = OUT, log: Callable[[str], None] = print,
                 user_id: str | None = None, store: ProfileStore | None = None, learn_seeded: bool = True,
                 timing: gaps.Timing | None = None, guardrail: gaps.Guardrail | None = None,
                 trust: TrustLedger | None = None, teach: Any = None, overlay: OverlaySink | None = None):
        if tracker is None or decider is None or policy is None:
            t, d, p = default_parts(desk)
            tracker, decider, policy = tracker or t, decider or d, policy or p
        self.page, self.desk, self.tracker, self.decider, self.policy = page, desk, tracker, decider, policy
        self.overlay: OverlaySink = overlay or InPageOverlay()  # where the state is shown (browser/sink.py)
        self._timing = timing  # a fixed override (tests); otherwise "away" is read from the person's profile: see `timing`
        self.guardrail = guardrail  # may only turn a planned action into a question (gaps.plan_gap)
        self._hidden = False  # the tab is hidden (visibilitychange)
        self._blurred = False  # the window lost focus (blur): another window or app is in front
        self._gap: dict | None = None  # the person is away / has a review card pending: see _gap_step
        self._taught: dict[str, dict] = {}  # case id -> the habit outcome recorded (final None: waiting for their own Save)
        self._save_clicked = False  # a Save click since the last tick: the field now holds what they ended with
        self._active_since: int | None = None  # when they last came back, so idle time counts from then
        self.out_dir, self.log = out_dir, log
        self.trust = trust  # trust ladder (L7): None = off, every rule offers as in policy v1
        self._pending: tuple[str, str, int] | None = None  # accepted write awaiting its clean-outcome verdict: key, case, ms
        self._act_tried: set[str] = set()  # action labels the Do rung already tried on this case (never retry a failure)
        self.typing_quiet_ms, self.max_dismissals = quiet_limits(policy)
        # Profiles lite (docs/LEARN_THE_RULE.md 5.8): user_id=None keeps the old, profile-free behaviour.
        self.store = store or ProfileStore()
        self.profile: UserProfile | None = None
        self._base_decider, self._base_config = decider, getattr(policy, "config", None)
        self._rhythm: RhythmTracker | None = None
        self.learn_seeded = learn_seeded  # False: alex/sam keep their seeded timing (recordings); new people always learn
        self._unsaved_samples = 0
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
        self._cache: OrderedDict[Any, Proposal | None] = OrderedDict()  # (facts, state) key -> proposal
        self._job: _Job | None = None
        self._job_key: Any = None
        self._undo: tuple[Action, str, dict, int] | None = None  # action, case, state before it, deadline ms
        self._revealed: set[str] = set()  # purchase panels the person opened on this case ("budget", "vendors")
        self._saved_fields: dict[str, tuple[str, dict]] = {}  # case -> (saved status, field values as saved)
        self._status: tuple[str, bool, int] | None = None  # text, ok, until_ms
        self._view: dict | None = None
        self.teach = teach  # browser/teach.py TeachController, or None: the only teach-mode hooks in this file
        if teach is not None:
            teach.bind(self)
        if user_id is not None:
            self.set_user(user_id)

    # --- profile ---------------------------------------------------------------------------------------------------
    @property
    def user_id(self) -> str:
        return self.profile.user_id if self.profile else "default"

    @property
    def timing(self) -> gaps.Timing:
        """How long "away" is, for the person on screen: their real, live thresholds from the profile store (E2's
        learned rhythm), so Alex and Sam walk off at different times. A fixed `timing=` (tests) wins."""
        if self._timing is not None:
            return self._timing
        if self.profile is not None:
            return gaps.timing_from(self.profile.thresholds())
        return gaps.Timing()

    def set_user(self, user_id: str | None) -> None:
        """Switch person: their rules (decider layer), their timing (policy config), their own counts. 'new' (or an
        unknown id) makes a blank person. Everything stays in that person's folder. Trust (L7) is keyed by user_id in the
        ledger: an accept still waiting out its 5 s window is settled for the person who made it, then the panel and the
        policy read the new person's rows."""
        self.save_profile()
        self._flush_pending()
        self._act_tried = set()
        if user_id in (None, "", "new"):
            self.profile = self.store.create_new_person()
        else:
            try:
                self.profile = self.store.load(user_id)
            except (ProfileNotFound, ValueError):
                self.profile = self.store.create_new_person()
        if self.teach is not None:
            self.teach.on_user(self.profile.user_id)  # the learned rules are per person, like everything else here
        self._rhythm = RhythmTracker(self.profile.rhythm)
        self._learning = self.learn_seeded or self.profile.user_id.startswith("person-")
        self._unsaved_samples = 0
        self._roster_cache = None
        self.decider = self.profile.decider(self._base_decider)
        self._refresh_policy()
        self.counts.update(dismissals_case=0, dismissals=0, accepts=0)  # trust is per person
        self._override, self._dismissed = None, set()
        self._drop_gap()  # a pending review card belongs to the person who walked off
        self._active_since = None
        self._view = None
        self.log(f"[profile] {self.profile.user_id}: {len(self.profile.rules)} rules, "
                 f"{self.profile.thresholds().idle_before_offer_ms} ms before an offer")

    def _refresh_policy(self) -> None:
        from ..policy import QuietPolicy
        if self.profile is not None and isinstance(self.policy, QuietPolicy):
            self.policy = QuietPolicy(self.profile.policy_config(self._base_config), trust=self.trust)
            self.typing_quiet_ms, self.max_dismissals = quiet_limits(self.policy)

    def save_profile(self) -> None:
        if self.profile is not None:
            self.store.save(self.profile)
            self._unsaved_samples = 0

    def _forget(self, kind: str, key: str) -> None:
        if self.profile is None:
            return
        if kind == "me":
            uid = self.profile.user_id
            self.store.forget_me(uid)
            self.profile = None  # nothing left to save back
            self._pending = None
            if self.trust is not None:
                self.trust.reset(uid)  # forget me includes what the ladder learned about them
            if self.teach is not None:
                self.teach.forget_everything(uid)  # ...and the rules they taught
            self.log(f"[profile] forgot {uid}: folder deleted")
            self.set_user("new")
            return
        if self.profile.forget(kind, key):
            if kind == "rhythm":
                self._rhythm = RhythmTracker(self.profile.rhythm)
            self.save_profile()
            self._refresh_policy()
            self.log(f"[profile] {self.profile.user_id} forgot {kind} {key}".rstrip())
            self._view = None

    def _roster(self) -> list[dict]:
        out = []
        for u in self.store.list_users():
            try:
                out.append({"id": u, "name": self.store.load(u).name})
            except Exception:  # a half-written or deleted folder: leave it out
                pass
        return out

    def _profile_view(self) -> dict:
        if self.profile is None:
            return {"profiles": [], "user": "", "know": []}
        if self._roster_cache is None:
            self._roster_cache = self._roster()
        return {"profiles": self._roster_cache, "user": self.profile.user_id, "know": self.profile.know()}

    # --- setup ---------------------------------------------------------------------------------------------------
    def attach(self) -> None:
        """Install the bridge + overlay. Call before page.goto."""
        self.overlay.install(self)
        if self.teach is not None:
            self.teach.install(self.page)

    def start(self) -> None:
        """After goto. Purchase and expense desks open on their case (no case button): start the tracker on it."""
        facts = extract_facts(self.page, self.desk)
        if facts is not None and self.desk != "invoice":
            self.tracker.reset(facts.case_id)
        self.tick()

    # --- loop ----------------------------------------------------------------------------------------------------
    def run(
        self, until: Callable[[], bool] | None = None, timeout_s: float | None = None,
        *, suspend: Callable[[], bool] | None = None,
    ) -> bool:
        """Pump events and tick until `until()` is true (-> True), timeout (-> False) or the page closes (-> False)."""
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        last_tick = 0.0
        while not self.page.is_closed():
            try:
                self.page.wait_for_timeout(50)  # lets binding callbacks run
                busy = self.pump(suspend=suspend)
                if suspend is not None and suspend():
                    return False
                if busy or time.monotonic() - last_tick >= TICK_MS / 1000:
                    self.tick(suspend=suspend)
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

    def pump(self, *, suspend: Callable[[], bool] | None = None) -> bool:
        busy = bool(self.inbox)
        while self.inbox and (suspend is None or not suspend()):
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
        elif kind == "undo":
            self.undo()
        elif kind == "profile":
            self.set_user(str(msg.get("user_id") or "new"))
            self.tick()
        elif kind == "forget":
            self._forget(str(msg.get("what") or ""), str(msg.get("key") or ""))
            self.tick()
        elif kind == "visibility":
            self._hidden = bool(msg.get("hidden"))
        elif kind == "focus":
            self._blurred = not bool(msg.get("focused", True))
        elif kind == "review":
            self.review(str(msg.get("choice", "")))
        elif kind == "reset_trust" and self.trust is not None:
            self.trust.reset(self.user_id)
            self._pending = None
            self.log("[trust] reset")
        elif kind == "hello":
            self._view = None  # fresh page (reload): repaint
            self._drop_gap()
            self._hidden = self._blurred = False
            self._forget_desk()  # a reload starts the desk over
            if self.teach is not None:
                self.teach.on_hello()
        elif isinstance(kind, str) and kind.startswith("teach_") and self.teach is not None:
            self.teach.handle(msg)
        elif kind == "why":
            self.log(f"[why] {'shown' if msg.get('open') else 'hidden'}: {self.nudge.reason if self.nudge else ''}")

    def feed(self, ev: UIEvent) -> None:
        self.events.append(ev)
        if self._rhythm is not None and self._learning and self._rhythm.observe(ev):
            self._unsaved_samples += 1
            if self._unsaved_samples >= 5:  # learn as they work; refresh the thresholds and persist in small batches
                self._refresh_policy()
                self.save_profile()
        if ev.type in ("type", "select"):
            self.last_key_ms = ev.t_ms
        if ev.type == "click":
            self.last_pointer_ms = ev.t_ms
            label = " ".join(ev.target.split()).casefold()
            if label == _RESET:
                self._forget_desk()
            elif label.startswith("save"):
                self._save_clicked = True
            elif self.desk == "purchase" and label in _REVEALS:
                self._revealed.add(_REVEALS[label])
        self.tracker.observe(ev)
        self._sync_case()

    def _forget_desk(self) -> None:
        """The desk was reset: every case is open again, so nothing we saw saved still is."""
        self.completed.clear()
        self._undo = None
        self._revealed = set()
        self._saved_fields.clear()
        self._taught.clear()

    def _sync_case(self) -> None:
        case = self.tracker.state.case_id
        if case != self._case:
            self._case = case
            self._save_clicked = False
            if self._gap is not None and self._gap["case"] != case:
                self._drop_gap()  # one branch per case: a different case on screen drops it
            self.counts["dismissals_case"] = 0
            self._override, self._dismissed, self._done, self._reasked = None, set(), set(), False
            self._revealed = set()
            self._act_tried = set()
            self.last_key_ms = None  # "no keystroke yet in this case"

    # --- one decision ---------------------------------------------------------------------------------------------
    def tick(self, *, suspend: Callable[[], bool] | None = None) -> None:
        if self.page.is_closed():
            return
        self._sync_case()
        now = _now_ms()
        raw = read_page(self.page)
        self.facts = facts = facts_from_dom(self.desk, raw, self._revealed)
        saved = saved_result(facts)
        unsaved = self._unsaved_edit(facts, saved, raw)
        settle = getattr(self.tracker, "settle", None)
        if callable(settle) and not unsaved:
            settle(now)  # a finished case the person only glanced at again returns to DONE
        state = self.tracker.state
        if facts is not None and saved:
            self.completed[facts.case_id] = saved
            self._learn_saved(facts, raw, unsaved)
        activity = Activity(
            now_ms=now,
            ms_since_keystroke=None if self.last_key_ms is None else now - self.last_key_ms,
            ms_since_pointer=None if self.last_pointer_ms is None else now - self.last_pointer_ms,
            focused_editable=self.editable,
            dismissals_this_case=self.counts["dismissals_case"],
            dismissals_total=self.counts["dismissals"],
            accepts_total=self.counts["accepts"],
            user_id=self.user_id,
        )
        state, review = self._gap_step(state, activity, facts, raw)
        case_done = state.phase is Phase.DONE or saved is not None
        if state.phase is Phase.PAUSED:
            proposal = None  # away: the plan lives on the review card, the real desk hears nothing
        elif case_done and unsaved:
            # Opening the next case would throw their typing away: never offer it (Tab can't discard edits).
            self._override = None
            proposal = None
        elif case_done:
            # Never offer this case's action again: it would overwrite what was saved. Only a genuinely next case.
            self._override = None
            proposal = self._next_case(raw, facts)
        else:
            proposal = self._propose(facts, state)
        self._note_rule(proposal)
        self._settle_trust(now, unsaved)
        nudge = self.policy.decide(state, activity, proposal)
        if self.profile is not None and nudge.mode in (Mode.OFFER, Mode.ASK, Mode.HINT):
            nudge = replace(nudge, reason=f"{nudge.reason}; {timing_note(self.profile.rhythm, self.profile.name)}")
        if case_done and unsaved:
            nudge = Nudge(Mode.SILENT, f"Quiet: unsaved edit in {facts.case_id}", None)
        if case_done and nudge.proposal is not None and nudge.proposal is not proposal:
            nudge = Nudge(Mode.SILENT, f"Quiet: {facts.case_id if facts else 'this case'} is done", None)
        if self._override is not None and self._gap is None:
            nudge = self._answer_nudge(state, activity)
        label =nudge.proposal.action.label if nudge.proposal and nudge.proposal.action else None
        if label and label in self._done:
            nudge = Nudge(Mode.SILENT, f"Already done on this case: {label}", nudge.proposal)
        elif label and label in self._dismissed and nudge.mode in (Mode.OFFER, Mode.HINT):
            nudge = Nudge(Mode.SILENT, f"You dismissed '{label}', so I'll wait for your next step", nudge.proposal)
        nudge = self._check_undo_path(nudge)
        if review is not None:
            nudge = review
        self.nudge = nudge
        if self._status and now > self._status[2]:
            self._status = None
        if self._undo and now > self._undo[3]:
            self._undo = None
            if self._status and UNDO_HINT in self._status[0]:
                self._status = None  # never advertise an undo that no longer works
        self._push(nudge)
        if self.teach is not None:
            self.teach.on_tick(facts, saved, nudge)
        if nudge.mode is Mode.ACT and nudge.proposal and nudge.proposal.action and facts is not None \
                and nudge.proposal.action.label not in self._act_tried \
                and (suspend is None or not suspend()):
            self._act_tried.add(nudge.proposal.action.label)
            self.execute(nudge.proposal.action, facts.case_id, rule=self._key(nudge.proposal))
        self.overlay.sync(self)

    # --- trust ladder (L7) -----------------------------------------------------------------------------------------
    def _key(self, proposal: Proposal | None) -> str | None:
        if self.trust is None or proposal is None or proposal.action is None or proposal.action.kind == "open_case":
            return None
        return rule_key(proposal, self.facts.workflow_id if self.facts else WORKFLOW[self.desk])

    def _note_rule(self, proposal: Proposal | None) -> None:
        """Tell the ledger what this rule is. A purchase route can't be undone on the desk, so that rule never reaches Do
        ("nothing reaches Do without an undo path"); the ledger caps it at Offer."""
        key = self._key(proposal)
        if key is None:
            return
        a = proposal.action
        say = None if proposal.rule_id else " ".join(p for p in (_SAY.get(a.kind), a.params.get("queue")) if p) or None
        demos = None
        if proposal.rule_id and self.teach is not None:  # a learned rule: its text and its evidence (L3)
            demos, say = self.teach.describe(proposal.rule_id)
        self.trust.configure(self.user_id, key, never_auto=True if (self.desk == "purchase" and a.kind == "route") else None,
                             say=say, demos=demos)

    def _check_undo_path(self, nudge: Nudge) -> Nudge:
        """The Do rung only acts where Ctrl+Z can truly put the case back; otherwise the rule just offers."""
        if nudge.mode is not Mode.ACT or nudge.proposal is None or nudge.proposal.action is None:
            return nudge
        action = nudge.proposal.action
        try:
            prior = snapshot(self.page, self.desk)
        except Exception:
            prior = None
        if restorable(self.desk, action, prior):
            return nudge
        return Nudge(Mode.OFFER, f"Offering: {action.label}. This rule has earned Do, but there is no undo path on this "
                                 "case, so I'm asking first", nudge.proposal)

    def _outcome(self, key: str | None, outcome: str, case_id: str, verified: bool = True) -> None:
        if self.trust is not None and key is not None:
            s = self.trust.record(self.user_id, key, outcome, case_id, verified)
            self.log(f"[trust] {key}: {outcome} -> {s.rung_name} ({s.progress(self.trust.promote_streak)})")

    def _settle_trust(self, now: int, unsaved: bool) -> None:
        """An accepted write counts as clean only once the undo window has passed untouched and unedited."""
        p = self._pending
        if p is None:
            return
        key, case, deadline = p
        if unsaved and self.facts is not None and self.facts.case_id == case:
            self._pending = None
            self._outcome(key, "edit", case)
        elif now >= deadline:
            self._pending = None
            self._outcome(key, "accept", case)

    def _unsaved_edit(self, facts: CaseFacts | None, saved: str | None, raw: dict) -> bool:
        """True if a saved invoice case's draft/date field now differs from what was there when it was saved."""
        if self.desk != "invoice" or facts is None or not saved or not isinstance(raw.get("fields"), dict):
            return False
        values = {k: raw["fields"].get(k) or "" for k in ("body", "date")}
        seen = self._saved_fields.get(facts.case_id)
        if seen is None or seen[0] != saved:  # newly saved (or opened already saved): this is the saved value
            self._saved_fields[facts.case_id] = (saved, values)
            return False
        return values != seen[1]

    # --- fill in the gaps (docs/LEARN_THE_RULE.md 5.8 section 6, simple form) -----------------------------------------------
    @property
    def _away_signal(self) -> bool:
        """The tab is hidden or the window lost focus: the person is looking at something else."""
        return self._hidden or self._blurred

    def _drop_gap(self) -> None:
        """Forget the pending review: close its hidden branch page and let the tracker leave PAUSED."""
        g, self._gap = self._gap, None
        if g is not None and g.get("branch") is not None:
            g["branch"].close()
        leave = getattr(self.tracker, "resume", None)
        if callable(leave):
            leave()

    def _guard(self, raw: dict) -> gaps.Guardrail:
        """The configured guardrail, plus: never plan over what the person already typed into the field."""
        fields = raw.get("fields") or {}

        def guard(facts: CaseFacts, action: Action) -> str | None:
            if self.guardrail is not None and (why := self.guardrail(facts, action)):
                return why
            box = {"draft_reminder": "body", "schedule_follow_up": "date"}.get(action.kind)
            if self.desk == "invoice" and box and str(fields.get(box) or "").strip():
                return f"You had already started the {'draft' if box == 'body' else 'date'} on this case."
            return None

        return guard

    def _gap_step(self, state: TrackerState, a: Activity, facts: CaseFacts | None,
                  raw: dict) -> tuple[TrackerState, Nudge | None]:
        """Detect a walk-off (the tracker marks the case PAUSED), carry on a hidden branch copy of the case with the
        person's own rules and habits (profile/resume.py), and on return show the REVIEW card. Returns the state the
        policy should see (PAUSED while a plan is pending: the real desk hears nothing) and the REVIEW nudge, if one
        is due. The real desk is written only in review()."""
        g = self._gap
        if g is None:
            if facts is None:
                return state, None
            pre = replace(state, history=list(state.history))
            away = getattr(self.tracker, "away", None)
            reason = (away(a, self._away_signal, self.timing, self._active_since) if callable(away)
                      else gaps.walked_off(state, a, self._away_signal, self.timing, self._active_since))
            if reason is None:
                return state, None
            g = self._gap = {"reason": reason, "case": facts.case_id, "since": a.now_ms, "pre": pre,
                             "by_tab": self._away_signal, "card": None, "returned": False, "branch": None}
            self.log(f"[gaps] {facts.case_id}: {reason}; carrying on a hidden copy, the desk is not touched")
        paused = replace(state, phase=Phase.PAUSED)
        if g["card"] is None and facts is not None:
            proposal = self._propose(facts, g["pre"])
            if proposal is not None or self._job is None:  # else the decider is still thinking: plan next tick
                before = dict(raw.get("fields") or {}) if self.desk == "invoice" else {
                    "receipt": facts.fields.get("receipt", "")}
                guard = self._guard(raw)
                try:
                    g["card"], g["branch"] = resume.build_branch(
                        self.page, self.desk, facts, list(self.events), proposal,
                        self.profile.habits() if self.profile else None, before,
                        revealed=frozenset(self._revealed), guardrail=guard, away=g["reason"])
                except Exception as e:  # no branch page: plan without one, still never touching the desk
                    self.log(f"[gaps] no branch for {facts.case_id}: {type(e).__name__}: {str(e).splitlines()[0]}")
                    g["card"] = gaps.plan_gap(facts, proposal, before, guardrail=guard, away=g["reason"])
                if g["branch"] is not None:
                    self.log(f"[gaps] {facts.case_id}: branch replayed {len(g['branch'].replayed)} step(s), "
                             f"{len(g['branch'].commits)} commit(s), receipt {g['branch'].receipt or 'none'!r}"
                             f"{'' if g['card'].kind == 'ready' else '; draft: ' + (g['card'].question or '')}")
        if not g["returned"]:
            newest = max(self.last_key_ms or 0, self.last_pointer_ms or 0)
            if (not self._away_signal) and (g["by_tab"] or newest > g["since"]):
                g["returned"], self._active_since = True, a.now_ms
        card = g["card"]
        if not g["returned"] or card is None:
            return paused, None
        if a.focused_editable or (a.ms_since_keystroke is not None and a.ms_since_keystroke < self.timing.typing_quiet_ms):
            return paused, Nudge(Mode.SILENT, "Quiet: you're typing; the review card will wait", card.proposal)
        return paused, Nudge(Mode.REVIEW, f"Reviewing: {g['reason']}, so I carried on {card.case_id} on a hidden copy "
                                          "and changed nothing on the desk", card.proposal)

    def review(self, choice: str) -> Result | None:
        """The person's answer to the review card. Merge: the normal accept path on the real desk, receipt checked
        against the branch's. Check out: fill the fields, stop before Save. Close: nothing. Each feeds the trust ledger
        and the person's habits (docs/LEARN_THE_RULE.md 5.8 section 6, "Learning from the review")."""
        g = self._gap
        card = g["card"] if g else None
        if g is None or card is None or not g["returned"] or choice not in card.buttons:
            return None
        self._drop_gap()
        self._active_since = _now_ms()
        case, result = card.case_id, None
        key = self._key(card.proposal) if card.kind == "ready" else None
        if key is not None:
            self._note_rule(card.proposal)
        if choice == "merge":
            self.counts["accepts"] += 1
            result = self.execute(card.action, case, rule=key)  # executes, verifies on screen, arms the 5 s undo
            if result.ok:
                if card.receipt and result.message != card.receipt:
                    self.log(f"[gaps] {case}: desk receipt {result.message!r} differs from the branch's {card.receipt!r}")
                pass  # execute() already told the profile what this verified, completed case taught (habits)
        elif choice == "checkout":
            result = fill(self.page, self.desk, card.action, case)
            self.log(f"[gaps] {case}: check out -> {'OK' if result.ok else 'FAILED'}: {result.message}")
            self._flash(result.message if result.ok else f"Not done: {result.message}", ok=result.ok)
            if result.ok:
                self._outcome(key, "edit", case)  # taking the draft over counts as an edit: one rung down
                self._arm_checkout(case, card)  # what they save themselves becomes the habit outcome
        else:
            self.log(f"[gaps] {case}: closed; desk unchanged")
            self._flash("Closed: the desk is exactly as you left it")
            self._outcome(key, "dismiss", case)  # a dismissal for the rule the plan used
        self.tick()
        return result

    # --- habits (profile/habits.py): outcomes of completed, verified cases go to UserProfile.record_outcome -------------
    def _team_default(self, case_id: str) -> Action | None:
        team = getattr(self.decider, "team_defaults", {}).get(case_id)
        return team.action if team is not None else None

    def _teach(self, case_id: str, action: Action | None, rule_id: str | None, team: Action | None, what: str) -> bool:
        """Record what a completed case ended with. A follow-up date picked by one of the person's own exact-date rules
        says nothing about their shift from the team default, so it is not a habit signal."""
        if self.profile is None or action is None:
            return False
        if action.kind == "schedule_follow_up" and (rule_id or "").startswith("personal:"):
            return False
        o = outcome_of(case_id, action, team)
        if o is None:
            return False
        self._taught[case_id] = {"kind": action.kind, "final": o.final, "team": team, "rule": rule_id}
        self.profile.record_outcome(o)
        self.log(f"[habits] {self.profile.user_id}: {case_id} {what} {o.final!r}")
        self.save_profile()
        self._view = None  # the "what you know about me" panel may change
        return True

    def _arm_checkout(self, case: str, card) -> None:
        """Check out stops before Save: the person's own Save is the signal, not the plan."""
        self._taught[case] = {"kind": card.action.kind, "final": None, "team": self._team_default(case),
                              "rule": card.proposal.rule_id if card.proposal else None}

    def _unteach(self, case_id: str) -> None:
        """An accepted action that was taken back (Ctrl+Z) teaches nothing."""
        t = self._taught.pop(case_id, None)
        if t is not None and self.profile is not None:
            self.profile.outcomes = [o for o in self.profile.outcomes if (o.case_id, o.kind) != (case_id, t["kind"])]
            self.save_profile()
            self._view = None

    def _learn_saved(self, facts: CaseFacts, raw: dict, unsaved: bool) -> None:
        """After Check out, or after editing an accepted action: what is in the field once the person saved it is what
        they ended with (their edit wins over the plan)."""
        t = self._taught.get(facts.case_id)
        clicked, self._save_clicked = self._save_clicked, False
        if t is None or (unsaved and not clicked):
            return
        box = "body" if t["kind"] == "draft_reminder" else "date"
        value = str((raw.get("fields") or {}).get(box) or "")
        if not value or (t["final"] is not None and (sign_off_of(value) if box == "body" else value) == t["final"]):
            return
        self._teach(facts.case_id, Action(t["kind"], {box: value}, "saved by the person"), t["rule"], t["team"],
                    "edited to" if t["final"] is not None else "saved as")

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
        """The decider's proposal for these facts + state, computed off the ticker and cached.

        A new key starts a background call and waits DECIDER_WAIT_S for it (the rules finish well inside that). If it
        isn't back, the case gets no proposal yet (the policy stays quiet) and later ticks pick it up; after
        DECIDER_TIMEOUT_S the rules answer instead, so a slow LLM can delay a suggestion but never stall the page.
        """
        if facts is None:
            return None
        key = (facts.case_id, repr(sorted(facts.fields.items())), facts.today, state.phase, state.node_id,
               self.user_id, tuple(r.id for r in self.profile.rules) if self.profile else (),
               tuple((h.id, h.value) for h in self.profile.habits()) if self.profile else ())
        self._proposal_key = key
        if key in self._cache:
            self._cache.move_to_end(key)
            self._proposal = self._cache[key]
            return self._proposal
        if self._job is None or self._job_key != key:
            snap = replace(state, history=list(state.history))  # the thread gets its own copy, never the live state
            self._job, self._job_key = _Job(self.decider.propose, facts, snap), key  # an older job is abandoned
            self._job.done.wait(DECIDER_WAIT_S)
        job = self._job
        if job.done.is_set():
            proposal = job.result
            if job.error is not None:  # a decider failure must never break the page
                self.log(f"[decider] {type(job.error).__name__}: {job.error}")
                proposal = None
        elif time.monotonic() - job.started > DECIDER_TIMEOUT_S:
            self.log(f"[decider] no answer in {DECIDER_TIMEOUT_S:.0f} s; using the rules for {facts.case_id}")
            try:
                proposal = _rules_for(self.decider).propose(facts, state)
            except Exception as e:
                self.log(f"[decider] rules: {type(e).__name__}: {e}")
                proposal = None
        else:
            self._proposal = None
            return None  # still thinking: nothing to say yet
        self._job = self._job_key = None
        self._cache[key] = proposal
        while len(self._cache) > _CACHE_SIZE:
            self._cache.popitem(last=False)
        self._proposal = proposal
        return proposal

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
            "undo": self._undo is not None,
            "card": self._gap["card"].view() if nudge.mode is Mode.REVIEW and self._gap and self._gap["card"] else None,
            **self._profile_view(),
            "trust": self._trust_rows(),
        }
        if view != self._view:
            self._view = view
            self.overlay.render(self, view)

    def _trust_rows(self) -> list[dict]:
        if self.trust is None:
            return []
        rows = []
        for s in sorted(self.trust.standings(self.user_id), key=lambda x: x.key):
            recent = " ".join({"accept": "+", "dismiss": "x", "edit": "~", "undo": "<", "unverified": "?"}.get(h["outcome"], "")
                              for h in s.history[-5:])
            rows.append({"say": s.say or s.key, "badge": s.rung_name, "progress": s.progress(self.trust.promote_streak),
                         "recent": recent})
        return rows

    def _flash(self, text: str, ok: bool = True, ms: int = STATUS_MS) -> None:
        self._status = (text, ok, _now_ms() + ms)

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
        self.execute(n.proposal.action, self.facts.case_id,
                     rule=None if self._override is not None else self._key(n.proposal))

    def execute(self, action: Action, case_id: str, rule: str | None = None) -> Result:
        self._flash(f"Working: {action.label}…")
        self._push(self.nudge or Nudge(Mode.SILENT, "working"))
        prior = None
        if action.kind in WRITES:
            try:
                prior = snapshot(self.page, self.desk)
            except Exception as e:
                self.log(f"[undo] couldn't read the state before {action.label}: {e}")
        result = execute(self.page, self.desk, action, case_id)
        self.results.append((action, result))
        self.log(f"[exec] {case_id}: {action.label} -> {'OK' if result.ok else 'FAILED'}: {result.message}")
        if result.ok and action.kind == "open_case":
            self._flash(f"Done · verified: {result.message}")
            # The agent opened the case for the person: the tracker must know which case is on screen.
            self.tracker.observe(UIEvent(t_ms=_now_ms(), type="click", target=action.params["target"]))
            self._sync_case()
        elif result.ok:
            self._done.add(action.label)
            offered = self.nudge.proposal if self.nudge is not None else None
            if offered is not None and offered.action == action:  # an accepted offer (or a Merge), not a typed answer
                self._teach(case_id, action, offered.rule_id, self._team_default(case_id), "ended with")
            # Arm Ctrl+Z only when undo can truly restore the prior state (a valid snapshot of a saved result).
            if restorable(self.desk, action, prior):
                self._undo = (action, case_id, prior, _now_ms() + UNDO_MS)
                self._flash(f"Done · verified: {result.message} · {UNDO_HINT}", ms=UNDO_MS)
            else:  # be honest instead of advertising an undo that can't happen
                self._undo = None
                note = KEEPS_SAVED if self.desk == "invoice" else NO_UNDO[self.desk]
                self._flash(f"Done · verified: {result.message} · {note}", ms=UNDO_MS)
            self._override = None
            # Tell the tracker the case's terminal step happened (an observation, not the person's click).
            target = _TERMINAL.get(action.kind) or action.params.get("queue", "Read receipt")
            self.tracker.observe(UIEvent(t_ms=_now_ms(), type="observe", target=target))
            self._screenshot(f"{self.desk}-{case_id}-done.png")
        else:
            self._flash(f"Not done: {result.message}", ok=False)
        if rule is not None and action.kind != "open_case":
            self._flush_pending()
            if not result.ok:
                self._outcome(rule, "accept", case_id, verified=False)  # the receipt never showed: counts for nothing
            elif self._undo is not None:
                self._pending = (rule, case_id, self._undo[3])  # clean only if the 5 s window passes untouched
            else:
                self._outcome(rule, "accept", case_id)  # no undo path was offered: nothing left to wait for
        self.tick()
        return result

    def _flush_pending(self) -> None:
        if self._pending is not None:
            key, case, _ = self._pending
            self._pending = None
            self._outcome(key, "accept", case)

    def undo(self) -> Result | None:
        """Ctrl+Z within UNDO_MS of an executed action: restore what was there before, where the desk allows it."""
        u = self._undo
        if u is None or _now_ms() > u[3]:
            self._undo = None
            return None
        action, case_id, prior, _ = u
        self._undo = None
        self._flash(f"Undoing: {action.label}…")
        self._push(self.nudge or Nudge(Mode.SILENT, "undoing"))
        result = undo(self.page, self.desk, action, case_id, prior)
        self.log(f"[undo] {case_id}: {action.label} -> {'OK' if result.ok else 'FAILED'}: {result.message}")
        if self._pending is not None and self._pending[1] == case_id:
            self._outcome(self._pending[0], "undo", case_id)  # taken back inside the window: not a clean outcome
            self._pending = None
        if result.ok:
            self._unteach(case_id)
            self._done.discard(action.label)
            self._dismissed.add(action.label)  # they just took it back: don't offer it straight away again
            self._flash(f"Undone: {result.message}")
        else:
            self._flash(f"Not undone: {result.message}", ok=False)
        self.tick()
        return result

    def dismiss(self) -> None:
        if self.nudge is not None and self.nudge.mode is Mode.REVIEW:
            self.review("close")  # Esc on the review card is Close
            return
        self.counts["dismissals_case"] += 1
        self.counts["dismissals"] += 1
        n = self.nudge
        if self._override is None and n is not None and n.mode in (Mode.OFFER, Mode.ASK):
            self._outcome(self._key(n.proposal), "dismiss", self.facts.case_id if self.facts else "")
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
        n = self.nudge
        if is_confirmation(text) and self._override is None and n is not None and n.mode is Mode.ASK \
                and n.proposal is not None and n.proposal.action is not None:
            # "Yes" to a rung-0 question about a concrete action: the person approved it, so carry it out (and count it).
            self.log(f"[answer] {case}: {text!r} -> yes to '{n.proposal.action.label}'")
            self.counts["accepts"] += 1
            self.execute(n.proposal.action, case, rule=self._key(n.proposal))
            return
        action = answer_to_action(text, self.facts, self._proposal)
        if action is None and not self._reasked:  # none or several readings: ask once more, never guess
            self._reasked = True
            q = "Sorry, I couldn't tell which one action you meant. " + {
                "purchase": "Purchasing, Vendor review or Budget review?",
                "expense": "Approve, Return to employee or Manager review?",
            }.get(self.desk, "Draft a reminder, or a follow-up date (a weekday, from today on)?")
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
