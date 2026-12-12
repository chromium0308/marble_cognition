"""The desktop ``OverlaySink``: reads the runtime, shows one window, sends the person's answers back.

The in-page overlay script is still installed on the desk, because it is how the runtime sees the person's clicks and
keys (Tab / Esc / Ctrl+Z / ? on the desk keep working); only its card is hidden (unless ``in_page``).

Threads: ``render``/``sync`` run on the runtime's thread. ``on_action`` may be called from the window's thread and only
appends to lists. Nothing here touches a page from inside a Playwright binding.
"""
from __future__ import annotations

import time
from typing import Any, Protocol

from ..browser.desks import read_page
from ..browser.overlay import install, render
from ..learn.features import feature_spec
from ..learn.simple import rule_text
from ..profile.resume import steps_so_far
from .state import Snapshot, window_state


class Window(Protocol):
    on_action: Any

    def render(self, state: dict) -> None: ...
    def toggle_why(self) -> None: ...
    def focused(self) -> bool: ...


# Actions the runtime already understands (the same messages the in-page overlay sends).
TO_RUNTIME = {"accept", "dismiss", "undo", "answer", "review", "why", "teach_why", "teach_skip", "teach_keep",
              "teach_edit", "teach_discard"}
# What still reaches the runtime while paused: it keeps track of the desk, and decides and does nothing.
PASSIVE = {"event", "activity", "focus", "visibility", "hello"}
HIDE_IN_PAGE = """(() => {
  const add = () => {
    const s = document.createElement('style');
    s.textContent = 'marble-overlay,marble-teach{display:none!important}';
    document.documentElement.appendChild(s);
  };
  document.documentElement ? add() : document.addEventListener('DOMContentLoaded', add);
})()"""


def _now_ms() -> int:
    return int(time.time() * 1000)


