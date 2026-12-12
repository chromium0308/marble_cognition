"""Profile store (docs/LEARN_THE_RULE.md 5.8 #1): one folder per fictional person under data/profiles/<user_id>/.

    data/profiles/<user_id>/profile.json   {"user_id", "name", "rules": [...]}   rules are learned from demos.json
    data/profiles/<user_id>/rhythm.json    {"between_steps_ms": [...], "typing_burst_gap_ms": [...]}
    data/profiles/<user_id>/demos.json     [{"case_id", "name", "reply", "today", "kind", "date"}, ...]  taught actions
    data/profiles/<user_id>/outcomes.json  [{"case_id", "kind", "default", "final"}, ...]  completed cases (habits)

Writes are atomic (temp file + os.replace). Folders are separate, so nothing can leak between people. `forget_me`
removes the whole folder.

API for E3 (fill in the gaps) and the runtime:
    store = ProfileStore()                       # data/profiles
    p = store.load("alex")                       # UserProfile (raises ProfileNotFound)
    p.thresholds()                               # rhythm.Thresholds: .walked_off_ms, .idle_before_offer_ms, ...
    p.walked_off_ms                              # shortcut
    p.policy_config()                            # PolicyConfig for QuietPolicy
    p.decider(base_decider)                      # pinned stops -> this person's rules + habits -> team (layers.py)
    p.learn(base_decider)                        # relearn rules from demos.json (verifier-checked); returns rejections
    store.forget_me("alex", ledger=ledger)       # folder gone; ledger (L7 seam) reset for that user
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
from .habits import KEEP, Habit, Outcome, forget_habit, mine_habits
from .layers import TrustLedgerLike
from .learned import Demo, Rejection, learn_personal_rules
from .rhythm import Rhythm, Thresholds, thresholds
from .rules import PersonalDecider, PersonalRule
from .verify import verify_rule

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
    demos: list[Demo] = field(default_factory=list)  # what they taught (synthetic in the seeded profiles)
    outcomes: list[Outcome] = field(default_factory=list)  # completed cases: habits are mined from these

    # --- what the rest of the system reads -----------------------------------------------------------------------
    def thresholds(self) -> Thresholds:
        return thresholds(self.rhythm)

    @property
    def walked_off_ms(self) -> int:
        return self.thresholds().walked_off_ms

    def policy_config(self, base: PolicyConfig | None = None) -> PolicyConfig:
        return self.thresholds().policy_config(base)

    def habits(self) -> list[Habit]:
        return mine_habits(self.outcomes)

    def decider(self, base) -> PersonalDecider:
        return PersonalDecider(base, lambda: self.rules, self.habits)

    def learn(self, base_decider) -> list[Rejection]:
        """(Re)learn this person's rules from their demos, keep only the ones the verifier accepts. Returns what was
        rejected and why (also pinned-stop demos)."""
        learned, rejected = learn_personal_rules(self.demos, base_decider)
        keep = []
        for r in learned:
            v = verify_rule(r, self.demos, base_decider)
            if v.ok:
                keep.append(r)
            else:
                rejected.append(Rejection(r.id, "; ".join(v.reasons)))
        self.rules = keep
        return rejected

    def record_outcome(self, o: Outcome) -> None:
        """A completed, verified case: what the default was and what they ended with. Habits update from these."""
        # one outcome per case and kind: what they ended with replaces what they were first offered (accept, then edit)
        self.outcomes = ([x for x in self.outcomes if (x.case_id, x.kind) != (o.case_id, o.kind)] + [o])[-4 * KEEP:]

    # --- "What you know about me" -------------------------------------------------------------------------------
    def know(self) -> list[dict]:
        """Rows for the panel: {kind, key, text}. Each can be forgotten."""
        rows = [{"kind": "rule", "key": r.id, "text": f"{r.say} (your rule, from {r.source}"
                 + (f" and {len(r.sources) - 1} more" if len(r.sources) > 1 else "") + ")"} for r in self.rules]
        rows += [{"kind": "habit", "key": h.id, "text": f"{h.text} ({len(h.cases)} cases)"} for h in self.habits()]
        t = self.thresholds()
        if self.rhythm.between_steps_ms or self.rhythm.typing_burst_gap_ms:
            tag = "learned" if t.learned_pace else "still learning"
            rows.append({"kind": "rhythm", "key": "rhythm", "text": (
                f"Pause before an offer: {t.idle_before_offer_ms / 1000:.1f} s; typing quiet: "
                f"{t.typing_quiet_ms / 1000:.1f} s; walked off after {t.walked_off_ms / 1000:.0f} s "
                f"({tag}, {len(self.rhythm.between_steps_ms)} steps)")})
        return rows

    def forget(self, kind: str, key: str = "") -> bool:
        if kind == "rule":
            gone = [r for r in self.rules if r.id == key]
            self.rules = [r for r in self.rules if r.id != key]
            # forgetting a rule also forgets the demos it came from, or the next relearn would bring it straight back
            drop = {c for r in gone for c in (r.sources or (r.source,))}
            self.demos = [d for d in self.demos if d.case_id not in drop]
            return bool(gone)
        if kind == "habit":
            before = len(self.outcomes)
            self.outcomes = forget_habit(self.outcomes, key)
            return len(self.outcomes) != before
        if kind == "rhythm":
            had = self.rhythm.samples > 0
            self.rhythm = Rhythm()
            return had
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
        rules = [PersonalRule.from_json(r) for r in meta.get("rules", [])]
        rhythm = Rhythm()
        if (d / "rhythm.json").exists():
            rhythm = Rhythm.from_json(json.loads((d / "rhythm.json").read_text(encoding="utf-8")))
        demos = [Demo.from_json(x) for x in _read_list(d / "demos.json")]
        outcomes = [Outcome.from_json(x) for x in _read_list(d / "outcomes.json")]
        return UserProfile(user_id, str(meta.get("name") or user_id), rules, rhythm, demos, outcomes)

    def save(self, p: UserProfile) -> None:
        d = self.path(p.user_id)
        d.mkdir(parents=True, exist_ok=True)
        _atomic_write(d / "profile.json", p.to_json())
        _atomic_write(d / "rhythm.json", p.rhythm.to_json())
        _atomic_write(d / "demos.json", [x.to_json() for x in p.demos])
        _atomic_write(d / "outcomes.json", [x.to_json() for x in p.outcomes])

    def create_new_person(self) -> UserProfile:
        """A blank profile (no rules, no rhythm): defaults everywhere. Ids person-1, person-2, ..."""
        n = 1
        while self.exists(f"person-{n}") or (self.root / f"person-{n}").exists():
            n += 1
        p = UserProfile(f"person-{n}", f"New person {n}")
        self.save(p)
        return p

    def forget_me(self, user_id: str, ledger: TrustLedgerLike | None = None) -> bool:
        """Delete the whole folder (rules, demos, rhythm, the outcomes habits come from) and, if given, that person's trust
        in the ledger (L7 seam: `ledger.reset(user_id)`). True if there was a folder."""
        d = self.path(user_id)
        if ledger is not None:
            ledger.reset(user_id)
        if not d.exists():
            return False
        shutil.rmtree(d)
        return True


def _read_list(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []


def _atomic_write(path: Path, data: dict | list) -> None:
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
