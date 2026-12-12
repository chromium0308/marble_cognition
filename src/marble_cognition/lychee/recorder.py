"""Recorder: turns the live Slack/Jira event stream into one rollout + Recipe per demonstration.

A demonstration starts when a Slack thread is opened ("Open thread M-n"), runs through the Jira form
(Create issue, fields, Create, then an `observe` event "Created SHOP-n" from the runtime) and completes when
"Send reply" is clicked in Slack after a Reply that contains the ticket key. Opening a different thread
before the issue is created abandons the segment and starts a new one; once the ticket exists the run is
kept (a stray thread click does not lose it) and only a reply in the original thread completes it. A created
run is abandoned (`restarts += 1`) when the person starts a new one in another thread (Create issue there), when
a Created receipt with a different key arrives (the run is rebuilt from the latest Create issue click on the same
thread; a lone Create issue click only remembers its position), or when no completing reply arrives within CREATED_TIMEOUT_MS of event time, so one slip never blocks recording.
Thread ids are compared in canonical upper-case form (`m-2` == `M-2`); ticket keys match case-insensitively.

Provenance: `Recorder(provenance=...)` accepts only "synthetic" or "live". Live runs are labelled
`consented-human` in the rollouts because the demonstrator is a team member recording themselves on the
fictional Northwind workspace; the output goes to the git-ignored `out/` directory.
"""
from __future__ import annotations

import json
import logging
import math
import re
from dataclasses import dataclass, replace
from typing import Any

from .recipe import WORKFLOW_ID, Recipe

log = logging.getLogger(__name__)

APPS = ("slack", "jira")
TYPES = ("click", "type", "select", "focus", "blur", "observe")
RECORDED_TYPES = ("click", "type", "select", "observe")
JIRA_URL = "https://northwind.jira.test/browse/"
SLACK_URL = "https://northwind.slack.test/archives/bugs/"

_OPEN = re.compile(r"^open thread\s+([A-Za-z]+-\d+)$", re.I)
_COPY = re.compile(r"^copy link\s+([A-Za-z]+-\d+)$", re.I)
_MESSAGE = re.compile(r"^message\s+([A-Za-z]+-\d+)$", re.I)
_CREATED_RE = re.compile(r"^created\s+([A-Za-z][A-Za-z0-9]*-\d+)$", re.I)
_MSG_ID = re.compile(r"^[A-Za-z]+-\d+$")

_FIELDS = {
    "summary": "summary", "steps to reproduce": "steps", "component": "component",
    "labels": "labels", "priority": "priority", "slack link": "link",
}


def _norm(label: str) -> str:
    return re.sub(r"\s+", " ", label.strip().rstrip("*").strip()).casefold()


def _has_ref(text: str, ref: str, flags: int = 0) -> bool:
    """True when `ref` (ticket key or issue URL) occurs as a whole token: SHOP-1010 does not contain SHOP-101."""
    return bool(ref) and re.search(rf"(?<![\w-]){re.escape(ref)}(?![\w-])", text, flags) is not None


def _canon(mid: str) -> str:
    return mid.upper()


def _num(v: Any) -> int | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return int(round(v))


@dataclass(frozen=True)
class LiveEvent:
    """One event from the overlay: contract section 2."""

    app: str
    t_ms: int
    type: str
    target: str
    value: str | None = None
    x: int | None = None
    y: int | None = None
    msg_id: str | None = None

    @classmethod
    def from_raw(cls, raw: Any) -> "LiveEvent | None":
        """Normalise a raw dict; None when it is malformed (unknown app/type, no target, no time)."""
        if not isinstance(raw, dict):
            return None
        app, typ, target = raw.get("app"), raw.get("type"), raw.get("target")
        t = _num(raw.get("t_ms"))
        if app not in APPS or typ not in TYPES or t is None or t < 0:
            return None
        if not isinstance(target, str) or not target.strip():
            return None
        value = raw.get("value")
        value = value if isinstance(value, str) else None
        msg = raw.get("msg_id")
        msg = msg if isinstance(msg, str) and _MSG_ID.match(msg) else None
        return cls(app, t, typ, target.strip(), value, _num(raw.get("x")), _num(raw.get("y")), msg)


PROVENANCES = ("synthetic", "live")
CREATED_TIMEOUT_MS = 10 * 60 * 1000  # a created run with no completing reply this long is abandoned
LATE_EDIT_MS = 500  # a field edit this soon after the Create click is a flushed keystroke, not a rejected Create
_READ, _FILL, _CREATING, _CREATED = "reading", "filling", "creating", "created"


