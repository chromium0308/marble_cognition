"""Lychee executor: files the ticket and replies in the thread by driving the two desks through their UI only.

Everything goes through accessible names (buttons by text, fields by label), the way a person would do it, and every
step is verified on screen. The overlay is told to ignore these clicks (`set_exec`) so they are never recorded as a
demonstration.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from typing import Any, Callable

from .overlay import set_exec

JIRA_BROWSE = "https://northwind.jira.test/browse/"
_CREATED = re.compile(r"Created\s+([A-Z][A-Z0-9]*-\d+)")


@dataclass
class ExecResult:
    ok: bool
    message: str
    ticket: str = ""
    url: str = ""
    reply_id: str = ""
    reply_text: str = ""
    elapsed_s: float = 0.0


def _field_text(v: Any) -> str:
    return ", ".join(map(str, v)) if isinstance(v, (list, tuple)) else str(v or "")


class Executor:
    def __init__(self, slack, jira, slow_ms: int = 0, timeout_ms: int = 5000):
        self.slack, self.jira, self.slow_ms, self.timeout_ms = slack, jira, slow_ms, timeout_ms

    # -- plumbing ----------------------------------------------------------------------------------------------------
    def _pause(self, page) -> None:
        if self.slow_ms:
            page.wait_for_timeout(self.slow_ms)

    def _guard(self, on: bool) -> None:
        for page in (self.slack, self.jira):
            try:
                set_exec(page, on)
            except Exception:
                pass

    # -- file --------------------------------------------------------------------------------------------------------
    def file_ticket(self, msg_id: str, fields: dict[str, Any], progress: Callable[[str], None] = lambda _t: None) -> ExecResult:
        t0 = time.monotonic()
        self._guard(True)
        step = "start"
        try:
            j, s, to = self.jira, self.slack, self.timeout_ms
            progress("Filing…")
            step = "open the form"
            if j.locator("#create-form").is_visible():
                j.get_by_role("button", name="Cancel", exact=True).click(timeout=to)  # start from a clean form
            j.get_by_role("button", name="Create issue", exact=True).click(timeout=to)
            j.locator("#create-form").wait_for(state="visible", timeout=to)
            self._pause(j)
            for label, key in (("Summary", "summary"), ("Steps to reproduce", "steps")):
                step = f"fill {label}"
                j.get_by_label(label, exact=True).fill(_field_text(fields.get(key)), timeout=to)
                self._pause(j)
            for label, key in (("Component", "component"), ("Priority", "priority")):
                if fields.get(key):
                    step = f"choose {label}"
                    j.get_by_label(label, exact=True).select_option(label=_field_text(fields[key]), timeout=to)
                    self._pause(j)
            for label, key in (("Labels", "labels"), ("Slack link", "link")):
                step = f"fill {label}"
                j.get_by_label(label, exact=True).fill(_field_text(fields.get(key)), timeout=to)
            self._pause(j)
            step = "click Create"
            j.get_by_role("button", name="Create", exact=True).click(timeout=to)

            step = "verify the toast"
            toast = j.locator("#toast")
            toast.wait_for(state="visible", timeout=to)
            m = _CREATED.search(toast.inner_text(timeout=to))
            if not m:
                return ExecResult(False, f"Jira did not confirm the ticket: {toast.inner_text()!r}", elapsed_s=time.monotonic() - t0)
            key = m.group(1)
            step = "verify the row"
            row = j.locator(f'tr[data-key="{key}"]')
            row.wait_for(state="visible", timeout=to)
            row_text = " ".join(row.inner_text(timeout=to).split())
            want = str(fields.get("summary") or "")
            if want and want not in row_text:
                return ExecResult(False, f"{key} is listed but its summary differs: {row_text!r}", ticket=key, elapsed_s=time.monotonic() - t0)
            url = JIRA_BROWSE + key
            self._pause(j)

            progress(f"Filed {key} · replying in the thread…")
            step = "open the thread"
            s.get_by_role("button", name=f"Open thread {msg_id}", exact=True).click(timeout=to)
            s.locator("#thread").wait_for(state="visible", timeout=to)
            reply = f"Filed {key}: {url}"
            step = "type the reply"
            s.get_by_label("Reply", exact=True).fill(reply, timeout=to)
            self._pause(s)
            step = "send the reply"
            s.get_by_role("button", name="Send reply", exact=True).click(timeout=to)
            step = "verify the reply"
            shown = s.locator("#thread .reply", has_text=key).last
            shown.wait_for(state="visible", timeout=to)
            if reply not in " ".join(shown.inner_text(timeout=to).split()):
                return ExecResult(False, f"the reply is not visible in the thread for {msg_id}", ticket=key, url=url, elapsed_s=time.monotonic() - t0)
            rid = shown.get_attribute("data-reply-id", timeout=to) or ""
            return ExecResult(True, f"Filed {key} · replied in thread", key, url, rid, reply, time.monotonic() - t0)
        except Exception as e:  # a missing control or a timeout: report it, never crash the loop
            return ExecResult(False, f"stopped at '{step}': {type(e).__name__}: {str(e).splitlines()[0][:160]}", elapsed_s=time.monotonic() - t0)
        finally:
            self._guard(False)

    # -- undo --------------------------------------------------------------------------------------------------------
    def undo(self, msg_id: str, ticket: str, reply_id: str) -> ExecResult:
        t0 = time.monotonic()
        self._guard(True)
        step = "start"
        try:
            s, j, to = self.slack, self.jira, self.timeout_ms
            if reply_id:
                step = "open the thread"
                s.get_by_role("button", name=f"Open thread {msg_id}", exact=True).click(timeout=to)
                step = f"delete reply {reply_id}"
                s.get_by_role("button", name=f"Delete reply {reply_id}", exact=True).click(timeout=to)
                s.locator(f'#thread .reply[data-reply-id="{reply_id}"]').wait_for(state="detached", timeout=to)
                self._pause(s)
            if ticket:
                step = f"delete {ticket}"
                j.get_by_role("button", name=f"Delete {ticket}", exact=True).click(timeout=to)
                j.locator(f'tr[data-key="{ticket}"]').wait_for(state="detached", timeout=to)
            return ExecResult(True, f"Undone: deleted the reply and {ticket}", ticket, elapsed_s=time.monotonic() - t0)
        except Exception as e:
            return ExecResult(False, f"undo stopped at '{step}': {type(e).__name__}: {str(e).splitlines()[0][:160]}", ticket=ticket, elapsed_s=time.monotonic() - t0)
        finally:
            self._guard(False)
