"""Seed data/learner_cache/ with FAKE-CLIENT outputs so MARBLE_LEARNER=replay works offline (gate G-learn-6).

These entries are labelled ``origin: fake-client``. They are NOT recorded model responses. Re-run after any change to the
learner prompt (the cache is keyed by a hash of the prompt):  uv run python tests/make_fake_learner_cache.py
Real recordings come from ``MARBLE_LEARNER=openai MARBLE_LEARNER_RECORD=1`` and are the owner's call (it spends credit).
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from learn_fakes import FakeOpenAI, seed_script  # noqa: E402

from marble_cognition.learn.demos import purchase_demos  # noqa: E402
from marble_cognition.learn.learner import DEFAULT_CACHE, OpenAILearner  # noqa: E402
from marble_cognition.models import PURCHASE  # noqa: E402

NOTE = ("FAKE-CLIENT OUTPUT, not a recorded model response: hand-written rule sets from tests/learn_fakes.py, "
        "returned by a fake OpenAI client so the offline replay path can be tested.")


def seed(directory: Path = DEFAULT_CACHE) -> list[Path]:
    from marble_cognition.learn.learner import ReplayCache, build_prompt

    cache = ReplayCache(directory)
    fake = OpenAILearner(client=FakeOpenAI(seed_script), model="fake-client")
    paths = []
    for with_why in (True, False):
        demos = purchase_demos(with_why=with_why)
        out = fake.learn(demos, PURCHASE, None)
        paths.append(cache.put(build_prompt(demos, PURCHASE, None), out, origin="fake-client", model="fake-client",
                               note=NOTE + (" (with why)" if with_why else " (why removed, G-learn-3)")))
    return paths


if __name__ == "__main__":
    for p in seed():
        print("wrote", p)
