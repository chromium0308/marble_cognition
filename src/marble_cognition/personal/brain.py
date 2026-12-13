"""The `marble` loop's decisions: wait for a pause, ask the learner, show the right window, act, remember the answer.

Everything it touches is passed in (episode store, learner, window, trust ledger, `perform`, clock), so it runs in
tests with fakes. Threads: `on_action` comes from the window's thread and only appends to a queue; the rest runs on
the agent's asyncio loop.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit

from ..trust import TrustLedger
from . import act, handoff, population, view
from . import ladder as llm_ladder
from .capture import host_port, origin_of
from .contracts import Episode, LearnedRoutine, PageEvent, Step, Suggestion, Target

USER = "me"
DEFAULT_PAUSE_S = 4.0
RELEARN_EVERY_S = 180.0
RELEARN_MIN_GAP_S = 10.0
HINT_S = 6.0
NOTHING_FITS = "Nothing I've learned fits here yet."
LLM_PREFIX = "llm_"  # Option+L's LLM tier (d): a one-click pull request proposed by a light model via Leash
EPISODE_GAP_S = 90.0
MUTE_GRACE_S = 1.5  # late reports of Marble's own clicks and navigations
NAME_PER_RELEARN = 8  # LLM ladder: at most this many new routines or branches named per relearn (one call each)
MAIN_VERSION = 2  # main.json's format: {"version": 2, "main": [{who, id, text, tokens, at}]}; text is value-free
MAIN_MAX = 50  # "main" keeps the last 50 entries: what the person did and the pull requests they merged
_ARM = "window.__marbleUndoArmed = {}"


def pause_after(episodes) -> float:
    """How long a silence means "they paused", from the person's own rhythm inside their episodes."""
    gaps = sorted(b.ts - a.ts for ep in episodes for a, b in zip(ep.events, ep.events[1:]) if 0 <= b.ts - a.ts <= 30)
    if len(gaps) < 30:
        return DEFAULT_PAUSE_S
    return min(12.0, max(2.5, gaps[int(len(gaps) * 0.9)] * 1.5))


def _label(steps: list[Step]) -> str:
    """A choice in a few words: what gets picked or typed."""
    last = steps[-1]
    return str(last.value or (last.target.name if last.target else "") or last.url or last.kind)[:40]


def _popular(s: Suggestion | None) -> bool:
    """A suggestion from the population prior or the LLM ladder's Option+L tier: not from the person's own work.
    Always an Offer (a pull request), never earns trust, and a Close is not held against a routine."""
    return s is not None and s.routine.rule_id.startswith((population.PREFIX, LLM_PREFIX))


def _from_llm(s: Suggestion | None) -> bool:
    return s is not None and s.routine.rule_id.startswith(LLM_PREFIX)


class _TookOver(Exception):
    pass


@dataclass
class _Shown:
    kind: str  # hint | ask | offer | choose | stop | failed
    suggestion: Suggestion | None  # None for a plain notice (a hint that is not about a routine)
    page: Any
    at: float
    state: dict
    options: list = field(default_factory=list)  # "choose": one Suggestion per choice
    sticky: bool = False  # a handoff question: the person working in the page does not withdraw it
    tokens: str | None = None  # LLM ladder on: what this window cost ("0 tokens", "Leash · model: <m> · 312 tokens")


@dataclass
class _Done:
    suggestion: Suggestion
    page: Any
    undos: list
    deadline: float
    text: str
    can_undo: bool
    earns: bool  # not undone by the deadline = one clean outcome
    tokens: str | None = None
    merged: bool = False  # a pull request done in full: joins "main" unless reverted before the deadline


