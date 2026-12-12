"""The `marble` loop's decisions: wait for a pause, ask the learner, show the right window, act, remember the answer.

Everything it touches is passed in (episode store, learner, window, trust ledger, `perform`, clock), so it runs in
tests with fakes. Threads: `on_action` comes from the window's thread and only appends to a queue; the rest runs on
the agent's asyncio loop.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit

from ..trust import TrustLedger
from . import act, population, view
from .contracts import LearnedRoutine, PageEvent, Step, Suggestion

USER = "me"
DEFAULT_PAUSE_S = 4.0
RELEARN_EVERY_S = 180.0
RELEARN_MIN_GAP_S = 10.0
HINT_S = 6.0
NOTHING_FITS = "Nothing I've learned fits here yet."
EPISODE_GAP_S = 90.0
MUTE_GRACE_S = 1.5  # late reports of Marble's own clicks and navigations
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
    """A suggestion from the population prior, not from the person's own work."""
    return s is not None and s.routine.rule_id.startswith(population.PREFIX)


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


@dataclass
class _Done:
    suggestion: Suggestion
    page: Any
    undos: list
    deadline: float
    text: str
    can_undo: bool
    earns: bool  # not undone by the deadline = one clean outcome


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
        self._running = False  # Marble is acting (or working out a forced run): Option+L does nothing
        if self.prior is None:
            self.prior = population.load()

    # --- from capture and the page -----------------------------------------------------------------------------------
    def muted(self, tab_id: str, ts: float | None = None) -> bool:
        """Should an event be kept out of what Marble learns from? (Paused, or Marble caused it.)"""
        since, until = self._muted.get(tab_id, (1.0, 0.0))
        ts = self.clock() if ts is None else ts
        return self.paused or since <= ts <= until

    def on_event(self, event: PageEvent, page: Any) -> None:
        if self.muted(event.tab_id, event.ts):
            return
        previous = self._tabs.get(page)
        if previous and (previous[1] != event.origin or event.ts - previous[2] > EPISODE_GAP_S):
            self._relearn_due = True  # that episode is over
        self._tabs[page] = (event.tab_id, event.origin, event.ts)
        self._page, self._tab, self._fresh = page, event.tab_id, True
        self._last_input = max(self._last_input, event.ts)
        if self._shown and self._shown.page is page and event.ts > self._shown.at:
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
        if kind != "wheel" and self._shown and self._shown.page is page:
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
        await self._consider()
        await self._drain()  # whatever was pressed while Marble was busy
        self._render()

    async def relearn(self) -> None:
        self._learned_at, self._relearn_due = self.clock(), False
        try:
            episodes = self.store.episodes()
            routines = await asyncio.to_thread(self.learner.learn, episodes)
            self._branches = await asyncio.to_thread(self.learner.ambiguous, episodes)
        except Exception as e:  # a learner bug must not take the app down
            self.log(f"[learn] {type(e).__name__}: {e}")
            return
        self._pause_s = pause_after(episodes)
        self.routines = [r for r in routines if r.rule_id not in self._forgotten]
        for r in self.routines:
            self.ledger.configure(USER, r.rule_id, never_auto=True if r.risky else None, demos=r.support, say=r.title)
        self._render()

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
                                 options=[o for _label, o in options])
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
        self._shown = _Shown(kind, s, self._page, now, view.suggestion_window(kind, s, standing))

    # --- Option+L: "do it now" ---------------------------------------------------------------------------------------
    async def _force(self, page: Any) -> None:
        """The person pressed Option+L: act now on the best match for this page, ignoring the pause, the hint
        threshold and the trust rung. A forced run is the person's own request, so it is an accepted offer
        (never ``automatic``); anything that could send, pay, delete or publish still waits for their Tab."""
        if self.paused:
            self._shown = _Shown("hint", None, page, self.clock(), view.notice("Marble is paused."))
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
            found = await self._forced_suggestion(page)
        finally:
            self._running = False
        if found is None:
            self._shown = _Shown("hint", None, page, self.clock(), view.notice(NOTHING_FITS))
            return
        s, options = found
        now = self.clock()
        if _popular(s):  # not the person's own: always an Offer, whatever it is; nothing runs until they say so
            state = {**view.suggestion_window("offer", s, self.ledger.standing(USER, s.routine.rule_id)),
                     "why": population.why(s, self.prior), "tag": "Popular answer · Offer"}
            self._shown = _Shown("offer", s, page, now, state)
            return
        if options:  # the person picks different things here: they choose, Marble doesn't guess
            self._shown = _Shown("choose", s, page, now, view.choose_window(s.question, options),
                                 options=[o for _label, o in options])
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
            self._shown = _Shown("offer", offer, page, self.clock(), view.suggestion_window("offer", offer, standing))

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
            if s is None:  # nothing of the person's own fits: the popular answer for this kind of page, if any
                return await self._popular_suggestion(page, live)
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
        address = urlsplit(url)
        origin = f"{address.scheme}://{address.netloc}"
        return address.scheme in ("http", "https") and bool(address.netloc) and origin == s.routine.origin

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
            self._muted[tab] = (started, self.clock() + MUTE_GRACE_S)
        total, took_over = len(s.steps), error == "you took over"
        if error and not took_over:
            if earns:
                self.ledger.record(USER, s.routine.rule_id, "accept", s.episode_id, verified=False)
            if not any(undos):
                self._shown = _Shown("failed", s, page, self.clock(), view.stopped(error, n, total))
                return False
        if error and not n:
            return False  # nothing was touched
        text = f"Stopped after {n} of {total}: {error}" if error else f"Done: {s.routine.title}"
        can_undo = self._on_origin(page.url, s) and (all(u is not None for u in undos) if not error else any(undos))
        if not error and not can_undo:
            self.ledger.configure(USER, s.routine.rule_id, never_auto=True)
        self._done = _Done(s, page, [u for u in undos if u], self.clock() + view.UNDO_S, text, bool(can_undo),
                           earns=earns and not error)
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
        if self._shown and self._shown.suggestion and self._shown.suggestion.routine.rule_id == rule_id:
            self._shown = None

    async def _forget_everything(self) -> None:
        self.store.forget_all()
        self.ledger.reset(USER)
        self._forgotten.clear()
        self._write_forgotten()
        self.routines, self._shown, self._done, self._fresh = [], None, None, False
        self._handled.clear()
        self._hinted.clear()
        self._withdrawn.clear()
        self._learned = {"confirm": False}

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
        routine = None
        if self._learned is not None:
            state = view.learned(self.routines, lambda rule: self.ledger.standing(USER, rule).rung,
                                 self._learned["confirm"], self.paused)
        elif self._done is not None:
            d = self._done
            routine = d.suggestion.routine
            state = view.done(d.text, max(0, int((d.deadline - self.clock()) * 1000)), d.can_undo)
        elif self._shown is not None:
            sug = self._shown.suggestion
            routine, state = (sug.routine if sug else None), self._shown.state
        else:
            state = view.presence(self.paused)
        if routine is not None and (routine.rule_id.startswith("amb_") or routine.rule_id.startswith(population.PREFIX)):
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
