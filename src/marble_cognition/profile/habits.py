"""Habits (docs/LEARN_THE_RULE.md 5.8 #5), lite and pure: things a person always does the same way that are not branch
decisions. Today one kind: how they sign off a reminder.

A habit needs >= MIN_CASES consistent verified cases and no counter-example in the last RECENT. Habits fill action
params (the reminder's sign-off); they never pick a branch. Each is listed in "what you know about me" and can be
forgotten. Fed by review outcomes (Merge, Check out, in browser/runtime.py) through ``signals``.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from ..models import Action

MIN_CASES = 3
RECENT = 5
KEEP = 10
SIGN_OFF = "reminder.sign_off"


def _blocks(body: str) -> list[str]:
    return [b.strip() for b in body.replace("\r\n", "\n").split("\n\n") if b.strip()]


def sign_off_of(body: str) -> str | None:
    """The closing block of a reminder ("Kind regards,\\nAccounts"), if it looks like one (1-3 short lines, after a body)."""
    blocks = _blocks(body or "")
    if len(blocks) < 2:
        return None
    last = blocks[-1]
    return last if len(last.splitlines()) <= 3 and len(last) <= 60 else None


def signals(action: Action | None) -> list[tuple[str, str]]:
    """(habit key, value) pairs a *completed, verified* action teaches."""
    if action is None or action.kind != "draft_reminder":
        return []
    s = sign_off_of(action.params.get("body", ""))
    return [(SIGN_OFF, s)] if s else []


@dataclass
class HabitBook:
    seen: dict[str, list[str]] = field(default_factory=dict)  # key -> values from completed cases, newest last

    def observe(self, key: str, value: str) -> None:
        vals = self.seen.setdefault(key, [])
        vals.append(value)
        del vals[:-KEEP]

    def get(self, key: str) -> str | None:
        vals = self.seen.get(key) or []
        if not vals:
            return None
        v = vals[-1]
        return v if vals.count(v) >= MIN_CASES and all(x == v for x in vals[-RECENT:]) else None

    def habits(self) -> dict[str, str]:
        return {k: v for k in self.seen if (v := self.get(k)) is not None}

    def forget(self, key: str) -> bool:
        return self.seen.pop(key, None) is not None

    def to_json(self) -> dict:
        return {"seen": self.seen}

    @classmethod
    def from_json(cls, d: dict) -> "HabitBook":
        seen = d.get("seen") if isinstance(d, dict) else None
        return cls({str(k): [str(x) for x in v] for k, v in (seen or {}).items() if isinstance(v, list)})

    def rows(self) -> list[dict]:
        return [{"kind": "habit", "key": k,
                 "text": f"You close reminders with \"{v.replace(chr(10), ' / ')}\" (habit, {self.seen[k].count(v)} cases)"}
                for k, v in self.habits().items()]


def apply_habits(book: HabitBook | None, action: Action) -> tuple[Action, str | None]:
    """The action with the person's habits filled in, and a note saying which habit did it (None if none applied)."""
    if book is None or action.kind != "draft_reminder":
        return action, None
    want = book.get(SIGN_OFF)
    body = action.params.get("body", "")
    have = sign_off_of(body)
    if want is None or have is None or have == want:
        return action, None
    blocks = _blocks(body)
    blocks[-1] = want
    note = f"habit: you close reminders with \"{want.replace(chr(10), ' / ')}\""
    return replace(action, params={**action.params, "body": "\n\n".join(blocks)}), note