@dataclass
class Marble:
    store: Any
    learner: Any
    window: Any
    ledger: TrustLedger
    home: Path
    clock: Callable[[], float] = time.time
    perform: Callable[..., Awaitable[Any]] = act.perform
    can_replay_with_undo: Callable[..., Awaitable[bool]] = act.can_replay_with_undo
    on_pause: Callable[[bool], None] = lambda _on: None  # capture stops too
    log: Callable[[str], None] = print
    ladder: Any = field(default_factory=lambda: llm_ladder.from_env())  # on by default; MARBLE_LLM_OFF=1 kills it
    prior: dict | None = None  # Option+L's popular-answer table; None = the packaged one (personal/population.py)
    read_page: Callable[[Any], Awaitable[dict]] = population.read_page

    routines: list[LearnedRoutine] = field(default_factory=list)
    paused: bool = False
    quit: bool = False

    def __post_init__(self) -> None:
        self.window.on_action = self.on_action
        self._inbox: deque[dict] = deque()
        self._forgotten: set[str] = set(self._read_forgotten())
        self._shown: _Shown | None = None
        self._done: _Done | None = None
        self._learned: dict | None = None  # {"confirm": bool} while the "What Marble learned" view is open
        self._handled: set[tuple[str, str]] = set()
        self._hinted: set[tuple[str, str]] = set()
        self._withdrawn: dict[tuple[str, str], int] = {}
        self._page: Any = None  # the tab the person is working in
        self._tab: str = ""
        self._tabs: dict[Any, tuple[str, str, float]] = {}  # page -> (tab id, origin, last event)
        self._muted: dict[str, tuple[float, float]] = {}  # tab id -> (from, until): Marble is the one acting
        self._last_input = 0.0
        self._fresh = False  # something happened since the learner was last asked
        self._pause_s = DEFAULT_PAUSE_S
        self._learned_at = 0.0
        self._relearn_due = False
        self._rendered = ""
        self._branches: list[Any] = []  # places where the person picks different things: ask which
        self.handoffs: list[handoff.Handoff] = []  # a message on one site -> filed on another (learned)
        self._handoff_pending: tuple | None = None  # (Handoff, Suggestion, page, fields) waiting to be shown
        self._awaiting: dict | None = None  # filled in, paused before the person's own commit click
        self._running = False  # Marble is acting (or working out a forced run): Option+L does nothing
        # LLM ladder (tier 1, opt-in). The learner decides; the model only names, phrases and can pin risky ON.
        if self.ladder.active and self.ladder.log is print:
            self.ladder.log = self.log
        self._llm: dict[str, tuple] = {}  # rule_id -> ((title, question, risky) | None, Usage | None)
        self._branch_llm: dict[str, tuple] = {}  # amb_ id -> (question | None, Usage | None)
        self._metered: set[str] = set()  # rule_ids whose LLM cost has been shown once
        self._naming: asyncio.Future | None = None
        self._run_usage: Any = None
        self._next_usage: Any = None  # tokens Option+L's LLM tier spent on this press
        self._extract_queue: deque = deque()  # (event, page): messages from a known sender that didn't parse cleanly
        self._extracting: asyncio.Future | None = None
        self._main: list[dict] = self._read_main()  # git's main: what the person did + the pull requests they merged
        if self.prior is None:
            self.prior = population.load()

    # --- from capture and the page -----------------------------------------------------------------------------------
    def muted(self, tab_id: str, ts: float | None = None) -> bool:
        """Should an event be kept out of what Marble learns from? (Paused, or Marble caused it.)"""
        since, until = self._muted.get(tab_id, (1.0, 0.0))
        ts = self.clock() if ts is None else ts
        return self.paused or since <= ts <= until

    def on_event(self, event: PageEvent, page: Any) -> None:
        if event.kind == "message":
            self._on_message(event, page)
            return
        if self.muted(event.tab_id, event.ts):
            return
        self._check_commit(event, page)
        previous = self._tabs.get(page)
        if previous and (previous[1] != event.origin or event.ts - previous[2] > EPISODE_GAP_S):
            self._relearn_due = True  # that episode is over
        elif self._page is not None and page is not self._page:
            self._relearn_due = True  # they moved to another tab: what they did in the last one can be learned now
        self._tabs[page] = (event.tab_id, event.origin, event.ts)
        self._page, self._tab, self._fresh = page, event.tab_id, True
        self._last_input = max(self._last_input, event.ts)
        if self._shown and self._shown.page is page and event.ts > self._shown.at and not self._shown.sticky:
            self._withdraw()

    def activity(self, page: Any, kind: str) -> None:
        """A key, click, scroll or edit by the person, or their Ctrl+Z during the undo window."""
        if kind == "undo":
            self._inbox.append({"kind": "undo"})
            return
        if kind == "force":  # Option+L: not the person's work, so it never counts as activity
            if not self._running:
                self._inbox.append({"kind": "force", "page": page})
            return
        self._last_input = self.clock()
        if page in self._tabs:
            self._page, self._tab = page, self._tabs[page][0]
        # Scrolling to read is not "no thanks".
        if kind != "wheel" and self._shown and self._shown.page is page and not self._shown.sticky:
            self._withdraw()

    def on_action(self, msg: dict) -> None:
        if isinstance(msg, dict) and msg.get("kind") not in (None, "size"):
            self._inbox.append(dict(msg))

    # --- the loop ----------------------------------------------------------------------------------------------------
    async def tick(self) -> None:
        await self._drain()
        now = self.clock()
        if self._done and now > self._done.deadline:
            await self._finish()
        if self._shown and self._shown.kind == "hint" and now - self._shown.at > HINT_S:
            self._shown = None
        since = now - self._learned_at
        if since >= RELEARN_EVERY_S or (self._relearn_due and since >= RELEARN_MIN_GAP_S):
            await self.relearn()
        self._start_extract()
        self._show_handoff()
        await self._consider()
        await self._drain()  # whatever was pressed while Marble was busy
        self._render()

    async def relearn(self) -> None:
        self._learned_at, self._relearn_due = self.clock(), False
        try:
            episodes = self.store.episodes()
            routines = await asyncio.to_thread(self.learner.learn, episodes)
            self._branches = [self._llm_branch(b) for b in await asyncio.to_thread(self.learner.ambiguous, episodes)]
        except Exception as e:  # a learner bug must not take the app down
            self.log(f"[learn] {type(e).__name__}: {e}")
            return
        try:  # cross-site handoffs need the raw event stream; a failure here must not stop per-site learning
            events = self.store.events() if hasattr(self.store, "events") else []
            self.handoffs = [h for h in await asyncio.to_thread(handoff.learn_handoffs, events)
                             if h.rule_id not in self._forgotten]
        except Exception as e:
            self.log(f"[handoff] {type(e).__name__}: {e}")
            self.handoffs = []
        self._pause_s = pause_after(episodes)
        before = {r.rule_id for r in self.routines}
        self.routines = [self._llm_named(r) for r in routines if r.rule_id not in self._forgotten
                         and not any(handoff.covers(h, r) for h in self.handoffs)]
        if {r.rule_id for r in self.routines} != before:
            self._fresh = True  # the pause may have come before this routine was learned: look again
        self._yours_to_main(episodes)
        for r in self.routines:
            self.ledger.configure(USER, r.rule_id, never_auto=True if r.risky else None, demos=r.support, say=r.title)
        if self.ladder.active:
            self._start_naming()
        self._render()

    # --- LLM ladder, tier 1a: name new routines and branches (opt-in; one cached call each) ---------------------------
    def _llm_named(self, r: LearnedRoutine) -> LearnedRoutine:
        out = (self._llm.get(r.rule_id) or (None, None))[0]
        if not out:
            return r
        from .llm_assist import merge_risky  # the ONLY way a model's risky opinion is used: it can turn risky on

        return r.model_copy(update={"title": out[0], "risky": merge_risky(r.risky, out[2])})

    @staticmethod
    def _branch_id(b: Any) -> str:
        return "amb_" + hashlib.sha1(json.dumps([b.origin, [st.model_dump() for st in b.trigger]]).encode()).hexdigest()[:12]

    def _llm_branch(self, b: Any) -> Any:
        q = (self._branch_llm.get(self._branch_id(b)) or (None, None))[0]
        return b.model_copy(update={"question": q}) if q else b

    def _llm_question(self, s: Suggestion) -> Suggestion:
        """The model's question fits the whole routine, so it is used only when all of it is still to do."""
        out = (self._llm.get(s.routine.rule_id) or (None, None))[0]
        if out and len(s.steps) == len(s.routine.steps):
            return s.model_copy(update={"question": out[1]})
        return s

    def _start_naming(self) -> None:
        if self._naming is not None and not self._naming.done():
            return
        todo = [r for r in self.routines if r.rule_id not in self._llm][:NAME_PER_RELEARN]
        branches = [(self._branch_id(b), b) for b in self._branches
                    if self._branch_id(b) not in self._branch_llm][:NAME_PER_RELEARN]
        if todo or branches:
            self._naming = asyncio.ensure_future(self._name_new(todo, branches))

    async def _name_new(self, todo: list[LearnedRoutine], branches: list[tuple[str, Any]]) -> None:
        """In the background, so a slow or absent gateway never holds up the learner. Tried once per session."""
        try:
            for r in todo:
                self._llm[r.rule_id] = await asyncio.to_thread(self.ladder.describe, r)
            for ident, b in branches:
                self._branch_llm[ident] = await asyncio.to_thread(self.ladder.explain, b)
        except Exception as e:  # noqa: BLE001
            self.log(f"[llm] {type(e).__name__}: {e}")
        self.routines = [self._llm_named(r) for r in self.routines]
        self._branches = [self._llm_branch(b) for b in self._branches]
        for r in self.routines:
            if r.rule_id in self._llm:
                self.ledger.configure(USER, r.rule_id, never_auto=True if r.risky else None, demos=r.support,
                                      say=r.title)
        self._fresh = True
        self._render()

    def _meter(self, rule_id: str | None, consume: bool = True) -> str | None:
        """What the window says this step cost. None when the ladder is off (the window then looks as before).
        A routine's LLM cost is shown once, on its first window; after that it is learned: 0 tokens."""
        if not self.ladder.active:
            return None
        usage = None
        if rule_id and rule_id not in self._metered:
            usage = (self._llm.get(rule_id) or self._branch_llm.get(rule_id) or (None, None))[1]
            if usage is not None and consume:
                self._metered.add(rule_id)
        return self.ladder.meter(usage)

    async def _repair_locate(self, page: Any, target: Any) -> Any:
        """Tier 1c: the learned element isn't exactly one match any more. The model picks one visible candidate (role
        and name, redacted); it must still be exactly one element, and perform() then verifies it as usual."""
        if not self.ladder.allows("locate"):
            return None
        candidates = await act.visible_candidates(page, target.role)
        index, usage = await asyncio.to_thread(self.ladder.pick, target, candidates)
        if usage is not None:
            self._run_usage = usage if self._run_usage is None else self._run_usage + usage
        if index is None or not 0 <= index < len(candidates):
            return None
        found = await act.exactly_one(page, candidates[index])
        if found is not None:
            self.log(f"[locate] “{target.name}” is now “{candidates[index].name}”")
        return found

    def announce(self) -> None:
        """At startup: say whether Lychee is connected to Leash. Never silent (docs/NORTH_STAR.md)."""
        if not self.ladder.active:
            return
        self.log(llm_ladder.startup_line(self.ladder))
        if not self.ladder.connected:
            self._shown = _Shown("hint", None, None, self.clock(),
                                 view.notice("Not connected to Leash. I'll use only what I've learned here."))

    async def _consider(self) -> None:
        """The person has paused: is there something worth saying?"""
        now = self.clock()
        if (self.paused or self._shown or self._done or self._learned is not None or not self._fresh
                or self._page is None or self._page.is_closed() or now - self._last_input < self._pause_s):
            return
        self._fresh = False
        try:
            live = self.store.live_episode(self._tab)
            if live is None:
                return
            s = self.learner.suggest(self.routines, live, now)
            branch = self._branch(live, s, now)
            if branch is not None:
                s, options = branch
            elif s is None:
                return
            risky = s.routine.risky or bool(self.learner.is_risky(s.steps))
            if branch is None and self.ladder.active:
                s = self._llm_question(s)
        except Exception as e:
            self.log(f"[suggest] {type(e).__name__}: {e}")
            return
        key = (s.routine.rule_id, s.episode_id)
        if key in self._handled or s.routine.rule_id in self._forgotten or not self._on_origin(self._page.url, s):
            return
        standing = self.ledger.standing(USER, s.routine.rule_id)
        kind = view.decide(s.confidence, standing.rung, risky, ambiguous=branch is not None)
        if branch is not None and kind == "ask":
            self._shown = _Shown("choose", s, self._page, now, view.choose_window(s.question, options),
                                 options=[o for _label, o in options], tokens=self._meter(s.routine.rule_id))
            return
        if kind == "hint":
            if key in self._hinted:
                return
            self._hinted.add(key)
        if kind == "do":
            page, last_input = self._page, self._last_input
            reversible = await self.can_replay_with_undo(page, s.steps)
            if self._page is not page or self._last_input != last_input or not self._on_origin(page.url, s):
                return
            if reversible:
                await self._run(s, page, automatic=True)
                return
            self.ledger.configure(USER, s.routine.rule_id, never_auto=True)
            standing = self.ledger.standing(USER, s.routine.rule_id)
            kind = "offer"
        if kind == "stop":
            self._handled.add(key)
            self.ledger.configure(USER, s.routine.rule_id, never_auto=True)
        self._shown = _Shown(kind, s, self._page, now, view.suggestion_window(kind, s, standing),
                             tokens=self._meter(s.routine.rule_id, consume=kind != "hint"))

    # --- Option+L: "do it now" ---------------------------------------------------------------------------------------
    async def _force(self, page: Any) -> None:
        """The person pressed Option+L: act now on the best match for this page, ignoring the pause, the hint
        threshold and the trust rung. A forced run is the person's own request, so it is an accepted offer
        (never ``automatic``); anything that could send, pay, delete or publish still waits for their Tab."""
        if self.paused:
            self._shown = _Shown("hint", None, page, self.clock(), view.notice("Lychee is paused."))
            return
        if self._running or self.quit or self._learned is not None or page is None or page.is_closed():
            return
        self._running = True  # presses while Marble works this out are dropped
        try:
            self._shown = None
            if self._done:
                await self._finish()
            if page in self._tabs:
                self._page, self._tab = page, self._tabs[page][0]
            await self.relearn()  # right away: RELEARN gaps do not apply
            self._next_usage = None
            found = await self._forced_suggestion(page)
        finally:
            self._running = False
        if found is None:  # tokens spent on a "nothing fits" answer are still shown: they were spent
            self._shown = _Shown("hint", None, page, self.clock(), view.notice(NOTHING_FITS),
                                 tokens=self.ladder.meter(self._next_usage) if self._next_usage else None)
            return
        s, options = found
        now = self.clock()
        if _from_llm(s):  # proposed by the model: a pull request; nothing runs until the person merges it
            state = {**view.suggestion_window("offer", s, self.ledger.standing(USER, s.routine.rule_id)),
                     "why": "Nothing I learned fits here, so a light model via Leash suggested this from the page's "
                            "buttons. Nothing happens until you merge.", "tag": "Pull request · Offer"}
            self._shown = _Shown("offer", s, page, now, state, tokens=self.ladder.meter(self._next_usage))
            return
        if _popular(s):  # not the person's own: always an Offer, whatever it is; nothing runs until they say so
            state = {**view.suggestion_window("offer", s, self.ledger.standing(USER, s.routine.rule_id)),
                     "why": population.why(s, self.prior), "tag": "Popular answer · Offer"}
            self._shown = _Shown("offer", s, page, now, state, tokens=self.ladder.meter(None))
            return
        if options:  # the person picks different things here: they choose, Marble doesn't guess
            self._shown = _Shown("choose", s, page, now, view.choose_window(s.question, options),
                                 options=[o for _label, o in options], tokens=self._meter(s.routine.rule_id))
            return
        cut = next((i for i, st in enumerate(s.steps) if self.learner.is_risky([st])), None)
        safe, rest = (s.steps, []) if cut is None else (s.steps[:cut], s.steps[cut:])
        if safe:
            ran = await self._run(s.model_copy(update={"steps": safe}), page, earns=not rest)
            if not ran or not rest:
                return
        if rest:
            offer = s.model_copy(update={"steps": rest})
            standing = self.ledger.standing(USER, s.routine.rule_id)
            self._shown = _Shown("offer", offer, page, self.clock(), view.suggestion_window("offer", offer, standing),
                                 tokens=self._meter(s.routine.rule_id))

    async def _forced_suggestion(self, page: Any):
        """-> (suggestion, choices or []) or None. Learned routines first, then ones seen only once, learned from
        the episodes before this one so a routine is never learned from the run it is suggesting into."""
        try:
            live = self.store.live_episode(self._tabs[page][0] if page in self._tabs else self._tab)
            if live is None:
                return None
            now = self.clock()
            s = self.learner.suggest(self.routines, live, now)
            branch = self._branch(live, s, now)
            if branch is not None:
                return branch
            if s is None:
                past = [e for e in self.store.episodes() if e.id != live.id]
                once = await asyncio.to_thread(self.learner.learn, past, min_support=1)
                once = [r for r in once if r.rule_id not in self._forgotten]
                s = self.learner.suggest(once, live, now)
                if s is not None:
                    self.ledger.configure(USER, s.routine.rule_id, never_auto=True if s.routine.risky else None,
                                          demos=s.routine.support, say=s.routine.title)
            if s is None:  # nothing of the person's own fits: the popular answer for this kind of page, then the LLM
                return await self._popular_suggestion(page, live) or await self._llm_suggestion(page, live)
            if s.routine.rule_id in self._forgotten or not self._on_origin(page.url, s):
                return None
            return s, []
        except Exception as e:
            self.log(f"[force] {type(e).__name__}: {e}")
            return None

    async def _popular_suggestion(self, page: Any, live):
        """-> (one-click Offer from the population prior, []) or None. Off unless the prior is non-empty and the
        setting allows it; risky steps and steps the page doesn't have are never offered (population.lookup)."""
        if not population.enabled(self.prior, self.home):
            return None
        s = population.suggestion(self.prior, live, page.url, await self.read_page(page))
        if s is None or s.routine.rule_id in self._forgotten or not self._on_origin(page.url, s):
            return None
        if any(st.kind != "click" or st.value is not None for st in s.steps) or self.learner.is_risky(s.steps):
            return None  # belt and braces: population data only ever clicks, and never anything risky
        return s, []

    async def _llm_suggestion(self, page: Any, live):
        """Tier 1d: -> (one-click pull request proposed by the model from the page outline, []) or None.
        Only a click on a visible control that is exactly one element; never anything risky or commit-like."""
        if not self.ladder.allows("next"):
            return None
        outline = await act.visible_candidates(page)
        got, self._next_usage = await asyncio.to_thread(self.ladder.next_step, outline, live.events)
        if not got:
            return None
        index, question = got
        t = Target(role=outline[index].role, name=outline[index].name)
        step = Step(kind="click", target=t)
        if self.learner.is_risky([step]) or handoff.is_commit(step) or await act.exactly_one(page, t) is None:
            return None
        origin = origin_of(page.url)
        rid = LLM_PREFIX + hashlib.sha1(json.dumps([origin, t.role, t.name]).encode()).hexdigest()[:12]
        if rid in self._forgotten:
            return None
        routine = LearnedRoutine(rule_id=rid, origin=origin, title=f"Click “{t.name}”", trigger=[], steps=[step],
                                 support=0, evidence=[], risky=False)
        self.ledger.configure(USER, rid, never_auto=True, demos=0, say=routine.title)
        return Suggestion(routine=routine, episode_id=live.id, confidence=0.5, question=question, steps=[step]), []

    def _branch(self, live, found: Suggestion | None, now: float):
        """A spot where the person picks different things, matching the live episode at least as closely as the
        routine found. -> (suggestion to show, [(label, suggestion per choice)]) or None.

        Each choice is run through the learner's own ``suggest`` as a one-off routine, so matching and value templates
        behave exactly as they do for routines."""
        for b in self._branches:
            if found is not None and len(b.trigger) < len(found.routine.trigger):
                continue
            ident = "amb_" + hashlib.sha1(
                json.dumps([b.origin, [st.model_dump() for st in b.trigger]]).encode()).hexdigest()[:12]
            options = []
            for steps, count in zip(b.options, b.counts):
                label = _label(steps)
                pseudo = LearnedRoutine(rule_id=ident, origin=b.origin, title=label, trigger=b.trigger, steps=steps,
                                        support=max(2, count), evidence=b.evidence)
                s = self.learner.suggest([pseudo], live, now)
                if s is not None:
                    options.append((label, s.model_copy(update={"routine": pseudo, "question": b.question})))
            if len(options) >= 2:
                return options[0][1], options
        return None

    def _withdraw(self) -> None:
        """They carried on working: put the window away, no hard feelings."""
        shown, self._shown = self._shown, None
        if shown.kind in ("ask", "offer", "choose"):
            key = (shown.suggestion.routine.rule_id, shown.suggestion.episode_id)
            self._withdrawn[key] = self._withdrawn.get(key, 0) + 1
            if self._withdrawn[key] >= 2:
                self._handled.add(key)

    @staticmethod
    def _on_origin(url: str, s: Suggestion) -> bool:
        origin = origin_of(url)
        return origin.startswith(("http://", "https://")) and origin not in ("http://", "https://") \
            and origin == s.routine.origin

    # --- handoffs: a message arrives here, the work happens on another site -------------------------------------------
    def _on_message(self, event: PageEvent, page: Any) -> None:
        if self.paused or self.muted(event.tab_id, event.ts):
            return
        try:
            # Tier 1b: a message from a sender Lychee files for, that doesn't read cleanly -> the model extracts the
            # fields (in the background, see _extract). Only messages a learned handoff is waiting for are ever sent.
            if (self.ladder.active and "handoff" in self.ladder.tiers and not handoff.parsed_cleanly(event.value)
                    and handoff.expects(self.handoffs, event)):
                self._extract_queue.append((event, page))
                return
            hit = handoff.suggest_handoff(self.handoffs, event)
        except Exception as e:
            self.log(f"[handoff] {type(e).__name__}: {e}")
            return
        if hit is None or hit[0].rule_id in self._forgotten:
            return
        self._handoff_pending = (hit[0], hit[1], page, handoff.message_fields(event.value), None)

    def _start_extract(self) -> None:
        if self._extract_queue and (self._extracting is None or self._extracting.done()):
            event, page = self._extract_queue.popleft()
            self._extracting = asyncio.ensure_future(self._extract(event, page))

    async def _extract(self, event: PageEvent, page: Any) -> None:
        fields, usage = handoff.message_fields(event.value), None
        try:
            got, usage = await asyncio.to_thread(self.ladder.extract, event.value or "")
            if got:  # grounded in the message (llm_assist.grounded_fields); explicit Priority:/Label: lines still count
                fields = {**{k: v for k, v in fields.items() if k in ("priority", "label")}, **got}
            hit = handoff.suggest_handoff(self.handoffs, event, fields=fields)
        except Exception as e:  # noqa: BLE001
            self.log(f"[handoff] {type(e).__name__}: {e}")
            return
        if hit is not None and hit[0].rule_id not in self._forgotten and not self.paused:
            self._handoff_pending = (hit[0], hit[1], page, fields, usage)

    def _show_handoff(self) -> None:
        if self._handoff_pending is None or self.paused or self._done or self._learned is not None:
            return
        if self._shown and self._shown.kind not in ("hint",):
            return
        h, s, page, fields, usage = self._handoff_pending
        self._handoff_pending = None
        self.ledger.configure(USER, h.rule_id, never_auto=True, demos=h.support, say=s.routine.title)
        # Always an Offer, never Do: creating the issue publishes it, so the person presses the final write.
        self._shown = _Shown("offer", s, page, self.clock(),
                             view.handoff_window(s, h.site, fields, handoff.explain_text(h), sender=h.sender,
                                                 source=h.source_site, topic=handoff.topic(h)),
                             sticky=True, options=[h, fields], tokens=self.ladder.meter(usage))

    def _dest_page(self, h: handoff.Handoff, near: Any) -> Any:
        for p in reversed(list(near.context.pages)):
            if not p.is_closed() and self._on_origin(p.url, Suggestion(routine=h.routine(), episode_id="", confidence=0,
                                                                        question="", steps=[])):
                return p
        return None

    async def _run_handoff(self, shown: _Shown) -> None:
        s = shown.suggestion
        h, fields = shown.options
        self._handled.add((s.routine.rule_id, s.episode_id))
        page = self._dest_page(h, shown.page) or await shown.page.context.new_page()
        tab = self._tabs.get(page, ("",))[0]
        started = self.clock()
        self._muted[tab] = (started, float("inf"))
        self._render(view.doing(s.routine.title))
        n, error, created = 0, "", False
        self._running = True
        repair = act.REPAIR.set(self._repair_locate if "locate" in self.ladder.tiers else None)  # merged by the person
        try:
            await page.bring_to_front()
            home = f"{h.origin}/{h.workspace}" if h.workspace else h.origin
            for step in s.steps:
                if step.kind == "navigate":  # the site may redirect (workspace root -> default view): not an error
                    if not (page.url == home or page.url.startswith(home + "/")):
                        await page.goto(step.url or h.start_url)
                        await page.wait_for_load_state("load")
                else:
                    if n == 0 and not (page.url == home or page.url.startswith(home + "/")):
                        await page.goto(h.start_url)
                        await page.wait_for_load_state("load")
                    await self.perform(page, step)
                n += 1
            if handoff.MERGE_CREATES and h.commit is not None:  # the owner's switch: Merge also presses Create
                await self.perform(page, h.commit)
                created = True
        except Exception as e:  # a target not found on the live site: fall back to the prefill address
            error = str(e).splitlines()[0] if str(e) else type(e).__name__
            self.log(f"[handoff] step {n + 1} failed ({error}); using the prefill address")
            try:
                await page.goto(handoff.prefill_url(h, fields))
                await page.wait_for_load_state("load")
            except Exception as e2:
                error = f"{error}; prefill also failed: {e2}".splitlines()[0]
                self._shown = _Shown("failed", s, page, self.clock(), view.stopped(error, n, len(s.steps)))
                return
        finally:
            act.REPAIR.reset(repair)
            self._running = False
            self._muted[tab] = (started, self.clock() + MUTE_GRACE_S)
            if not tab:
                self._muted.pop("", None)
        commit = (h.commit.target.name if h.commit and h.commit.target else "") or "Create"
        if created and not error:
            self._shown = None
            await self._verify({"page": page, "commit": commit, "title": fields.get("title", ""), "s": s,
                                "at": self.clock(), "site": h.site})
            return
        self._awaiting = {"page": page, "commit": commit, "title": fields.get("title", ""), "s": s, "at": self.clock(),
                          "site": h.site}
        n_fields = 2 if error else handoff.filled_fields(h, s.steps)
        self._shown = _Shown("stop", s, page, self.clock(),
                             view.handoff_paused(n_fields, h.sender, commit, bool(error)), sticky=True)

    def _check_commit(self, event: PageEvent, page: Any) -> None:
        a = self._awaiting
        if not a or a["page"] is not page or event.kind not in ("click", "submit", "key"):
            return
        name = (event.target.name if event.target else "") or ""
        commit_like = event.kind in ("click", "submit") and handoff.is_commit(Step(kind=event.kind, target=event.target))
        if name.casefold() != a["commit"].casefold() and not commit_like and \
                (event.key or "").casefold() not in ("ctrl+enter", "cmd+enter"):
            return
        self._awaiting = None
        task = asyncio.ensure_future(self._verify(a))
        self._verifying = task

    async def _verify(self, a: dict) -> None:
        page, s, title = a["page"], a["s"], a["title"]
        ok = False
        for _ in range(20):
            try:
                ok = bool(title) and await page.get_by_text(title, exact=False).count() > 0 and \
                    await page.evaluate("t => !document.activeElement || !document.activeElement.isContentEditable"
                                        " || !document.activeElement.innerText.includes(t)", title)
            except Exception:
                ok = False
            if ok:
                break
            await asyncio.sleep(0.25)
        self.ledger.record(USER, s.routine.rule_id, "accept", s.episode_id, verified=ok)
        text = f"Created and checked: {title}" if ok else f"I couldn't see '{title}' on the page. Please check it."
        self._shown = None
        if ok:
            # Hosts only: never the title (Slack text) or the site names read from page titles.
            h = next((x for x in self.handoffs if x.rule_id == s.routine.rule_id), None)
            where = _host(h.origin) if h else "the tracker"
            source = f" from a message in {_host(h.source_origin)}" if h else ""
            self._to_main(f"Created an issue in {where}{source}", None)
        self._done = _Done(s, page, [], self.clock() + view.UNDO_S, text, False, earns=False)

    # --- acting --------------------------------------------------------------------------------------------------------
    async def _run(self, s: Suggestion, page: Any, *, earns: bool = True, automatic: bool = False) -> bool:
        """Do the steps. -> True when every step was done (the Done window is up), else False."""
        self._running = True
        try:
            return await self._run_steps(s, page, earns=earns, automatic=automatic)
        finally:
            self._running = False

    async def _run_steps(self, s: Suggestion, page: Any, *, earns: bool, automatic: bool) -> bool:
        self._handled.add((s.routine.rule_id, s.episode_id))
        if page.is_closed() or not self._on_origin(page.url, s):
            return False
        started, tab = self.clock(), self._tabs.get(page, (self._tab,))[0]

        def guard() -> None:
            if self.paused or self.quit or self._last_input > started:
                raise _TookOver
            if any(m["kind"] in ("pause", "quit") for m in self._inbox):
                raise _TookOver
            if page.is_closed() or not self._on_origin(page.url, s):
                raise act.ActError("The page left the site where I learned this routine")

        undos, n, error = [], 0, ""
        self._run_usage = None  # LLM ladder: tokens spent during this run (locate repair), else a learned run
        repair = act.REPAIR.set(self._repair_locate if not automatic and "locate" in self.ladder.tiers else None)
        self._muted[tab] = (started, float("inf"))
        self._render(view.doing(s.routine.title))
        try:
            for step in s.steps:
                guard()
                if step.kind == "navigate" and step.url and not self._on_origin(step.url, s):
                    raise act.ActError("This step would open a different site")
                undo = await self.perform(page, step, guard=guard, automatic=automatic)
                undos.append(undo)
                if automatic and undo is None:
                    raise act.ActError("I couldn't verify that this action can be undone")
                n += 1
                if not self._on_origin(page.url, s):
                    raise act.ActError("The page left the site where I learned this routine")
        except _TookOver:
            error = "you took over"
        except Exception as e:
            error = str(e) if isinstance(e, act.ActError) else f"{type(e).__name__}: {e}".splitlines()[0]
        finally:
            act.REPAIR.reset(repair)
            self._muted[tab] = (started, self.clock() + MUTE_GRACE_S)
        total, took_over = len(s.steps), error == "you took over"
        run_usage = self._run_usage
        if error and not took_over:
            if earns:
                self.ledger.record(USER, s.routine.rule_id, "accept", s.episode_id, verified=False)
            if not any(undos):
                self._shown = _Shown("failed", s, page, self.clock(), view.stopped(error, n, total))
                return False
        if error and not n:
            return False  # nothing was touched
        text = f"Stopped after {n} of {total}: {error}" if error else f"Merged: {s.routine.title}"
        can_undo = self._on_origin(page.url, s) and (all(u is not None for u in undos) if not error else any(undos))
        if not error and not can_undo:
            self.ledger.configure(USER, s.routine.rule_id, never_auto=True)
        self._done = _Done(s, page, [u for u in undos if u], self.clock() + view.UNDO_S, text, bool(can_undo),
                           earns=earns and not error, tokens=self.ladder.meter(run_usage), merged=not error)
        if can_undo:
            await self._arm(page, True)
        return not error

    async def _arm(self, page: Any, on: bool) -> None:
        """Ctrl+Z in the page is Marble's only while there is something of Marble's to undo."""
        try:
            await page.evaluate(_ARM.format("true" if on else "false"))
        except Exception:
            pass

    async def _finish(self) -> None:
        d, self._done = self._done, None
        await self._arm(d.page, False)
        if d.merged:
            self._to_main(self._pr_summary(d.suggestion), d.tokens)
        if d.earns:
            self.ledger.record(USER, d.suggestion.routine.rule_id, "accept", d.suggestion.episode_id)

    async def _undo(self) -> None:
        d = self._done
        if d is None or not d.can_undo or self.clock() > d.deadline:
            return
        self._done = None
        await self._arm(d.page, False)
        started, tab = self.clock(), self._tabs.get(d.page, (self._tab,))[0]
        self._muted[tab] = (started, float("inf"))
        try:
            for undo in reversed(d.undos):
                if d.page.is_closed() or not self._on_origin(d.page.url, d.suggestion):
                    raise act.ActError("The page left the site where I learned this routine")
                await undo()
        except Exception as e:
            self.log(f"[undo] {type(e).__name__}: {e}")
            self._shown = _Shown("failed", d.suggestion, d.page, self.clock(),
                                 view.stopped("I couldn't undo all of it, please check the page", 0, len(d.undos)))
        finally:
            self._muted[tab] = (started, self.clock() + MUTE_GRACE_S)
        if d.suggestion.routine.rule_id.startswith("amb_") or _popular(d.suggestion):
            return
        self.ledger.record(USER, d.suggestion.routine.rule_id, "undo", d.suggestion.episode_id)

    # --- the window's buttons ------------------------------------------------------------------------------------------
    async def _drain(self) -> None:
        while self._inbox:
            msg = self._inbox.popleft()
            await self._handle(msg)

    async def _handle(self, msg: dict) -> None:
        kind, shown = msg["kind"], self._shown
        if kind == "answer" and shown and shown.kind == "choose":
            text = str(msg.get("text", ""))
            index = text.removeprefix("option:")
            if text.startswith("option:") and index.isdigit() and int(index) < len(shown.options):
                self._shown = None
                if self._done:
                    await self._finish()
                await self._run(shown.options[int(index)], shown.page, earns=False)
            return
        if kind == "answer":
            kind = "accept" if str(msg.get("text", "")).casefold() == "yes" else "dismiss"
        if kind == "accept" and shown and shown.kind in ("ask", "offer"):
            self._shown = None
            if self._done:
                await self._finish()
            if shown.suggestion.routine.rule_id.startswith("ho_"):
                await self._run_handoff(shown)
            else:
                await self._run(shown.suggestion, shown.page, earns=not _popular(shown.suggestion))
        elif kind == "dismiss" and shown:
            self._shown = None
            if shown.suggestion is None:
                return
            self._handled.add((shown.suggestion.routine.rule_id, shown.suggestion.episode_id))
            if shown.kind in ("ask", "offer") and not _popular(shown.suggestion):
                self.ledger.record(USER, shown.suggestion.routine.rule_id, "dismiss", shown.suggestion.episode_id)
        elif kind == "undo":
            await self._undo()
        elif kind == "force":
            await self._force(msg.get("page"))
        elif kind == "open_case" and shown:
            await shown.page.bring_to_front()
        elif kind == "learned":
            self._learned = {"confirm": False}
        elif kind == "keep_all":
            self._learned = None
        elif kind == "forget":
            self._forget(str(msg.get("id", "")))
        elif kind == "forget_all":
            self._learned = {"confirm": True}
        elif kind == "forget_all_confirm":
            await self._forget_everything()
        elif kind in ("pause", "resume"):
            self.paused = kind == "pause"
            self.on_pause(self.paused)
            if self.paused:
                self._shown, self._fresh = None, False
        elif kind == "quit":
            self.quit = True

    def _forget(self, rule_id: str) -> None:
        self._forgotten.add(rule_id)
        self._write_forgotten()
        self.ledger.forget(USER, rule_id)
        self.routines = [r for r in self.routines if r.rule_id != rule_id]
        self.handoffs = [h for h in self.handoffs if h.rule_id != rule_id]
        if self._shown and self._shown.suggestion and self._shown.suggestion.routine.rule_id == rule_id:
            self._shown = None

    async def _forget_everything(self) -> None:
        self.store.forget_all()
        self.ledger.reset(USER)
        self._forgotten.clear()
        self._write_forgotten()
        self.routines, self._shown, self._done, self._fresh = [], None, None, False
        self.handoffs, self._handoff_pending, self._awaiting = [], None, None
        self._main = []
        self._to_main_reset()
        self._handled.clear()
        self._hinted.clear()
        self._withdrawn.clear()
        self._learned = {"confirm": False}

    def _to_main(self, text: str, tokens: str | None) -> None:
        """A pull request the person merged and kept (never one they reverted or closed)."""
        at = round(self.clock(), 1)
        ident = f"pr-{at}-{hashlib.sha1(text.encode()).hexdigest()[:8]}"
        tokens = tokens if tokens and _MAIN_TOKENS.fullmatch(tokens) else ""
        self._main_add([{"who": "pr", "id": ident, "text": text, "tokens": tokens, "at": at}])

    def _yours_to_main(self, episodes: list[Episode]) -> None:
        """The person's own completed episodes join main as site + step counts and when: no page text, no values."""
        gap, now = float(getattr(self.store, "idle_gap_s", EPISODE_GAP_S)), self.clock()
        latest: dict[str, Episode] = {}
        for ep in episodes:
            if ep.tab_id not in latest or ep.started >= latest[ep.tab_id].started:
                latest[ep.tab_id] = ep
        seen = {m.get("id") for m in self._main}
        oldest = _main_key(self._main[0]) if len(self._main) >= MAIN_MAX else (float("-inf"), "")
        new = []
        for ep in episodes:
            if ep.id in seen or (round(ep.ended, 1), ep.id) < oldest or \
                    (latest.get(ep.tab_id) is ep and now - ep.ended <= gap):
                continue  # already in main, already capped out, or still going on
            text = _your_summary(ep)
            if text:
                new.append({"who": "you", "id": ep.id, "text": text, "tokens": "", "at": round(ep.ended, 1)})
        if new:
            self._main_add(new)

    @staticmethod
    def _pr_summary(s: Suggestion) -> str:
        """A merged pull request in main: site and counts of its step kinds, like a "you" entry. Safe by
        construction: never the routine's title, a step's value or any name from the page."""
        site = _host(s.routine.origin)
        return _shape(s.routine.origin, [st.kind for st in s.steps]) or f"{site}: {len(s.steps)} steps"

    def _main_add(self, entries: list[dict]) -> None:
        merged = sorted(self._main + [m for m in entries if _main_entry_ok(m)], key=_main_key)[-MAIN_MAX:]
        if merged == self._main:
            return  # nothing new survived the cap: main.json stays as it is
        self._main = merged
        self._write_main()

    def _write_main(self) -> None:
        try:
            Path(self.home).mkdir(parents=True, exist_ok=True)
            (Path(self.home) / "main.json").write_text(json.dumps({"version": MAIN_VERSION, "main": self._main}),
                                                       encoding="utf-8")
        except OSError:
            pass

    def _to_main_reset(self) -> None:
        try:
            (Path(self.home) / "main.json").unlink(missing_ok=True)
        except OSError:
            pass

    def _read_main(self) -> list[dict]:
        """main.json in the current format only. Anything else (an older main.json that stored titles and Slack text,
        a torn or edited file) is dropped and the file is rewritten once; "you" entries come back from the captured
        episodes at the next relearn, in the current, value-free format."""
        path = Path(self.home) / "main.json"
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
        current = isinstance(data, dict) and data.get("version") == MAIN_VERSION and isinstance(data.get("main"), list)
        rows = [m for m in data["main"] if _main_entry_ok(m)] if current else []
        self._main = sorted(rows, key=_main_key)[-MAIN_MAX:]
        if not current or len(self._main) != len(data["main"]):
            self._write_main()
        return self._main

    def _read_forgotten(self) -> list[str]:
        try:
            return list(json.loads((Path(self.home) / "forgotten.json").read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return []

    def _write_forgotten(self) -> None:
        Path(self.home).mkdir(parents=True, exist_ok=True)
        (Path(self.home) / "forgotten.json").write_text(json.dumps(sorted(self._forgotten)), encoding="utf-8")

    # --- the window ----------------------------------------------------------------------------------------------------
    def _state(self) -> dict:
        state = self._state_base()
        tokens = self._done.tokens if self._done is not None and self._learned is None else \
            self._shown.tokens if self._shown is not None and self._learned is None and self._done is None else None
        if tokens:
            state = {**state, "tokens": tokens}
        if self.ladder.active and not self.ladder.connected:
            state = {**state, "leash": llm_ladder.NOT_CONNECTED}  # the dot and the cards say so, always
        return state

    def _state_base(self) -> dict:
        routine = None
        if self._learned is not None:
            state = view.learned(self.routines + [h.routine() for h in self.handoffs],
                                 lambda rule: self.ledger.standing(USER, rule).rung,
                                 self._learned["confirm"], self.paused, main=self._main)
        elif self._done is not None:
            d = self._done
            routine = d.suggestion.routine
            state = view.done(d.text, max(0, int((d.deadline - self.clock()) * 1000)), d.can_undo)
        elif self._shown is not None:
            sug = self._shown.suggestion
            routine, state = (sug.routine if sug else None), self._shown.state
        else:
            state = view.presence(self.paused)
        if routine is not None and routine.rule_id.startswith("ho_"):
            h = next((x for x in self.handoffs if x.rule_id == routine.rule_id), None)
            explain = view.handoff_explain(routine.title, handoff.explain_text(h)) if h else view.explain()
            return {**state, "personal": True, "paused": self.paused, "explain": explain}
        if routine is not None and routine.rule_id.startswith(("amb_", population.PREFIX, LLM_PREFIX)):
            routine = None
        standing = self.ledger.standing(USER, routine.rule_id) if routine else None
        return {**state, "personal": True, "paused": self.paused, "explain": view.explain(routine, standing)}

    def _render(self, state: dict | None = None) -> None:
        if state is not None:
            state = {**state, "personal": True, "paused": self.paused, "explain": view.explain()}
        state = state or self._state()
        key = json.dumps({**state, "remaining_ms": None}, sort_keys=True)
        if key != self._rendered:
            self._rendered = key
            self.window.render(state)


def _your_summary(ep: Episode) -> str:
    """"linear.test: 5 steps (3 clicks, 2 fields)": the site and counts of step kinds. Safe by construction: no
    page-derived text at all (no button, option, menu, aria-label or field names, no titles, no values)."""
    return _shape(ep.origin, [e.kind for e in ep.events])


_KIND_WORDS = {"click": ("click", "clicks"), "input": ("field", "fields"), "select": ("choice", "choices"),
               "key": ("key press", "key presses"), "submit": ("submit", "submits")}


def _shape(origin: str, kinds: list[str]) -> str:
    """Site + counts of the person's step kinds. Navigation and arrived messages are not steps; "" if none."""
    counts = {k: kinds.count(k) for k in _KIND_WORDS if k in kinds}
    n = sum(counts.values())
    if not n:
        return ""
    parts = ", ".join(f"{c} {_KIND_WORDS[k][c != 1]}" for k, c in counts.items())
    return f"{_host(origin)}: {n} step{'' if n == 1 else 's'} ({parts})"


def _host(origin: str) -> str:
    """The site in a main entry: hostname[:port] only. Never user:password@ (capture strips it too; this is the
    second guard), never a scheme, path or query."""
    try:
        return host_port(urlsplit(origin)) or "this site"
    except ValueError:
        return "this site"


_COUNT = r"\d+ (?:clicks?|fields?|choices?|key press(?:es)?|submits?)"
_MAIN_TEXT = re.compile(rf"(?P<site>this site|\S+): \d+ steps?(?: \({_COUNT}(?:, {_COUNT})*\))?"
                        r"|Created an issue in (?P<where>the tracker|this site|\S+)(?: from a message in (?P<source>this site|\S+))?")
_MAIN_TOKENS = re.compile(r"|0 tokens|Leash · model: [A-Za-z0-9._:/-]{1,80} · [\d,]+ tokens(?: · cached)?"
                          + "|" + re.escape(llm_ladder.NOT_CONNECTED))


def _main_entry_ok(m: Any) -> bool:
    """One entry in the current format: exactly these fields and types, and text and tokens in their fixed shapes
    (host + step counts, or the created-issue line; a token label). Anything else is dropped, never shown."""
    return isinstance(m, dict) and set(m) == {"who", "id", "text", "tokens", "at"} and m["who"] in ("you", "pr") \
        and all(isinstance(m[k], str) for k in ("id", "text", "tokens")) and isinstance(m["at"], (int, float)) \
        and not isinstance(m["at"], bool) and len(m["id"]) <= 64 \
        and _main_text_ok(m["text"]) and bool(_MAIN_TOKENS.fullmatch(m["tokens"]))


def _main_text_ok(text: str) -> bool:
    """One of the fixed shapes, and every site in it is a host exactly as _host() (capture's host_port) writes one."""
    found = _MAIN_TEXT.fullmatch(text)
    if not found:
        return False
    hosts = [h for h in found.groupdict().values() if h and h not in ("this site", "the tracker")]
    return all(_HOST_CHARS.fullmatch(h) and _host(f"http://{h}") == h for h in hosts)


# A host in main: letters (IDN too), digits, "_", "." and "-", or a bracketed IPv6 address (zone id allowed); then an
# optional port. Anything else (%-escapes, quotes, commas, "=") is not a host, whatever urlsplit makes of it.
_HOST_CHARS = re.compile(r"(?:[^\W]|[.-])+(?::\d{1,5})?|\[[0-9A-Fa-f:.]+(?:%[\w.%-]+)?\](?::\d{1,5})?")


def _main_key(m: dict) -> tuple[float, str]:
    """main's order: end time, then a stable id, so entries ending in the same 0.1 s never swap at the cap."""
    at = m.get("at")
    return (float(at) if isinstance(at, (int, float)) else 0.0, str(m.get("id") or ""))
