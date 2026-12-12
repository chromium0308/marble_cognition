"""The two seeded demo profiles, Alex and Sam. Fictional, synthetic, deterministic.

    uv run python -m marble_cognition.profile.seed        # (re)write data/profiles/alex and sam

The timing samples are synthetic stand-ins for "a few sessions of watching them work": Alex is quick (~0.6 s between
steps), Sam deliberate (~3 s). The thresholds are still *computed* from them by `rhythm.thresholds`, and live events
keep adding samples. Personal rules are the hand-written lite versions (see profile/rules.py).
"""
from __future__ import annotations

from .rhythm import Rhythm
from .rules import PersonalRule
from .store import ProfileStore, UserProfile


def _samples(centre: int, spread: int, n: int = 24) -> list[int]:
    """n deterministic values around `centre`, within +-spread (a fixed zig-zag, no randomness)."""
    return [centre + spread * ((i * 7) % 5 - 2) // 2 for i in range(n)]


def alex() -> UserProfile:
    return UserProfile(
        "alex", "Alex",
        [PersonalRule("vague_week_monday", "vague_week_monday",
                      "A vague week ('next week', 'end of next week') gets a follow-up on the Monday after", "INV-311")],
        Rhythm(between_steps_ms=_samples(500, 200), typing_burst_gap_ms=_samples(700, 200)))


def sam() -> UserProfile:
    return UserProfile(
        "sam", "Sam",
        [PersonalRule("no_exact_date_reminder", "no_exact_date_reminder",
                      "No exact date in the reply means a reminder, not a follow-up", "INV-322")],
        Rhythm(between_steps_ms=_samples(2800, 800), typing_burst_gap_ms=_samples(2200, 600)))


def seed(store: ProfileStore | None = None) -> list[str]:
    store = store or ProfileStore()
    for p in (alex(), sam()):
        store.save(p)
    return ["alex", "sam"]


if __name__ == "__main__":
    print("seeded:", ", ".join(seed()))
