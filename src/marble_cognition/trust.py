"""Trust ladder (docs/LEARN_THE_RULE.md 5.7): every rule earns its own rung from the person's feedback.

    rung 0 Ask    new rule: ask first, even when confident
    rung 1 Offer  it has been right a few times: offer, the person confirms
    rung 2 Do     earned: do it, verify the receipt, keep the 5 s undo

The ledger is pure bookkeeping plus a small JSON store. It is keyed by (user_id, rule key), so one person's trust never
reaches another's, and the rung is learned only from outcomes the person produced (accept, dismiss, edit, undo):

    * Promote one rung after PROMOTE_STREAK clean outcomes in a row. Clean = accepted, not undone within the undo window,
      not edited, and the receipt verified on screen. An unverified outcome is logged but changes nothing.
    * Demote one rung at once on a dismissal, an edit or an undo (an undo of a Do rung drops straight to Ask).
    * Pinned and never-auto rules (safety rules, anything with no undo path) are capped at Offer. They never reach Do.
    * A rule with fewer than MIN_DEMOS supporting demos stays at Ask until it has MIN_CLEAN_FOR_THIN clean outcomes.
    * Relearning a rule with a changed condition resets it to Ask.

`rule_key` names the rule: the decider's `Proposal.rule_id` when it has one, otherwise a stable key built from the
workflow and the action (hand-written deciders don't set rule ids yet).
"""
from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .models import Proposal

ASK, OFFER, DO = 0, 1, 2
RUNG_NAMES = {ASK: "Ask", OFFER: "Offer", DO: "Do"}
PROMOTE_STREAK = 3  # clean outcomes in a row to climb one rung
MIN_DEMOS = 2  # a learned rule backed by fewer demos is capped at Ask...
MIN_CLEAN_FOR_THIN = 3  # ...until it has this many clean outcomes
HISTORY_LEN = 20
DEFAULT_PATH = Path("data/learned/trust.json")
_STORE_VERSION = 1

OUTCOMES = ("accept", "dismiss", "edit", "undo")


def rule_key(proposal: Proposal | None, workflow_id: str) -> str | None:
    """The key the ladder tracks this proposal under, or None when there is no action to trust."""
    if proposal is None or proposal.action is None:
        return None
    if proposal.rule_id:
        return proposal.rule_id
    a = proposal.action
    extra = a.params.get("queue") if a.kind == "route" else None
    return ":".join(p for p in (workflow_id, a.kind, extra) if p)


@dataclass
class RuleTrust:
    """What the ledger knows about one rule for one person."""

    accepts: int = 0
    dismissals: int = 0
    undos: int = 0
    edits: int = 0
    clean: int = 0  # lifetime clean outcomes (never reset by a demotion)
    streak: int = 0  # clean outcomes in a row since the last rung change
    rung: int = ASK
    pinned: bool = False
    never_auto: bool = False
    demos: int | None = None  # supporting demos for a learned rule; None = hand-written / unknown (no evidence cap)
    say: str = ""  # human text for the panel
    history: list[dict[str, Any]] = field(default_factory=list)  # newest last: {"outcome", "case", "verified", "rung"}


@dataclass(frozen=True)
class Standing:
    """A read-only view of a rule's trust, what the policy and the panel consume."""

    key: str
    rung: int  # effective: after the pinned / never-auto / thin-evidence caps
    accepts: int
    outcomes: int  # accepts + dismissals + undos + edits
    streak: int
    pinned: bool
    never_auto: bool
    say: str = ""
    history: tuple[dict[str, Any], ...] = ()

    @property
    def rung_name(self) -> str:
        return "Pinned" if self.pinned else RUNG_NAMES[self.rung]

    @property
    def max_rung(self) -> int:
        return OFFER if (self.pinned or self.never_auto) else DO

    def describe(self) -> str:
        return f"{RUNG_NAMES[self.rung]}, {self.accepts}/{self.outcomes} approved"

    def progress(self, promote_streak: int = PROMOTE_STREAK) -> str:
        if self.rung >= self.max_rung:
            return "never auto" if self.max_rung == OFFER and self.rung == OFFER else "earned"
        return f"{min(self.streak, promote_streak)}/{promote_streak} to {RUNG_NAMES[self.rung + 1]}"


