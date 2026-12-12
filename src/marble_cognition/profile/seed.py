"""The two seeded demo profiles, Alex and Sam. Fictional, synthetic, deterministic.

    uv run python -m marble_cognition.profile.seed        # (re)write data/profiles/alex and sam

What is stored is what a person would have produced by working with the agent for a few sessions:
  * `demos.json`: cases they taught an action on (synthetic replies, fictional customers),
  * `outcomes.json`: completed cases (the default action and what they ended with), the source of their habits,
  * `rhythm.json`: timing samples (Alex ~0.5 s between steps, Sam ~2.8 s).
Their rules and habits are NOT written here: `UserProfile.learn` produces the rules from the demos (verifier-checked) and
`habits.mine_habits` the habits from the outcomes. `rhythm.thresholds` computes the timing. Live events keep adding samples.
"""
from __future__ import annotations

from ..decider import RuleDecider
from .habits import DEFAULT_SIGNOFF, Outcome
from .learned import Demo
from .rhythm import Rhythm
from .store import ProfileStore, UserProfile

TODAY = "2026-12-07"  # the desk's Monday


def _samples(centre: int, spread: int, n: int = 24) -> list[int]:
    """n deterministic values around `centre`, within +-spread (a fixed zig-zag, no randomness)."""
    return [centre + spread * ((i * 7) % 5 - 2) // 2 for i in range(n)]


def _d(case: str, name: str, reply: str, kind: str, when: str = "") -> Demo:
    return Demo(case, name, reply, TODAY, kind, when)


def alex() -> UserProfile:
    p = UserProfile(
        "alex", "Alex", rhythm=Rhythm(between_steps_ms=_samples(500, 200), typing_burst_gap_ms=_samples(700, 200)),
        demos=[
            _d("INV-309", "Fern Workshop", "We will pay this Friday, 11 December.", "schedule_follow_up", "2026-12-14"),
            _d("INV-310", "Alder Studio", "We are looking into this and expect to pay soon.", "draft_reminder"),
            _d("INV-311", "Birch Studio", "We will pay by the end of next week.", "schedule_follow_up", "2026-12-21"),
            _d("INV-312", "Cedar Works", "We expect to settle this next week.", "schedule_follow_up", "2026-12-21"),
        ],
        outcomes=[Outcome(c, "draft_reminder", DEFAULT_SIGNOFF, "Best,\nAlex") for c in ("INV-301", "INV-302", "INV-303", "INV-304")]
        + [Outcome("INV-305", "schedule_follow_up", "2026-12-14", "2026-12-14")])
    p.learn(RuleDecider())
    return p


def sam() -> UserProfile:
    p = UserProfile(
        "sam", "Sam", rhythm=Rhythm(between_steps_ms=_samples(2800, 800), typing_burst_gap_ms=_samples(2200, 600)),
        demos=[
            _d("INV-322", "Birch Studio", "We will pay by the end of next week.", "draft_reminder"),
            _d("INV-323", "Cedar Works", "We expect to settle this next week.", "draft_reminder"),
            _d("INV-324", "Alder Studio", "We are looking into this and expect to pay soon.", "draft_reminder"),
        ],
        outcomes=[Outcome("INV-331", "schedule_follow_up", "2026-12-01", "2026-12-02"),
                  Outcome("INV-332", "schedule_follow_up", "2026-12-08", "2026-12-09"),
                  Outcome("INV-333", "schedule_follow_up", "2026-12-04", "2026-12-07"),  # Fri -> Mon: still one business day
                  Outcome("INV-334", "schedule_follow_up", "2026-12-10", "2026-12-11")])
    p.learn(RuleDecider())
    return p


def seed(store: ProfileStore | None = None) -> list[str]:
    store = store or ProfileStore()
    for p in (alex(), sam()):
        store.save(p)
    return ["alex", "sam"]


if __name__ == "__main__":
    print("seeded:", ", ".join(seed()))