class DesktopOverlay:
    def __init__(self, window: Window, in_page: bool = False):
        self.window, self.in_page = window, in_page
        window.on_action = self.on_action
        self.rt: Any = None
        self.paused = False
        self.quit = False
        self._local: list[dict] = []  # window actions that are about the window, handled on the runtime's thread
        self._seen = 0  # rt.results already looked at
        self._last_done: tuple | None = None  # (action, case) of the last thing done
        self._run: list[tuple] = []  # Do-rung steps since the person last touched anything
        self._run_since = 0
        self._away_since: int | None = None
        self._away_done: list[tuple] = []
        self._welcome: dict | None = None
        self._open_count = 0
        self._shown: dict | None = None

    # --- the runtime's side --------------------------------------------------------------------------------------
    def install(self, rt) -> None:
        self.rt = rt
        install(rt.page, self._from_desk)
        if not self.in_page:
            rt.page.add_init_script(script=HIDE_IN_PAGE)

    def render(self, rt, view: dict) -> None:
        render(rt.page, view)  # even hidden: its mode is what makes Tab / Esc / Ctrl+Z work on the desk
        self.sync(rt)

    def sync(self, rt) -> None:
        self._drain(rt)
        self._track(rt)
        state = window_state(self._snapshot(rt))
        key = {**state, "remaining_ms": None}
        if key != self._shown:
            self._shown = key
            self.window.render(state)

    # --- the person's side ---------------------------------------------------------------------------------------
    def _from_desk(self, msg: dict) -> None:
        """A message from the desk page (inside a Playwright binding: append only)."""
        kind = msg.get("kind") if isinstance(msg, dict) else None
        if kind == "focus" and not msg.get("focused", True) and self.window.focused():
            return  # the desk lost focus to Marble's own window: that is not walking away
        if self._shown is not None and self._shown.get("kind") == "welcome_back":
            if kind in ("accept", "dismiss"):
                return self.on_action({"kind": "keep_all"})  # Tab / Esc answer the window that is showing
            if kind == "event" and (msg.get("event") or {}).get("type") in ("click", "type"):
                self._welcome = None  # they are working again: it folds away, nothing is lost
        if kind == "why":
            self._local.append({"kind": "desk_why"})
        self.rt.inbox.append(msg)

    def on_action(self, msg: dict) -> None:
        kind = msg.get("kind") if isinstance(msg, dict) else None
        if self.rt is None or kind in (None, "size"):
            return
        if kind in TO_RUNTIME:
            if self.paused and kind != "why":
                return
            # Using Marble is being here: it counts as input, so this is never read as an idle pause.
            self.rt.inbox.append({"kind": "activity", "last_pointer_ms": _now_ms(), "editable": self.rt.editable})
            self.rt.inbox.append(dict(msg))
        else:
            self._local.append(dict(msg))
            self.rt.inbox.append({"kind": "glass"})  # the runtime ignores it, but it ticks at once

    def stop_pending(self) -> bool:
        return any(message.get("kind") in ("pause", "quit") for message in self._local)

    def _drain(self, rt) -> None:
        while self._local:
            kind = self._local.pop(0).get("kind")
            if kind in ("keep_all", "close_local"):
                self._welcome = None
            elif kind == "desk_why":
                self.window.toggle_why()
            elif kind == "open_pill":
                rt.inbox.append({"kind": "activity", "last_pointer_ms": _now_ms()})  # back: a pending plan is shown
                rt.page.bring_to_front()
            elif kind == "open_case":
                rt.page.bring_to_front()
            elif kind == "pause" and not self.paused:
                self.paused = True
                render(rt.page, {**(rt._view or {}), "mode": "silent", "undo": False, "status": "", "card": None})
            elif kind == "resume" and self.paused:
                self.paused = False
                rt._view = None  # repaint the desk's side too
            elif kind == "quit":
                self.quit = True

    # --- reading the runtime ---------------------------------------------------------------------------------------
    def _away(self, rt, now: int) -> bool:
        if rt._away_signal or (rt._gap is not None and not rt._gap["returned"]):
            return True
        if rt.editable:
            return False
        inputs = [t for t in (rt.last_key_ms, rt.last_pointer_ms) if t is not None]
        return bool(inputs) and now - max(inputs) >= rt.timing.walked_off_ms

    def _track(self, rt) -> None:
        """Keep what the window needs that the runtime doesn't: the away stretch, and the current run of Do steps."""
        now = _now_ms()
        away = self._away(rt, now)
        if away and self._away_since is None:
            self._away_since, self._away_done = now, []
        if self._run and max(rt.last_key_ms or 0, rt.last_pointer_ms or 0) > self._run_since:
            self._run = []  # any input hands control back: the run is over
        for action, result in rt.results[self._seen:]:
            if action.kind == "open_case":
                continue
            case = action.params.get("case") or (rt.facts.case_id if rt.facts else "")
            self._last_done = (action, case) if result.ok else None
            if self._away_since is not None:
                self._away_done.append((action, case, result.ok))
            if result.ok and action.label in rt._act_tried:
                self._run.append((action, case))
                self._run_since = now
        self._seen = len(rt.results)
        if not away and self._away_since is not None:
            if self._away_done:
                self._welcome = {"minutes": max(1, round((now - self._away_since) / 60000)), "done": self._away_done}
            self._away_since = None
        self._open_count = self._count_open(rt) if away else 0

    def _count_open(self, rt) -> int:
        if rt._gap is not None:
            return 1
        if rt.desk != "invoice":
            return int(rt.facts is not None and rt.facts.case_id not in rt.completed)
        if rt.page.is_closed():
            return 0
        queue = read_page(rt.page).get("queue") or []
        return sum(1 for item in queue if " ".join(item.split()).split(" · ", 1)[0] not in rt.completed)

    def _teach(self, rt) -> dict | None:
        t = rt.teach
        if t is None or t.stage == "idle":
            return None
        demo, result = t.pending, t.result
        rules = []
        if t.stage == "learned" and result is not None and result.ruleset is not None and demo is not None:
            spec = feature_spec(demo.workflow_id)
            rules = [{"text": rule_text(r, spec), "source": list(r.source)}
                     for r in result.ruleset.rules if demo.id in r.source]
        return {"stage": t.stage, "lines": t._lines(), "demo_id": demo.id if demo else "", "rules": rules,
                "questions": list(result.questions) if result is not None else [],
                "why_default": (demo.why or "") if demo else ""}

    def _snapshot(self, rt) -> Snapshot:
        nudge = rt.nudge
        view = rt._view or {"mode": rt.mode or "silent"}
        proposal = nudge.proposal if nudge else None
        key = rt._key(proposal)
        gap = rt._gap
        card = gap["card"] if gap is not None and gap["returned"] else None
        now = _now_ms()
        undo = None
        if rt._undo is not None and now <= rt._undo[3]:
            undo = (rt._undo[0], rt._undo[1], rt._undo[3] - now)
        done = str(view.get("status") or "").startswith("Done · verified")
        run = list(self._run)
        if run and view.get("mode") == "act" and proposal and proposal.action and run[-1][0] == proposal.action:
            run.pop()  # the current step is the "now" row
        return Snapshot(
            view=view, proposal=proposal, facts=rt.facts,
            standing=rt.trust.standing(rt.user_id, key) if rt.trust is not None and key else None,
            promote_streak=rt.trust.promote_streak if rt.trust is not None else 3,
            user_name=rt.profile.name if rt.profile is not None else "",
            card=card,
            your_steps=[e.target for e in steps_so_far(rt.events, card.case_id)] if card is not None else [],
            undo=undo,
            done_now=self._last_done if done and undo is None else None,
            run=run, run_elapsed_s=(now - self._run_since) // 1000 if run else 0,
            away=self._away_since is not None, open_count=self._open_count,
            welcome=self._welcome, teach=self._teach(rt),
            notice=rt.teach._notice[0] if rt.teach is not None and rt.teach._notice else "",
            paused=self.paused,
        )