class TrustLedger:
    """Per-person, per-rule trust. `path=None` keeps it in memory (tests); otherwise every change is written to disk
    atomically (temp file + rename) and an existing file is loaded on construction, so rungs survive a restart."""

    def __init__(self, path: Path | str | None = None, promote_streak: int = PROMOTE_STREAK) -> None:
        self.path = None if path is None else Path(path)
        self.promote_streak = promote_streak
        self._users: dict[str, dict[str, RuleTrust]] = {}
        if self.path is not None and self.path.exists():
            self._load()

    # --- reads ---------------------------------------------------------------------------------------------------
    def standing(self, user_id: str, key: str) -> Standing:
        r = self._users.get(user_id, {}).get(key) or RuleTrust()
        return self._view(key, r)

    def standings(self, user_id: str) -> list[Standing]:
        return [self._view(k, r) for k, r in self._users.get(user_id, {}).items()]

    def _view(self, key: str, r: RuleTrust) -> Standing:
        rung = min(r.rung, OFFER) if (r.pinned or r.never_auto) else r.rung
        if r.demos is not None and r.demos < MIN_DEMOS and r.clean < MIN_CLEAN_FOR_THIN:
            rung = ASK
        return Standing(key, rung, r.accepts, r.accepts + r.dismissals + r.undos + r.edits, r.streak, r.pinned,
                        r.never_auto, r.say, tuple(dict(h) for h in r.history))

    # --- the feedback loop ---------------------------------------------------------------------------------------
    def record(self, user_id: str, key: str, outcome: str, case_id: str = "", verified: bool = True) -> Standing:
        """Fold one outcome into the rule's trust. Returns the new standing."""
        if outcome not in OUTCOMES:
            raise ValueError(f"unknown outcome {outcome!r}")
        r = self._rule(user_id, key)
        if outcome == "accept" and not verified:
            self._log(r, "unverified", case_id, False)  # never counts toward trust (receipt wasn't seen)
        elif outcome == "accept":
            r.accepts += 1
            r.clean += 1
            r.streak += 1
            if r.streak >= self.promote_streak:
                top = OFFER if (r.pinned or r.never_auto) else DO
                if r.rung < top:
                    r.rung += 1
                    r.streak = 0
                else:
                    r.streak = self.promote_streak  # already at the top: keep the count for the panel
            self._log(r, outcome, case_id, True)
        else:
            was_do = r.rung >= DO
            if outcome == "dismiss":
                r.dismissals += 1
            elif outcome == "edit":
                r.edits += 1
            else:
                r.undos += 1
            r.rung = ASK if (outcome == "undo" and was_do) else max(ASK, r.rung - 1)
            r.streak = 0
            self._log(r, outcome, case_id, True)
        self._save()
        return self._view(key, r)

    def _log(self, r: RuleTrust, outcome: str, case_id: str, verified: bool) -> None:
        r.history.append({"outcome": outcome, "case": case_id, "verified": verified, "rung": r.rung})
        del r.history[:-HISTORY_LEN]

    # --- rule metadata (set by the runtime / the learner, never by the person's say-so) ---------------------------
    def configure(self, user_id: str, key: str, *, pinned: bool | None = None, never_auto: bool | None = None,
                  demos: int | None = None, say: str | None = None) -> None:
        r = self._rule(user_id, key)
        before = (r.pinned, r.never_auto, r.demos, r.say)
        if pinned is not None:
            r.pinned = pinned
        if never_auto is not None:
            r.never_auto = never_auto
        if demos is not None:
            r.demos = demos
        if say is not None:
            r.say = say
        if (r.pinned, r.never_auto, r.demos, r.say) != before:
            self._save()

    def relearn(self, user_id: str, key: str) -> None:
        """The rule's condition changed: it has to earn trust again from Ask."""
        r = self._rule(user_id, key)
        r.rung, r.streak = ASK, 0
        self._log(r, "relearned", "", True)
        self._save()

    def forget(self, user_id: str, key: str) -> None:
        """Drop one rule's trust (the person asked Marble to forget it)."""
        if self._users.get(user_id, {}).pop(key, None) is not None:
            self._save()

    def reset(self, user_id: str | None = None) -> None:
        """'Reset trust' (demo reruns): one person's rules, or everyone's."""
        if user_id is None:
            self._users.clear()
        else:
            self._users.pop(user_id, None)
        self._save()

    # --- storage -------------------------------------------------------------------------------------------------
    def _rule(self, user_id: str, key: str) -> RuleTrust:
        return self._users.setdefault(user_id, {}).setdefault(key, RuleTrust())

    def _save(self) -> None:
        if self.path is None:
            return
        data = {"version": _STORE_VERSION,
                "users": {u: {k: asdict(r) for k, r in rules.items()} for u, rules in self._users.items()}}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, sort_keys=True)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            users = data["users"]
            fields = set(RuleTrust.__dataclass_fields__)
            self._users = {u: {k: RuleTrust(**{n: v for n, v in r.items() if n in fields}) for k, r in rules.items()}
                           for u, rules in users.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self._users = {}  # an unreadable store means no trust yet: everything starts at Ask (the safe side)
