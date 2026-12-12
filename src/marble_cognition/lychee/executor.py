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
    refused: bool = False  # nothing was written because the person has unsent work in the way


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
    # Two writes, two confirmations: `file_issue` (Jira) and, after the person confirms the real key, `send_reply` (Slack).
    def _form_has_content(self) -> bool:
        """The open Jira form holds the person's work: typed text, or a Component/Priority other than the form's default."""
        return bool(self.jira.evaluate(
            "() => { const f = document.getElementById('create-form'); return !!f && !f.hidden && "
            "(['summary','steps','labels','link'].some(id => (document.getElementById(id) || {value: ''}).value.trim() !== '') || "
            "['component','priority'].some(id => (document.getElementById(id) || {selectedIndex: 0}).selectedIndex > 0)); }"))

    def _draft(self, msg_id: str) -> str:
        try:
            return str(self.slack.evaluate("id => (window.__slack && window.__slack.draft) ? window.__slack.draft(id) : ''", msg_id) or "").strip()
        except Exception:
            return ""

    def check_clear(self, msg_id: str) -> str:
        """Why Lychee must not start (empty string = clear): it never destroys the person's unsent work."""
        if self._form_has_content():
            return "You have a half-filled Jira form; Lychee won't discard it"
        if self._draft(msg_id):
            return f"You have an unsent draft in {msg_id}; Lychee won't overwrite it"
        return ""

    def file_issue(self, msg_id: str, fields: dict[str, Any], progress: Callable[[str], None] = lambda _t: None) -> ExecResult:
        """Create the Jira issue and verify it on screen. On a failure after Create the result still carries the key."""
        t0 = time.monotonic()
        refusal = self.check_clear(msg_id)
        if refusal:
            return ExecResult(False, refusal, refused=True)
        self._guard(True)
        step, key, url = "start", "", ""
        try:
            j, to = self.jira, self.timeout_ms
            progress("Filing…")
            step = "open the form"
            j.get_by_role("button", name="Create issue", exact=True).click(timeout=to)
            j.locator("#create-form").wait_for(state="visible", timeout=to)
            self._pause(j)
            for label, k in (("Summary", "summary"), ("Steps to reproduce", "steps")):
                step = f"fill {label}"
                j.get_by_label(label, exact=True).fill(_field_text(fields.get(k)), timeout=to)
                self._pause(j)
            for label, k in (("Component", "component"), ("Priority", "priority")):
                if fields.get(k):
                    step = f"choose {label}"
                    try:
                        j.get_by_label(label, exact=True).select_option(label=_field_text(fields[k]), timeout=to)
                    except Exception:  # the option is not there (or never settles): refuse like a pick that did not take
                        self._abandon_form(j)
                        return ExecResult(False, f"Couldn't set {label} to {_field_text(fields[k])} \u2014 not filing", refused=True,
                                          elapsed_s=time.monotonic() - t0)
                    self._pause(j)
            for label, k in (("Labels", "labels"), ("Slack link", "link")):
                step = f"fill {label}"
                j.get_by_label(label, exact=True).fill(_field_text(fields.get(k)), timeout=to)
            self._pause(j)
            step = "verify the choices"
            for label, k in (("Component", "component"), ("Priority", "priority")):
                want = _field_text(fields.get(k)) if fields.get(k) else ""
                if not want:
                    continue
                got = j.get_by_label(label, exact=True).evaluate(
                    "el => el.selectedOptions.length ? el.selectedOptions[0].label.trim() : ''", timeout=to)
                if str(got).strip() != want.strip():
                    self._abandon_form(j)
                    return ExecResult(False, f"Couldn't set {label} to {want} (it shows {got or 'nothing'}) \u2014 not filing",
                                      refused=True, elapsed_s=time.monotonic() - t0)
            step = "click Create"
            j.get_by_role("button", name="Create", exact=True).click(timeout=to)

            step = "verify the toast"
            toast = j.locator("#toast")
            toast.wait_for(state="visible", timeout=to)
            m = _CREATED.search(toast.inner_text(timeout=to))
            if not m:
                return ExecResult(False, f"Jira did not confirm the ticket: {toast.inner_text()!r}", elapsed_s=time.monotonic() - t0)
            key = m.group(1)
            url = JIRA_BROWSE + key
            step = "verify the row"
            row = j.locator(f'tr[data-key="{key}"]')
            row.wait_for(state="visible", timeout=to)
            row_text = " ".join(row.inner_text(timeout=to).split())
            want = str(fields.get("summary") or "")
            if want and want not in row_text:
                return ExecResult(False, f"{key} created, but its summary differs: {row_text!r}", ticket=key, url=url, elapsed_s=time.monotonic() - t0)
            self._pause(j)
            return ExecResult(True, f"Filed {key}", key, url, elapsed_s=time.monotonic() - t0)
        except Exception as e:  # a missing control or a timeout: report it (keeping the key if Create already ran), never crash
            msg = f"stopped at '{step}': {type(e).__name__}: {str(e).splitlines()[0][:160]}"
            return ExecResult(False, f"{key} created, but {msg}" if key else msg, ticket=key, url=url, elapsed_s=time.monotonic() - t0)
        finally:
            self._guard(False)

    def _abandon_form(self, j) -> None:
        """A refused filing leaves no half-filled form behind (that would block the next try)."""
        try:
            j.locator("#cancel").click(timeout=self.timeout_ms)
        except Exception:
            pass

    def send_reply(self, msg_id: str, key: str, progress: Callable[[str], None] = lambda _t: None) -> ExecResult:
        """Reply `Filed <key>: <url>` in the message's thread and verify it is visible. Never overwrites a draft."""
        t0 = time.monotonic()
        url = JIRA_BROWSE + key
        draft = self._draft(msg_id)
        if draft:
            return ExecResult(False, f"{key} created, reply not sent: you have an unsent draft in {msg_id}; Lychee won't overwrite it",
                              ticket=key, url=url, refused=True)
        self._guard(True)
        step = "start"
        had_focus = self._remember_focus(self.slack)  # CONTRACT section 4: the person's caret is never touched
        try:
            s, to = self.slack, self.timeout_ms
            progress(f"Replying in {msg_id}…")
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
                return ExecResult(False, f"{key} created, but the reply is not visible in the thread for {msg_id}", ticket=key, url=url,
                                  elapsed_s=time.monotonic() - t0)
            rid = shown.get_attribute("data-reply-id", timeout=to) or ""
            return ExecResult(True, f"Filed {key} · replied in thread", key, url, rid, reply, time.monotonic() - t0)
        except Exception as e:
            return ExecResult(False, f"{key} created, reply failed: stopped at '{step}': {type(e).__name__}: {str(e).splitlines()[0][:120]}",
                              ticket=key, url=url, elapsed_s=time.monotonic() - t0)
        finally:
            if had_focus is not None:
                self._restore_focus(self.slack)
            self._guard(False)

    @staticmethod
    def _remember_focus(page) -> bool | None:
        """Note which element the person had focused (None if the page cannot be asked). Lychee's own clicks move focus
        (the desk focuses Reply when a thread opens and the Send button keeps it); `_restore_focus` puts it back."""
        try:
            return bool(page.evaluate("""() => {
                const a = document.activeElement;
                const real = a && a !== document.body && a !== document.documentElement && a.tagName !== "LYCHEE-OVERLAY";
                window.__lycheeFocus = real ? { el: a, id: a.id || "" } : null;
                return !!real;
            }"""))
        except Exception:
            return None

    @staticmethod
    def _restore_focus(page) -> None:
        """Give the caret back to what had it before the write; if nothing had it, blur to body. Never leave focus on a
        button the executor clicked: it is not a text control, so a stray `u` / Ctrl+Z would undo the confirmed write."""
        try:
            page.evaluate("""() => {
                const f = window.__lycheeFocus; window.__lycheeFocus = null;
                const el = f && f.el && f.el.isConnected ? f.el : (f && f.id ? document.getElementById(f.id) : null);
                if (el && typeof el.focus === "function") el.focus({ preventScroll: true });
                else if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
            }""")
        except Exception:
            pass

    def file_ticket(self, msg_id: str, fields: dict[str, Any], progress: Callable[[str], None] = lambda _t: None) -> ExecResult:
        """Both writes back to back (scripts and tests only; the live runtime confirms each one separately)."""
        a = self.file_issue(msg_id, fields, progress)
        if not a.ok:
            return a
        b = self.send_reply(msg_id, a.ticket, progress)
        b.elapsed_s += a.elapsed_s
        return b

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
            what = f"the reply and {ticket}" if reply_id else ticket
            return ExecResult(True, f"Undone: deleted {what}", ticket, elapsed_s=time.monotonic() - t0)
        except Exception as e:
            return ExecResult(False, f"undo stopped at '{step}': {type(e).__name__}: {str(e).splitlines()[0][:160]}", ticket=ticket, elapsed_s=time.monotonic() - t0)
        finally:
            self._guard(False)