class _Segment:
    def __init__(self, msg_id: str, t0: int):
        self.msg_id, self.t0, self.stage = msg_id, t0, _READ
        self.events: list[dict[str, Any]] = []
        self.values: dict[str, str] = {}
        self.source: dict[str, Any] | None = None
        self.key = ""
        self.url = ""
        self.reply_text = ""
        self.reply_msg = ""  # thread the Reply text was typed in
        self.reply_ev: LiveEvent | None = None  # Reply typed before the receipt, recorded at Send time
        self.thread = msg_id  # thread currently open in Slack
        self.create_idx = -1
        self.create_t = 0  # event time of the Create click
        self.created_t = 0  # event time of the receipt
        self.other_open: LiveEvent | None = None  # another thread opened while created
        self.last_open: LiveEvent | None = None  # original thread reopened while created
        self.retake: list[LiveEvent] | None = None  # Jira events from the latest Create issue click while created


class Recorder:
    """Feed it LiveEvents (or raw dicts); `feed` returns a Recipe when a demonstration completes."""

    def __init__(self, viewport: tuple[int, int] = (1280, 800), provenance: str = "live",
                 rollout_id: str | None = None):
        if provenance not in PROVENANCES:
            raise ValueError(f"provenance must be one of {PROVENANCES}, got {provenance!r}")
        self.viewport = viewport
        self.provenance = provenance
        self._fixed_id = rollout_id
        self._seg: _Segment | None = None
        self._pending_source: dict[str, dict[str, Any]] = {}
        self.last_rollout: dict[str, Any] | None = None
        self.restarts = 0

    # -- public ------------------------------------------------------------------------------------
    @property
    def stage(self) -> str:
        """idle | reading | filling | creating | created (waiting for the reply)."""
        return self._seg.stage if self._seg else "idle"

    @property
    def source(self) -> dict[str, Any] | None:
        """The Slack message of the current segment, when the runtime told us about it."""
        return self._seg.source if self._seg else None

    def set_source(self, message: dict[str, Any]) -> None:
        """Hook for the runtime: the opened message {"msg_id","author","text","permalink"}."""
        if not isinstance(message, dict) or not message.get("msg_id"):
            return
        mid = _canon(str(message["msg_id"]))
        if self._seg and self._seg.msg_id == mid:
            self._seg.source = dict(message)
        else:
            self._pending_source[mid] = dict(message)

    def reset(self) -> None:
        self._seg = None

    def feed(self, event: "LiveEvent | dict[str, Any]") -> Recipe | None:
        ev = event if isinstance(event, LiveEvent) else LiveEvent.from_raw(event)
        if ev is None or ev.type in ("focus", "blur"):
            return None
        try:
            return self._feed(ev)
        except Exception:  # never let a bad event kill the live runtime
            log.warning("recorder dropped the segment on %r", ev, exc_info=True)
            self._seg = None
            return None

    # -- state machine -----------------------------------------------------------------------------
    def _feed(self, ev: LiveEvent) -> Recipe | None:
        if ev.msg_id:
            ev = replace(ev, msg_id=_canon(ev.msg_id))
        seg = self._seg
        if seg is not None and seg.stage == _CREATED and ev.t_ms - seg.created_t > CREATED_TIMEOUT_MS:
            self.restarts += 1
            log.info("recorder: %s created %d ms ago without a reply, abandoned", seg.msg_id,
                     ev.t_ms - seg.created_t)
            self._seg = None
        label, raw = _norm(ev.target), " ".join(ev.target.split())
        if ev.type == "observe" and (m := _MESSAGE.match(raw)):
            self._observe_message(ev, m.group(1))
            return None
        m_open = _OPEN.match(raw) if (ev.app == "slack" and ev.type == "click") else None
        if m_open:
            self._open_thread(ev, _canon(m_open.group(1)))
            return None
        seg = self._seg
        if seg is None:
            return None
        return self._slack(seg, ev, label) if ev.app == "slack" else self._jira(seg, ev, label)

    def _observe_message(self, ev: LiveEvent, mid: str) -> None:
        try:
            msg = json.loads(ev.value or "")
        except ValueError:
            return
        if isinstance(msg, dict):
            msg.setdefault("msg_id", mid)
            self.set_source(msg)

    def _open_thread(self, ev: LiveEvent, mid: str) -> None:
        seg = self._seg
        if seg is not None:
            if mid == seg.msg_id and seg.stage in (_READ, _FILL, _CREATING):
                seg.thread = mid
                return  # flipping back to Slack to copy the link: same run
            if mid == seg.msg_id and seg.stage == _CREATED:
                seg.thread, seg.other_open, seg.last_open = mid, None, ev
                self._record(seg, ev, "reply")
                return
            if seg.stage == _CREATED:  # ticket exists: keep the run, wait for the reply in the original thread
                seg.thread = mid
                seg.other_open = ev
                return
            self.restarts += 1
            log.info("recorder: %s abandoned, restarting on %s", seg.msg_id, mid)
        seg = self._seg = _Segment(mid, ev.t_ms)
        seg.source = self._pending_source.pop(mid, None)
        self._record(seg, ev, "read")

    def _slack(self, seg: _Segment, ev: LiveEvent, label: str) -> Recipe | None:
        thread = seg.thread
        if ev.msg_id:
            if label in ("reply", "send reply"):
                thread = ev.msg_id  # where this reply happened; only an Open thread click moves the run
            elif seg.stage == _CREATED:
                seg.thread = thread = ev.msg_id  # the runtime says which thread this event happened in
        in_thread = thread == seg.msg_id
        if ev.type == "type" and label == "reply":
            if in_thread:
                seg.reply_text, seg.reply_msg = ev.value or "", thread
                if seg.stage == _CREATED:
                    self._record(seg, ev, "reply")
                    seg.reply_ev = None
                else:
                    seg.reply_ev = ev  # typed before the receipt: kept, recorded when Send is clicked
            return None
        if seg.stage != _CREATED:
            m = _COPY.match(" ".join(ev.target.split()))
            if ev.type == "click" and m and _canon(m.group(1)) == seg.msg_id:
                self._record(seg, ev, "read")
            return None
        if ev.type == "click" and label == "send reply" and in_thread:
            if seg.reply_ev is not None:
                self._record(seg, seg.reply_ev, "reply")
                seg.reply_ev = None
            self._record(seg, ev, "reply")
            text = seg.reply_text if seg.reply_msg == seg.msg_id else ""
            if _has_ref(text, seg.key, re.I) or _has_ref(text, seg.url):
                return self._finish(seg)
        return None

    def _jira(self, seg: _Segment, ev: LiveEvent, label: str) -> Recipe | None:
        if seg.stage == _CREATED:
            if ev.type == "click" and label == "create issue":
                if seg.thread != seg.msg_id:  # started in another thread: that is a new run
                    return self._restart_created(seg, ev, label)
                seg.retake = [ev]  # same thread: only remember it; the receipt decides whether it was a retake
            elif seg.retake is not None and ev.type in ("click", "type", "select"):
                seg.retake.append(ev)
            m = _CREATED_RE.match(label) if ev.type == "observe" else None
            if m and m.group(1).upper() != seg.key:  # a different ticket: the run is rebuilt or abandoned
                return self._rebuild_from_retake(seg, ev, label)
            return None
        if ev.type == "observe":
            m = _CREATED_RE.match(label)
            if m and seg.stage == _CREATING:  # a receipt only counts right after a Create click
                seg.key = m.group(1).upper()
                seg.url = ev.value if (ev.value or "").startswith("http") else JIRA_URL + seg.key
                seg.stage, seg.created_t = _CREATED, ev.t_ms
                self._record(seg, ev, "create")
            return None
        if ev.type == "click":
            if label == "create issue" and seg.stage == _READ:
                seg.stage = _FILL
                self._record(seg, ev, "open")
            elif label == "create" and (seg.stage == _FILL or (
                    seg.stage == _CREATING and ev.t_ms - seg.create_t > LATE_EDIT_MS)):
                if seg.stage == _CREATING:
                    del seg.events[seg.create_idx:]  # the earlier Create was rejected (no toast): this click replaces it
                seg.stage = _CREATING
                seg.create_idx, seg.create_t = len(seg.events), ev.t_ms
                self._record(seg, ev, "create")
            elif label == "cancel" and seg.stage != _READ:
                seg.events = [e for e in seg.events if e["node_id"] == "read"]
                seg.values.clear()
                seg.stage, seg.create_idx = _READ, -1
            return None
        key = _FIELDS.get(label)
        if key is None or ev.type not in ("type", "select"):
            return None
        if seg.stage == _CREATING and ev.t_ms - seg.create_t > LATE_EDIT_MS:
            del seg.events[seg.create_idx:]  # Create was rejected (no toast came): drop that click, keep editing
            seg.create_idx = -1
            seg.stage = _FILL
        elif seg.stage != _CREATING:
            seg.stage = _FILL
        seg.values[key] = ev.value or ""
        self._record(seg, ev, "priority" if key == "priority" else "fill")
        return None

    def _rebuild_from_retake(self, seg: _Segment, ev: LiveEvent, label: str) -> Recipe | None:
        """A Created receipt with a new key: rebuild the run from the latest Create issue click, same source."""
        self.restarts += 1
        if not seg.retake:
            log.info("recorder: %s created but a second ticket appeared, abandoned", seg.msg_id)
            self._seg = None
            return None
        log.info("recorder: %s retaken, rebuilt from the latest Create issue click", seg.msg_id)
        opener = seg.last_open or LiveEvent("slack", seg.retake[0].t_ms, "click", f"Open thread {seg.msg_id}",
                                            msg_id=seg.msg_id)
        new = self._seg = _Segment(seg.msg_id, opener.t_ms)
        new.source = seg.source
        self._record(new, opener, "read")
        for e in seg.retake:
            self._jira(new, e, _norm(e.target))
        return self._jira(new, ev, label)

    def _restart_created(self, seg: _Segment, ev: LiveEvent, label: str) -> Recipe | None:
        """A new run starts while an unfinished created run waits for its reply: abandon it, follow the open thread."""
        mid = seg.thread
        opener = (seg.other_open if mid != seg.msg_id else seg.last_open) or LiveEvent("slack", ev.t_ms, "click", f"Open thread {mid}", msg_id=mid)
        self.restarts += 1
        log.info("recorder: %s created but never replied, abandoned for new run on %s", seg.msg_id, mid)
        new = self._seg = _Segment(mid, opener.t_ms)
        new.source = self._pending_source.pop(mid, None) or (seg.source if mid == seg.msg_id else None)
        self._record(new, opener, "read")
        return self._jira(new, ev, label)

    def _record(self, seg: _Segment, ev: LiveEvent, node: str) -> None:
        rec = {"app": ev.app, "type": ev.type, "target": ev.target, "value": ev.value, "node_id": node,
               "t": ev.t_ms, "x": ev.x, "y": ev.y}
        last = seg.events[-1] if seg.events else None
        if (last and ev.type in ("type", "select") and (last["app"], last["type"], last["target"])
                == (ev.app, ev.type, ev.target)):
            seg.events[-1] = rec  # keystroke-level duplicates: keep the latest value
        else:
            seg.events.append(rec)

    # -- output ------------------------------------------------------------------------------------
    def _finish(self, seg: _Segment) -> Recipe:
        w, h = self.viewport
        events, prev = [], 0
        for e in seg.events:
            t = max(prev, e["t"] - seg.t0)
            prev = t
            out: dict[str, Any] = {"t_ms": t, "node_id": e["node_id"], "target": e["target"], "type": e["type"],
                                   "app": e["app"], "value": e["value"]}
            if e["type"] == "click":
                x, y = e["x"], e["y"]
                out["x"] = min(max(x if x is not None else w // 2, 0), w - 1)
                out["y"] = min(max(y if y is not None else h // 2, 0), h - 1)
            events.append(out)
        src = dict(seg.source or {})
        src.setdefault("msg_id", seg.msg_id)
        src.setdefault("author", "")
        src.setdefault("text", "")
        v = seg.values
        link = v.get("link", "") or src.get("permalink") or ""
        src.setdefault("permalink", link)
        labels = list(dict.fromkeys(s.strip().lower() for s in v.get("labels", "").split(",") if s.strip()))
        fields = {"summary": v.get("summary", "").strip(), "steps": v.get("steps", "").strip(),
                  "component": v.get("component", "").strip(), "labels": labels,
                  "priority": v.get("priority", "").strip(), "link": link}
        rollout = {
            "version": 1, "workflow_id": WORKFLOW_ID,
            "rollout_id": self._fixed_id or f"live-{seg.t0}-{seg.msg_id.lower()}",
            "provenance": "synthetic" if self.provenance == "synthetic" else "consented-human",
            "recording": None, "viewport": {"width": w, "height": h}, "events": events,
            "source": src,
            "result": {"ticket": seg.key, "url": seg.url, "fields": fields, "reply": seg.reply_text},
        }
        self.last_rollout = rollout
        self._seg = None
        return Recipe.from_rollout(rollout)
