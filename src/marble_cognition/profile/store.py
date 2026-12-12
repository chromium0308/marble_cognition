"""Profile store (docs/LEARN_THE_RULE.md 5.8 #1): one folder per fictional person under data/profiles/<user_id>/.

    data/profiles/<user_id>/profile.json   {"user_id", "name", "rules": [...]}
    data/profiles/<user_id>/rhythm.json    {"between_steps_ms": [...], "typing_burst_gap_ms": [...]}

Writes are atomic (temp file + os.replace). Folders are separate, so nothing can leak between people. `forget_me`
removes the whole folder.

API for E3 (fill in the gaps) and the runtime:
    store = ProfileStore()                       # data/profiles
    p = store.load("alex")                       # UserProfile (raises ProfileNotFound)
    p.thresholds()                               # rhythm.Thresholds: .walked_off_ms, .idle_before_offer_ms, ...
    p.walked_off_ms                              # shortcut
    p.policy_config()                            # PolicyConfig for QuietPolicy
    p.decider(base_decider)                      # base + this person's rules (PersonalDecider)
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ..policy import PolicyConfig
from .habits import HabitBook
from .rhythm import Rhythm, Thresholds, thresholds
from .rules import PersonalDecider, PersonalRule

PROFILES_DIR = Path(__file__).resolve().parents[3] / "data" / "profiles"
_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
DEFAULT_USER = "default"


class ProfileNotFound(KeyError):
    pass


def valid_id(user_id: str) -> bool:
    return bool(_ID.match(user_id or ""))


@dataclass
class UserProfile:
    user_id: str
    name: str
    rules: list[PersonalRule] = field(default_factory=list)
    rhythm: Rhythm = field(default_factory=Rhythm)
    habits: HabitBook = field(default_factory=HabitBook)  # what review outcomes taught (profile/habits.py)

    # --- what the rest of the system reads -----------------------------------------------------------------------
    def thresholds(self) -> Thresholds:
        return thresholds(self.rhythm)

    @property
    def walked_off_ms(self) -> int:
        return self.thresholds().walked_off_ms

    def policy_config(self, base: PolicyConfig | None = None) -> PolicyConfig:
        return self.thresholds().policy_config(base)

    def decider(self, base) -> PersonalDecider:
        return PersonalDecider(base, lambda: self.rules)

    # --- "What you know about me" -------------------------------------------------------------------------------
    def know(self) -> list[dict]:
        """Rows for the panel: {kind, key, text}. Each can be forgotten."""
        rows = [{"kind": "rule", "key": r.id, "text": f"{r.say} (your rule, from {r.source})"} for r in self.rules]
        t = self.thresholds()
        if self.rhythm.between_steps_ms or self.rhythm.typing_burst_gap_ms:
            tag = "learned" if t.learned_pace else "still learning"
            rows.append({"kind": "rhythm", "key": "rhythm", "text": (
                f"Pause before an offer: {t.idle_before_offer_ms / 1000:.1f} s; typing quiet: "
                f"{t.typing_quiet_ms / 1000:.1f} s; walked off after {t.walked_off_ms / 1000:.0f} s "
                f"({tag}, {len(self.rhythm.between_steps_ms)} steps)")})
        return rows + self.habits.rows()

    def forget(self, kind: str, key: str = "") -> bool:
        if kind == "rule":
            n = len(self.rules)
            self.rules = [r for r in self.rules if r.id != key]
            return len(self.rules) != n
        if kind == "rhythm":
            had = self.rhythm.samples > 0
            self.rhythm = Rhythm()
            return had
        if kind == "habit":
            return self.habits.forget(key)
        return False

    def to_json(self) -> dict:
        return {"user_id": self.user_id, "name": self.name, "rules": [r.to_json() for r in self.rules]}


class ProfileStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else PROFILES_DIR

    def path(self, user_id: str) -> Path:
        if not valid_id(user_id):
            raise ValueError(f"bad profile id {user_id!r}")
        return self.root / user_id

    def list_users(self) -> list[str]:
        if not self.root.is_dir():
            return []
        return sorted(p.name for p in self.root.iterdir() if p.is_dir() and valid_id(p.name) and (p / "profile.json").exists())

    def exists(self, user_id: str) -> bool:
        return valid_id(user_id) and (self.root / user_id / "profile.json").exists()

    def load(self, user_id: str) -> UserProfile:
        if not self.exists(user_id):
            raise ProfileNotFound(user_id)
        d = self.path(user_id)
        meta = json.loads((d / "profile.json").read_text(encoding="utf-8"))
        rules = [PersonalRule(str(r["id"]), str(r["kind"]), str(r.get("say", "")), str(r.get("source", "")))
                 for r in meta.get("rules", [])]
        rhythm = Rhythm()
        if (d / "rhythm.json").exists():
            rhythm = Rhythm.from_json(json.loads((d / "rhythm.json").read_text(encoding="utf-8")))
        habits = HabitBook()
        if (d / "habits.json").exists():
            habits = HabitBook.from_json(json.loads((d / "habits.json").read_text(encoding="utf-8")))
        return UserProfile(user_id, str(meta.get("name") or user_id), rules, rhythm, habits)

    def save(self, p: UserProfile) -> None:
        d = self.path(p.user_id)
        d.mkdir(parents=True, exist_ok=True)
        _atomic_write(d / "profile.json", p.to_json())
        _atomic_write(d / "rhythm.json", p.rhythm.to_json())
        _atomic_write(d / "habits.json", p.habits.to_json())

    def create_new_person(self) -> UserProfile:
        """A blank profile (no rules, no rhythm): defaults everywhere. Ids person-1, person-2, ..."""
        n = 1
        while self.exists(f"person-{n}") or (self.root / f"person-{n}").exists():
            n += 1
        p = UserProfile(f"person-{n}", f"New person {n}")
        self.save(p)
        return p

    def forget_me(self, user_id: str) -> bool:
        """Delete the whole folder. True if there was one."""
        d = self.path(user_id)
        if not d.exists():
            return False
        shutil.rmtree(d)
        return True


def _atomic_write(path: Path, data: dict) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
