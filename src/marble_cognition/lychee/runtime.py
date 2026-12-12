"""LycheeRuntime: two desks (Slack + Jira) in one offline browser context, one quiet coworker watching both.

    overlay events ─► Recorder ─► Recipe (learned from one demonstration) ─► RecipeStore + validate
    newest / opened message ─► matcher.match ─► Proposal ─► QuietPolicy.decide ─► offer | silent
    Tab ─► ask each open field (digits) ─► preview every field ─► Tab ─► Executor (UI only) ─► verify ─► 5 s undo

The loop mirrors browser/runtime.py (run / pump / tick). Everything the person does reaches `handle` through one binding
and is only queued there; all browser calls happen on the loop's thread.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..models import Activity, Mode, Nudge, Phase, Policy, TrackerState
from ..policy import QuietPolicy
from . import matcher
from .executor import ExecResult, Executor
from .overlay import render
from .recipe import WORKFLOW_ID, Recipe, RecipeStore
from .recorder import LiveEvent, Recorder
from .validate import LYCHEE_DATA, REPO, validate_tree

OUT = REPO / "out" / "lychee"
SEEDS = LYCHEE_DATA / WORKFLOW_ID / "rollouts"
VIEWPORT = (1280, 800)
TICK_MS = 250
UNDO_MS = 5000
STATUS_MS = 6000
LEARNED_MS = 4000  # the "Learned" line is for the scene it happened in, not the next one
HEARTBEAT_S = 1.5  # status.json is rewritten at least this often (menu bar: > 10 s old = stale)
PARENT_CHECK_S = 1.0
LEARNED_TEXT = "Learned: Slack bug → SHOP ticket (from {n} demonstration{s})"
_OPEN_PREFIX = "open thread "
_BUSY_STAGES = ("filling", "creating", "created")
_FIELD_ROWS = (("summary", "Summary"), ("steps", "Steps to reproduce"), ("component", "Component"),
               ("labels", "Labels"), ("priority", "Priority"), ("link", "Slack link"))


def validate_rollout(rollout: dict[str, Any]) -> tuple[bool, str]:
    """Run Marble's upstream validator on a temp copy of this rollout (never touches upstream or the repo data)."""
    with tempfile.TemporaryDirectory(prefix="lychee-rollout-") as tmp:
        folder = Path(tmp) / WORKFLOW_ID
        (folder / "rollouts").mkdir(parents=True)
        shutil.copy(LYCHEE_DATA / WORKFLOW_ID / "workflow.json", folder / "workflow.json")
        (folder / "rollouts" / f"{rollout['rollout_id']}.json").write_text(json.dumps(rollout), encoding="utf-8")
        try:
            return True, validate_tree(folder).strip().splitlines()[-1]
        except RuntimeError as e:
            return False, str(e).strip().splitlines()[0]


