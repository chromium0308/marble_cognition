"""Per-person working rhythm (docs/LEARN_THE_RULE.md 5.8 #4). Pure: no I/O, no clock.

A `Rhythm` is the last ~50 timing samples of one person's own event stream. Thresholds are *computed* from the samples
(never stored per person), so the same formula gives a fast person a short wait and a slow person a long one. The
quantiles are exponentially weighted (EWMA weights, newest sample weighs most, half-life HALF_LIFE samples), so a person
who speeds up or slows down is followed within a session:

    idle_before_offer_ms = clamp(p75(between_steps),            600,  3000)
    typing_quiet_ms      = clamp(1.5 * p90(typing_burst_gap),  1500,  6000)
    hint_idle_ms         = clamp(3 * median(between_steps),    2500, 10000)
    walked_off_ms        = clamp(8 * p90(between_steps),      10000, 120000)   (lite derivation, used by L9)

Fewer than MIN_SAMPLES samples of a kind -> the policy's current constants for that threshold.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

from ..models import UIEvent
from ..policy import HINT_IDLE_MS, IDLE_BEFORE_OFFER_MS, TYPING_QUIET_MS, PolicyConfig

MAX_SAMPLES = 50
MIN_SAMPLES = 20
HALF_LIFE = 15  # samples: a sample this many steps old counts half as much as the newest one
WALKED_OFF_DEFAULT_MS = 30_000
STEP_GAP_MIN_MS, STEP_GAP_MAX_MS = 100, 15_000  # a longer gap between clicks is a break, not a working pace
TYPE_GAP_MAX_MS = 8_000  # a longer pause between keystrokes ends the burst


def clamp(x: float, lo: float, hi: float) -> int:
    return int(min(max(x, lo), hi))


def percentile(xs: list[int], q: float) -> float:
    """Exponentially weighted nearest-rank quantile of a non-empty list (oldest first; newest weighs most).

    Weights are 0.5 ** (age / HALF_LIFE). With equal weights this is the plain nearest-rank percentile; deterministic,
    no interpolation, no randomness."""
    n = len(xs)
    pairs = sorted((v, 0.5 ** ((n - 1 - i) / HALF_LIFE)) for i, v in enumerate(xs))
    target = sum(w for _, w in pairs) * q / 100
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= target - 1e-12:
            return float(v)
    return float(pairs[-1][0])


@dataclass
class Rhythm:
    between_steps_ms: list[int] = field(default_factory=list)  # gap between consecutive clicks inside a case
    typing_burst_gap_ms: list[int] = field(default_factory=list)  # pause inside a typing burst

    def to_json(self) -> dict:
        return {"between_steps_ms": list(self.between_steps_ms), "typing_burst_gap_ms": list(self.typing_burst_gap_ms)}

    @classmethod
    def from_json(cls, d: dict) -> "Rhythm":
        def ints(k: str) -> list[int]:
            return [int(v) for v in (d.get(k) or []) if isinstance(v, (int, float))][-MAX_SAMPLES:]
        return cls(ints("between_steps_ms"), ints("typing_burst_gap_ms"))

    @property
    def samples(self) -> int:
        return len(self.between_steps_ms) + len(self.typing_burst_gap_ms)


@dataclass(frozen=True)
class Thresholds:
    typing_quiet_ms: int
    idle_before_offer_ms: int
    hint_idle_ms: int
    walked_off_ms: int
    learned_pace: bool  # between_steps had >= MIN_SAMPLES (idle / hint / walked-off are learned)
    learned_typing: bool

    def policy_config(self, base: PolicyConfig | None = None) -> PolicyConfig:
        return replace(base or PolicyConfig(), typing_quiet_ms=self.typing_quiet_ms,
                       idle_before_offer_ms=self.idle_before_offer_ms, hint_idle_ms=self.hint_idle_ms)


def thresholds(r: Rhythm) -> Thresholds:
    steps, gaps = r.between_steps_ms, r.typing_burst_gap_ms
    pace, typing = len(steps) >= MIN_SAMPLES, len(gaps) >= MIN_SAMPLES
    return Thresholds(
        typing_quiet_ms=clamp(1.5 * percentile(gaps, 90), 1500, 6000) if typing else TYPING_QUIET_MS,
        idle_before_offer_ms=clamp(percentile(steps, 75), 600, 3000) if pace else IDLE_BEFORE_OFFER_MS,
        hint_idle_ms=clamp(3 * percentile(steps, 50), 2500, 10000) if pace else HINT_IDLE_MS,
        walked_off_ms=clamp(8 * percentile(steps, 90), 10_000, 120_000) if pace else WALKED_OFF_DEFAULT_MS,
        learned_pace=pace, learned_typing=typing)


def timing_note(r: Rhythm, name: str = "You") -> str:
    """One clause for the Nudge reason: 'Alex usually pauses 0.6 s between steps (24 samples)'."""
    t = thresholds(r)
    if not t.learned_pace:
        return f"not enough of {name}'s rhythm yet ({len(r.between_steps_ms)}/{MIN_SAMPLES} steps), using defaults"
    return f"{name} usually pauses {t.idle_before_offer_ms / 1000:.1f} s between steps ({len(r.between_steps_ms)} samples)"


class RhythmTracker:
    """Feeds UIEvents into a Rhythm, one at a time. `observe` returns True if a sample was added."""

    def __init__(self, rhythm: Rhythm | None = None) -> None:
        self.rhythm = rhythm if rhythm is not None else Rhythm()
        self._last_click: int | None = None
        self._last_type: int | None = None

    def observe(self, ev: UIEvent) -> bool:
        r, added = self.rhythm, False
        if ev.type == "click":
            if self._last_click is not None and STEP_GAP_MIN_MS <= ev.t_ms - self._last_click <= STEP_GAP_MAX_MS:
                r.between_steps_ms = (r.between_steps_ms + [ev.t_ms - self._last_click])[-MAX_SAMPLES:]
                added = True
            self._last_click = ev.t_ms
            self._last_type = None
        elif ev.type == "type":
            if self._last_type is not None and 0 < ev.t_ms - self._last_type <= TYPE_GAP_MAX_MS:
                r.typing_burst_gap_ms = (r.typing_burst_gap_ms + [ev.t_ms - self._last_type])[-MAX_SAMPLES:]
                added = True
            self._last_type = ev.t_ms
        return added