def write_not_running(path: Path) -> None:
    """running:false without a runtime (startup interrupted or failed): the menu bar must never be left on a stale true."""
    data = {"running": False, "pid": os.getpid(), "mode": "silent", "reason": "Lychee is not running", "matched_runs": 0,
            "recipes": 0, "updated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


@dataclass
class Undo:
    msg_id: str
    ticket: str
    reply_id: str
    until_ms: int


@dataclass
class Flow:
    """One accepted offer: which message, what Recall found, what the person answered so far."""

    msg_id: str
    match: matcher.Match
    asks: list[matcher.Ask]
    answers: dict[str, str] = field(default_factory=dict)
    stage: str = "ask"  # ask | preview | reply (Jira ticket filed; the Slack reply awaits its own Tab)
    text: str = ""  # the message text this flow was built from: re-checked before any write
    ticket: str = ""
    url: str = ""
    spent_s: float = 0.0  # seconds spent writing so far (accept -> verified), summed over both writes
    draft: Any = None  # the LLM's proposed summary + description (draft.Draft) or None: shown in the preview, never filed unseen
    drafted: bool = False  # the draft step ran once for this flow (whatever it returned)

    def open_ask(self) -> matcher.Ask | None:
        """The next question that has no answer yet (asked in Recall's order), or None when everything is answered."""
        gaps = self.match.missing(self.answers)
        return next((a for a in self.asks if a.field in gaps), None)


def _pid_alive(pid: int) -> bool:
    """Is a process with this pid still running? Never sends a signal (on Windows os.kill(pid, 0) is CTRL_C_EVENT)."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        k32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED: it exists; any other error: gone
        try:
            code = wintypes.DWORD()
            return bool(k32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # exists, just not ours to signal
    return True


def _now_ms() -> int:
    return int(time.time() * 1000)  # same epoch as the page's Date.now()


def _btn(label: str, kind: str, primary: bool = False, stage: str | None = None) -> dict[str, Any]:
    """A clickable step on the card (works while a text box has the keyboard). `kind` is the bridge message it sends."""
    b = {"label": label, "kind": kind, "primary": primary}
    if stage:
        b["stage"] = stage  # an accept names the card it was clicked on
    return b


def _option_label(o: str) -> str:
    return "(no labels)" if o in (matcher.NO_LABELS, "none") else o  # "none" is a counts key: past runs that added nothing


def _field_text(v: Any) -> str:
    return ", ".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v or "")


class LycheeRuntime:
    def __init__(self, slack, jira, recipes: list[Recipe] | None = None, *, out_dir: Path = OUT,
                 runs_dir: Path | None = None, status_file: Path | None = None, policy: Policy | None = None,
                 recorder: Recorder | None = None, executor: Any = None, log: Callable[[str], None] = print,
                 clock: Callable[[], int] = _now_ms, slow_ms: int = 0, validate: bool = True,
                 viewport: tuple[int, int] = VIEWPORT, parent_pid: int | None = None, drafter: Any = None):
        self.slack, self.jira = slack, jira
        self.drafter = drafter  # None = the LLM draft step is off (the default): deterministic title and steps
        self.pages = (slack, jira)
        self.recipes: list[Recipe] = list(recipes or [])
        self.out_dir = Path(out_dir)
        self.runs_dir = Path(runs_dir) if runs_dir else self.out_dir / "runs"
        self.status_file = Path(status_file) if status_file else self.out_dir / "status.json"
        self.policy = policy or QuietPolicy()
        self.recorder = recorder or Recorder(viewport=viewport)
        self.executor = executor or Executor(slack, jira, slow_ms=slow_ms)
        self.store = RecipeStore([self.runs_dir])
        self._log, self.now, self.validate = log, clock, validate
        self.stopped = False
        self.stop_reason = ""
        self.match_msg: str | None = None  # the message self.match / self.nudge were computed for
        self._switched_to: str | None = None  # a thread the person opened since the flow began
        self.parent_pid = parent_pid
        self.errors: list[str] = []
        self.inbox: list[dict] = []
        # what the person is doing (from both pages)
        self.last_key_ms: int | None = None
        self.last_pointer_ms: int | None = None
        self.last_action_ms: int | None = None
        self.editable = {"slack": False, "jira": False}
        # the channel
        self.messages: dict[str, dict] = {}
        self.focus: str | None = None  # the message Lychee is looking at: opened thread, else newest arrival
        self._open: str | None = None
        self._seen: set[str] | None = None
        self.demo_msg: str | None = None  # last thread the person opened (the recorder's segment)
        # per-message memory
        self.filed: dict[str, str] = {}
        self.dismissals_case: dict[str, int] = {}
        self.snoozed_at: dict[str, int] = {}
        self.dismissals = 0
        self.accepts = 0
        # decision + view
        self.nudge: Nudge | None = None
        self.match: matcher.Match | None = None
        self.reason = "Starting"
        self.flow: Flow | None = None
        self.undo_info: Undo | None = None
        self.results: list[ExecResult] = []
        self.learned: list[dict[str, Any]] = []
        self.last_validation: tuple[bool, str] | None = None
        self._status: tuple[str, bool, int] | None = None
        self._status_kind = ""
        self._busy = ""  # text while the executor is working (filing or undoing)
        self._view: dict | None = None
        self._cache: dict[tuple, matcher.Match | None] = {}
        self._model: tuple[tuple[str, ...], matcher.LearnedModel] | None = None
        self._exec_window: tuple[int, int] | None = None
        self._executing = False
        self._last_logged = ""
        self._status_written: dict | None = None
        self._status_at = 0.0

    # --- logging ---------------------------------------------------------------------------------------------------
    def log(self, text: str) -> None:
        self._log(text)

    # --- loop ------------------------------------------------------------------------------------------------------
    def closed(self) -> bool:
        return any(p.is_closed() for p in self.pages)

    def run(self, until: Callable[[], bool] | None = None, timeout_s: float | None = None) -> bool:
        """Pump events and tick until `until()` (-> True), timeout (-> False), stop() or a closed page (-> False)."""
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        last_tick = last_parent = time.monotonic()
        while not self.stopped and not self.closed():
            if time.monotonic() - last_parent >= PARENT_CHECK_S:
                last_parent = time.monotonic()
                if self.parent_gone():
                    self.stop_reason = f"parent process {self.parent_pid} is gone"
                    self.stopped = True
                    break
            try:
                self.slack.wait_for_timeout(50)  # lets binding callbacks run
                busy = self.pump()
                if busy or time.monotonic() - last_tick >= TICK_MS / 1000:
                    self.tick()
                    last_tick = time.monotonic()
            except Exception as e:
                if self.closed():
                    break
                self.errors.append(f"{type(e).__name__}: {e}")
                self.log(f"[error] {type(e).__name__}: {e}")
                if len(self.errors) > 50:
                    raise
            if until is not None and until():
                return True
            if deadline is not None and time.monotonic() > deadline:
                return False
        return False

    def stop(self) -> None:
        self.stopped = True  # a plain assignment: safe to call from a signal handler (no I/O, no locks)

    def parent_gone(self) -> bool:
        """True once the process named by LYCHEE_PARENT_PID (the menu bar that launched us) no longer exists."""
        if not self.parent_pid:
            return False
        return not _pid_alive(self.parent_pid)

    def pump(self) -> bool:
        busy = bool(self.inbox)
        while self.inbox:
            self.handle(self.inbox.pop(0))
        return busy

    def handle(self, msg: dict) -> None:
        kind = msg.get("kind") if isinstance(msg, dict) else None
        if kind == "event":
            self._on_event(msg.get("event"))
        elif kind == "activity":
            self.last_key_ms = max(self.last_key_ms or 0, msg.get("last_key_ms") or 0) or None
            self.last_pointer_ms = max(self.last_pointer_ms or 0, msg.get("last_pointer_ms") or 0) or None
            self.last_action_ms = max(self.last_action_ms or 0, msg.get("last_action_ms") or 0) or None
            if msg.get("app") in self.editable:
                self.editable[msg["app"]] = bool(msg.get("editable"))
        elif kind == "accept":
            self.accept(msg.get("t_ms"), msg.get("stage"))
        elif kind == "dismiss":
            self.dismiss()
        elif kind == "answer":
            self.answer(int(msg.get("index", -1)))
        elif kind == "undo":
            self.undo()
        elif kind == "hello":
            self._view = None  # fresh page: repaint
        elif kind == "why":
            self.log(f"[why] {'shown' if msg.get('open') else 'hidden'}: {self.reason}")

    # --- the person's events -> recorder ---------------------------------------------------------------------------
    def _on_event(self, raw: Any) -> None:
        ev = LiveEvent.from_raw(raw)
        if ev is None or self._executing:
            return
        if self._exec_window and self._exec_window[0] - 100 <= ev.t_ms <= self._exec_window[1] + 400:
            return  # Lychee's own clicks: never a demonstration
        if ev.type in ("type", "select"):
            self.last_key_ms = max(self.last_key_ms or 0, ev.t_ms)
        if ev.type == "click":
            self.last_pointer_ms = max(self.last_pointer_ms or 0, ev.t_ms)
        if ev.type != "focus" and ev.type != "blur":
            self.last_action_ms = max(self.last_action_ms or 0, ev.t_ms)
        opened = ev.target[len(_OPEN_PREFIX):] if ev.app == "slack" and ev.type == "click" and ev.target.lower().startswith(_OPEN_PREFIX) else None
        self._feed(ev)
        if opened:
            self.demo_msg = opened
            self._read_slack()
            m = self.messages.get(opened)
            if m:
                src = {"msg_id": opened, "author": m.get("author", ""), "text": m.get("text", ""), "permalink": m.get("permalink", "")}
                self._feed(LiveEvent("slack", ev.t_ms + 1, "observe", f"Message {opened}", json.dumps(src)))

    def _feed(self, ev: LiveEvent) -> None:
        recipe = self.recorder.feed(ev)
        if recipe is not None:
            self._learned(recipe)

    def _learned(self, recipe: Recipe) -> None:
        rollout = self.recorder.last_rollout
        try:
            paths = self.store.save(recipe, rollout, self.runs_dir)
        except OSError as e:
            paths = []
            self.log(f"[learn] could not save {recipe.recipe_id}: {e}")
        self.recipes = [r for r in self.recipes if r.recipe_id != recipe.recipe_id] + [recipe]
        msg_id = str(recipe.source.get("msg_id") or "")
        if msg_id and recipe.ticket:
            self.filed[msg_id] = recipe.ticket
        if self.validate and rollout is not None:
            self.last_validation = validate_rollout(rollout)
            self.log(f"[validate] {recipe.recipe_id}: {'OK' if self.last_validation[0] else 'FAILED'}: {self.last_validation[1]}")
        n = sum(1 for r in self.recipes if r.provenance != "synthetic")
        text = LEARNED_TEXT.format(n=n, s="" if n == 1 else "s")
        self.learned.append({"recipe": recipe, "paths": paths, "text": text})
        self.log(f"[learn] {text}: {recipe.recipe_id} {recipe.ticket} priority={recipe.fields.get('priority')} saved={[str(p) for p in paths]}")
        self._flash(text, ms=LEARNED_MS, kind="learned")

    # --- reading the channel ---------------------------------------------------------------------------------------
    def _read_slack(self) -> None:
        try:
            data = self.slack.evaluate(
                "() => window.__slack ? ({messages: window.__slack.messages(), open: window.__slack.openThreadId()}) : null")
        except Exception:
            return
        if not data:
            return
        self.messages = {m["id"]: m for m in data.get("messages") or []}
        ids = list(self.messages)
        if self._seen is None:
            self._seen = set(ids)
            self.focus = ids[-1] if ids else None
        else:
            new = [i for i in ids if i not in self._seen]
            if new:
                self._seen.update(new)
                self.focus = new[-1]
                if self._status_kind == "learned":
                    self._status = None  # the next scene starts clean
        opened = data.get("open")
        if opened != self._open:
            self._open = opened
            if opened:
                self.focus = opened
                self._switched_to = opened

    def _matched(self, msg: dict) -> matcher.Match | None:
        key = (msg["id"], msg.get("text"), tuple(r.recipe_id for r in self.recipes))
        if key not in self._cache:
            if self._model is None or self._model[0] != key[2]:
                self._model = (key[2], matcher.learn(self.recipes))
            self._cache[key] = matcher.match(
                {"msg_id": msg["id"], "author": msg.get("author"), "text": msg.get("text"), "permalink": msg.get("permalink")},
                self.recipes, self._model[1])
        return self._cache[key]

    # --- one decision ----------------------------------------------------------------------------------------------
    def activity(self, now: int, dismissals_case: int = 0) -> Activity:
        return Activity(
            now_ms=now,
            ms_since_keystroke=None if self.last_key_ms is None else now - self.last_key_ms,
            ms_since_pointer=None if self.last_pointer_ms is None else now - self.last_pointer_ms,
            focused_editable=any(self.editable.values()),
            dismissals_this_case=dismissals_case, dismissals_total=self.dismissals, accepts_total=self.accepts)

    def _decide(self, now: int) -> Nudge:
        self.match = None
        self.match_msg = None
        mid = self.focus
        msg = self.messages.get(mid) if mid else None
        if msg is None:
            return Nudge(Mode.SILENT, "Quiet: no message to look at")
        if mid in self.filed:
            return Nudge(Mode.SILENT, f"Quiet: {mid} is already filed as {self.filed[mid]}")
        is_bug, why = matcher.is_task(msg.get("text", ""))
        if not is_bug:
            return Nudge(Mode.SILENT, f"Quiet: not a bug report: {why}")
        m = self.match = self._matched(msg)
        self.match_msg = mid
        if m is None:
            return Nudge(Mode.SILENT, "Quiet: this looks like a bug report, but I haven't learned the task yet. Do it once and I'll learn it")
        busy = self.recorder.stage in _BUSY_STAGES and self.demo_msg == mid
        last = max([t for t in (self.last_key_ms, self.last_pointer_ms) if t] or [0]) or None
        state = TrackerState(WORKFLOW_ID, phase=Phase.ACTING if busy else Phase.AT_DECISION, node_id="read", case_id=mid,
                             last_event_ms=last, last_keystroke_ms=self.last_key_ms)
        nudge = self.policy.decide(state, self.activity(now, self.dismissals_case.get(mid, 0)), m.to_proposal())
        if nudge.mode in (Mode.OFFER, Mode.ASK) and mid in self.snoozed_at and (self.last_action_ms or 0) <= self.snoozed_at[mid]:
            return Nudge(Mode.SILENT, f"Quiet: you dismissed the offer for {mid}; I'll wait for your next move", nudge.proposal)
        return nudge

    def tick(self) -> None:
        if self.closed():
            return
        now = self.now()
        self._read_slack()
        f = self.flow
        if f is not None and self._switched_to and self._switched_to != f.msg_id and not self._busy:
            self._leave_flow(f, f"you opened {self._switched_to}")
        self._switched_to = None
        if self.flow is None:
            if self.undo_info and now >= self.undo_info.until_ms:
                self.undo_info = None
            try:
                self.nudge = self._decide(now)
            except Exception as e:  # a decider/policy bug must never leave a live stale offer
                self.match, self.match_msg = None, None
                self.nudge = Nudge(Mode.SILENT, f"error: {type(e).__name__}: {e}")
                self.log(f"[error] decide: {type(e).__name__}: {e}")
            self.reason = self.nudge.reason
        elif self.flow.stage == "reply":
            self.reason = f"{self.flow.ticket} is filed; nothing is sent to Slack until you press Tab"
        elif self.flow.stage == "ask":
            self.reason = f"You accepted: asking about {self.flow.open_ask().field} (never a guess)"
        elif self.flow.stage == "preview":
            self.reason = "You answered everything; nothing is filed until you press Tab"
        if self._status and now > self._status[2]:
            self._status = None
        self._push(now)
        self._log_mode()
        self.write_status()

    # --- the view --------------------------------------------------------------------------------------------------
    @property
    def mode(self) -> str:
        """What the card shows: silent | offer | ask | preview | working | done."""
        return (self._view or {}).get("mode", "silent")

    @property
    def headline(self) -> str:
        return self.match.headline if self.match else ""

    def _build_view(self, now: int) -> dict:
        f = self.flow
        v: dict[str, Any] = {"mode": "silent", "reason": self.reason}
        if self._busy:
            v.update(mode="working", status=self._busy)
        elif f is not None and f.stage == "ask":
            ask = f.open_ask()
            # the labels question explains its own counts ("1 of your 2 past runs ... had it"); other questions list them
            counts = "" if ask.field == "labels" else " · ".join(
                f"{_option_label(k)} ×{n}" for k, n in sorted(ask.counts.items(), key=lambda kv: (-kv[1], kv[0])))
            v.update(mode="ask", chip=ask.question, options=[_option_label(o) for o in ask.options], sub=f"Past runs: {counts}" if counts else "",
                     hint=f"Press 1–{len(ask.options)} to answer · Esc to cancel", buttons=[_btn("Not now", "dismiss")])
        elif f is not None and f.stage == "reply":
            v.update(mode="reply", chip=f"Filed {f.ticket}. Reply in thread {f.msg_id}?", sub=f"“Filed {f.ticket}: {f.url}”",
                     hint="Tab to send the reply, Esc to skip", buttons=[_btn("Send the reply", "accept", True, "reply"), _btn("Skip the reply", "dismiss")])
        elif f is not None and f.stage == "preview":
            v.update(mode="preview", chip="Ready to file", fields=self._preview_rows(f), sub=self.drafter.line(f.draft) if f.draft else "", hint="Tab to file, Esc to cancel",
                     buttons=[_btn("File it", "accept", True, "preview"), _btn("Cancel", "dismiss")])
        elif self.undo_info and now < self.undo_info.until_ms:
            r = self.results[-1]
            skipped = r.ok and r.message.endswith("reply skipped")  # no reply was written, so there is no "Done in N s" to claim
            v.update(mode="done", status=r.message, sub="Undo deletes the issue" if skipped or not r.ok else f"Done in {r.elapsed_s:.1f} s",
                     undo=max(1, math.ceil((self.undo_info.until_ms - now) / 1000)), hint="u or Ctrl+Z undoes it (click Undo if a field has focus)")
        elif self.nudge is not None and self.nudge.mode in (Mode.OFFER, Mode.ASK) and self.match is not None:
            sure = self.nudge.mode is Mode.OFFER
            v.update(mode="offer", chip="Tab to file this as a bug" if sure else "Looks like a bug report · Tab to review",
                     sub=self.match.headline, hint="Esc dismiss · ? or Ctrl+/ why",
                     buttons=[_btn("Review", "accept", True, "offer"), _btn("Dismiss", "dismiss")])
        if v["mode"] in ("offer", "ask", "preview", "reply"):
            v["msg_id"] = f.msg_id if f is not None else self.focus  # the overlay keeps the card off this message's text
        if self._status and v["mode"] in ("silent", "offer"):
            v["status"], v["ok"] = self._status[0], self._status[1]
        return v

    def _preview_rows(self, f: Flow) -> list[list[str]]:
        fields = self.final_fields(f)
        rows = [[label, _field_text(fields.get(key)) or "—"] for key, label in _FIELD_ROWS]
        # The reply is a write too: show its exact text. Jira assigns the number on Create, so it reads SHOP-<n> until then.
        rows.append([f"Reply in {f.msg_id}", "Filed SHOP-<n>: https://northwind.jira.test/browse/SHOP-<n> (n = the new ticket's number)"])
        return rows

    def final_fields(self, f: Flow) -> dict[str, Any]:
        out = {name: fill.value for name, fill in f.match.fields.items()}
        params = f.match.to_proposal(f.answers).action.params  # asked fields are absent until answered; "(none)" -> ""
        out.update({k: v for k, v in params.items() if k in f.answers})
        if not out.get("summary"):
            text = str((self.messages.get(f.msg_id) or {}).get("text", "")).strip()
            out["summary"] = (text.split(".")[0] or text)[:80]
        if f.draft:  # the LLM's proposal replaces only these two; labels, component and priority stay with the recipe
            out["summary"], out["steps"] = f.draft["summary"], f.draft["description"]
        return out

    def _push(self, now: int, force: bool = False) -> None:
        view = self._build_view(now)
        if force or view != self._view:
            self._view = view
            for page in self.pages:
                try:
                    render(page, view)
                except Exception:
                    pass

    def _flash(self, text: str, ok: bool = True, ms: int = STATUS_MS, kind: str = "") -> None:
        self._status = (text, ok, self.now() + ms)
        self._status_kind = kind

    def _log_mode(self) -> None:
        digits = "".join(c if not c.isdigit() else "#" for c in self.reason)
        line = f"{self.mode}: {digits}"
        if line != self._last_logged:
            self._last_logged = line
            self.log(f"[mode] {self.mode}: {self.reason}")

    # --- status file for the menu bar ------------------------------------------------------------------------------
    def status_mode(self) -> str:
        f = self.flow
        if f is not None:
            return "ask" if f.stage == "ask" else "offer"
        if self.mode == "offer" and self.nudge is not None and self.nudge.mode is Mode.ASK:
            return "ask"
        return "offer" if self.mode == "offer" else "silent"

    def write_status(self, running: bool = True, force: bool = False) -> None:
        data = {"running": running, "pid": os.getpid(), "mode": self.status_mode() if running else "silent",
                "reason": self.reason if running else "Lychee is not running",
                "matched_runs": self.match.n_runs if (self.match and running) else 0,
                "recipes": len(self.recipes)}
        prev = self._status_written
        changed = prev is None or any(prev.get(k) != data[k] for k in data)
        t = time.monotonic()
        if not force and not changed and t - self._status_at < HEARTBEAT_S:
            return
        mode_changed = prev is None or prev.get("mode") != data["mode"] or prev.get("running") != running
        if not (force or mode_changed or t - self._status_at >= 1.0 or t - self._status_at >= HEARTBEAT_S):
            return  # reason texts carry changing seconds: rewrite at most once a second
        # (unchanged content is still rewritten every HEARTBEAT_S so `updated` stays fresh)
        self._status_written, self._status_at = dict(data), t
        data["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            self.status_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.status_file.with_name(self.status_file.name + ".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
            os.replace(tmp, self.status_file)
        except OSError as e:
            self.log(f"[status] {e}")

    def close(self) -> None:
        self.write_status(running=False, force=True)

    # --- the person's responses ------------------------------------------------------------------------------------
    def accept(self, t_ms: int | None = None, stage: str | None = None) -> None:
        """`stage` is the card the person saw when they accepted (offer | preview | reply). An accept for any other stage is stale
        (a double-click or held Tab queued it before the card changed): ignore it, so one press never confirms two writes."""
        f = self.flow
        if self._busy:
            return
        if stage != (f.stage if f is not None else "offer"):
            self.log(f"[accept] ignored: it was for the {stage!r} card, now {f.stage if f is not None else 'offer'!r}")
            return
        if f is not None:
            # A write needs the thread the person confirmed. "Open thread M-7" and Tab can arrive in one batch, before any
            # tick has noticed the switch: look at the channel now, and cancel (preview) or skip the reply (reply stage).
            self._read_slack()
            if self._switched_to and self._switched_to != f.msg_id:
                self._leave_flow(f, f"you opened {self._switched_to}")
                self._switched_to = None
                self.tick()
                return
            if f.stage == "preview":
                self._file_issue(f, t_ms)
            elif f.stage == "reply":
                self._send_reply(f, t_ms)
            return
        n = self.nudge
        if n is None or n.mode not in (Mode.OFFER, Mode.ASK) or self.match is None or self.focus is None:
            return
        if self.match_msg != self.focus:  # the focus moved after the last decision (same pump): decide again, accept nothing
            self.tick()
            return
        self.accepts += 1
        self._switched_to = None
        self.flow = Flow(self.focus, self.match, list(self.match.asks), text=str((self.messages.get(self.focus) or {}).get("text", "")))
        self.log(f"[accept] {self.focus}: {self.match.headline}")
        self._next_stage()
        self.tick()

    def _next_stage(self) -> None:
        f = self.flow
        f.stage = "ask" if f.match.missing(f.answers) else "preview"
        if f.stage == "preview" and not f.drafted:
            self._draft(f)

    def _draft(self, f: Flow) -> None:
        """The one LLM step: propose the summary and steps from the message. Runs after the person accepted the offer and
        answered the questions, once per flow; any failure leaves the deterministic fields in place."""
        f.drafted = True
        if self.drafter is None:
            return
        f.draft = self.drafter.draft(f.text)
        self.log(f"[llm] {f.msg_id}: {'drafted (' + f.draft['source'] + ')' if f.draft else 'no draft, deterministic fields'}")

    def answer(self, index: int) -> None:
        f = self.flow
        if self._busy or f is None or f.stage != "ask":
            return
        ask = f.open_ask()
        if ask is None or not 0 <= index < len(ask.options):
            return
        f.answers[ask.field] = ask.options[index]
        self.log(f"[answer] {f.msg_id}: {ask.field} = {ask.options[index]}")
        self._next_stage()
        self.tick()

    def dismiss(self) -> None:
        f = self.flow
        if self._busy:
            return
        if f is not None and f.stage == "reply":
            self._skip_reply(f, "you skipped it")
            return
        mid = f.msg_id if f is not None else (self.focus if self.mode == "offer" else None)
        if mid is None:
            return
        self.flow = None
        self.dismissals += 1
        self.dismissals_case[mid] = self.dismissals_case.get(mid, 0) + 1
        self.snoozed_at[mid] = self.now()
        self.log(f"[dismiss] {mid}: {self.dismissals_case[mid]} on this message")
        self.tick()

    def _progress_cb(self, text: str) -> None:
        self._busy = text
        self._push(self.now(), force=True)
        self.write_status()  # heartbeat: filing can take longer than the menu bar's stale limit in a slow headed run

    def _timed(self, busy: str, call: Callable[[], ExecResult], accepted_ms: int | None) -> ExecResult:
        """Run one executor write. `accepted_ms`: when Tab was pressed (page clock); the result's elapsed_s runs from there."""
        self._busy = busy
        self._push(self.now(), force=True)
        self._executing = True
        start = self.now()
        t_accept = accepted_ms if isinstance(accepted_ms, int) and 0 < start - accepted_ms < 10_000 else start
        try:
            result = call()
        finally:
            self._executing, self._busy = False, ""
            self._exec_window = (start, self.now())
        result.elapsed_s = max(result.elapsed_s, (self.now() - t_accept) / 1000)
        self.recorder.reset()  # Lychee's own run is not a demonstration
        return result

    def _cancel(self, f: Flow, why: str) -> None:
        self.flow = None
        self.snoozed_at[f.msg_id] = self.now()
        self.log(f"[cancel] {f.msg_id}: {why}")

    def _file_issue(self, f: Flow, accepted_ms: int | None = None) -> None:
        """First confirmed write: the Jira issue. The Slack reply waits for its own Tab (stage "reply")."""
        if f.match.missing(f.answers):  # never file with an unanswered question
            self._next_stage()
            self.tick()
            return
        now_text = str((self.messages.get(f.msg_id) or {}).get("text", ""))
        if f.text and now_text != f.text:  # the message under the flow changed: what was previewed is not what would be filed
            self._cancel(f, "the message changed since the preview")
            self._flash("Not done: the message changed; ask again", ok=False)
            self.tick()
            return
        result = self._timed("Filing…", lambda: self.executor.file_issue(f.msg_id, self.final_fields(f), self._progress_cb), accepted_ms)
        self.log(f"[exec] {f.msg_id}: jira {'OK' if result.ok else 'FAILED'}: {result.message} ({result.elapsed_s:.1f} s)")
        if result.ok:
            self.filed[f.msg_id] = result.ticket
            f.ticket, f.url, f.spent_s, f.stage = result.ticket, result.url, result.elapsed_s, "reply"
        elif result.ticket:  # created, then something failed: keep the key, mark it filed, offer undo, never re-offer
            self.filed[f.msg_id] = result.ticket
            self.flow = None
            self.results.append(result)
            self.undo_info = Undo(f.msg_id, result.ticket, "", self.now() + UNDO_MS)
            self._flash(result.message, ok=False)
        else:
            self._cancel(f, result.message)
            self._flash(f"Not done: {result.message}", ok=False)
        self.tick()

    def _send_reply(self, f: Flow, accepted_ms: int | None = None) -> None:
        """Second confirmed write: the Slack reply with the real key."""
        result = self._timed(f"Replying in {f.msg_id}…", lambda: self.executor.send_reply(f.msg_id, f.ticket, self._progress_cb), accepted_ms)
        result.elapsed_s += f.spent_s
        self.flow = None
        self.results.append(result)
        self.log(f"[exec] {f.msg_id}: slack {'OK' if result.ok else 'FAILED'}: {result.message} ({result.elapsed_s:.1f} s)")
        self.undo_info = Undo(f.msg_id, f.ticket, result.reply_id if result.ok else "", self.now() + UNDO_MS)
        if result.ok:
            self._flash(f"{result.message} · done in {result.elapsed_s:.1f} s")
        else:
            self._flash(result.message, ok=False)
        self.tick()

    def _skip_reply(self, f: Flow, why: str) -> None:
        """The ticket stays filed; no reply is sent; undo (delete the ticket) is offered."""
        self.flow = None
        r = ExecResult(True, f"Filed {f.ticket} · reply skipped", f.ticket, f.url, elapsed_s=f.spent_s)
        self.results.append(r)
        self.undo_info = Undo(f.msg_id, f.ticket, "", self.now() + UNDO_MS)
        self.log(f"[skip] {f.msg_id}: reply not sent ({why}); {f.ticket} stays filed")
        self._flash(r.message)
        self.tick()

    def _leave_flow(self, f: Flow, why: str) -> None:
        if f.stage == "reply":
            self._skip_reply(f, why)
        else:
            self._cancel(f, why)

    def undo(self) -> None:
        u = self.undo_info
        now = self.now()
        if u is None or now >= u.until_ms or self.flow is not None or self._busy:
            return
        self.undo_info = None
        self._executing = True
        start = now
        self._busy = "Undoing…"
        self._push(now, force=True)
        try:
            result = self.executor.undo(u.msg_id, u.ticket, u.reply_id)
        finally:
            self._executing, self._busy = False, ""
            self._exec_window = (start, self.now())
        self.recorder.reset()
        self.log(f"[undo] {u.msg_id}: {'OK' if result.ok else 'FAILED'}: {result.message}")
        if result.ok:
            self.filed.pop(u.msg_id, None)
            self._flash(result.message)
        else:
            self._flash(f"Not undone: {result.message}", ok=False)
        self.tick()
