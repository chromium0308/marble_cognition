"""D3: scripts/live_learn.py wiring, offline. A FAKE client stands in for OpenAI (it mirrors the offline simple learner
and reports usage), so this proves the plan, the cost guard, the recording into the replay cache, and that
``MARBLE_LEARNER=replay`` then reproduces the same rules with the network shut. No OpenAI call, no key, no spend."""
import importlib.util
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from marble_cognition.learn import learner as L
from marble_cognition.learn import verify as V
from marble_cognition.learn.rules import dumps
from marble_cognition.learn.simple import SimpleBackend

SPEC = importlib.util.spec_from_file_location("live_learn", Path(__file__).resolve().parents[1] / "scripts" / "live_learn.py")
LL = importlib.util.module_from_spec(SPEC)
sys.modules["live_learn"] = LL
SPEC.loader.exec_module(LL)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in ("MARBLE_LEARNER", "MARBLE_LEARNER_CACHE", "MARBLE_LEARNER_RECORD", "OPENAI_LEARNER_MODEL", "OPENAI_MODEL",
              "OPENAI_API_KEY", "MARBLE_LLM_MODEL", "OPENAI_BASE_URL"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


class FakeClient:
    """``responses.parse`` like the SDK; answers with the simple learner's rules for the demos behind the prompt."""

    def __init__(self, calls, usage=(1500, 900), fail_on=None):
        self.by_user = {c.prompt.user: c for c in calls}
        self.usage, self.fail_on, self.n = usage, fail_on, 0
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, **kw):
        self.n += 1
        if self.n == self.fail_on:
            raise RuntimeError("boom")
        c = self.by_user[kw["input"][1]["content"]]
        out = SimpleBackend().learn(c.demos, c.workflow_id, None)
        resp = SimpleNamespace(output_parsed=kw["text_format"](candidates=[L.to_wire(r) for r in out]))
        if self.usage:
            resp.usage = SimpleNamespace(input_tokens=self.usage[0], output_tokens=self.usage[1])
        return resp


def run(tmp_path, client_kw=None, **kw):
    calls, notes = LL.build_plan()
    cache = L.ReplayCache(tmp_path / "cache")
    args = dict(client=FakeClient(calls, **(client_kw or {})), model="gpt-4.1-mini", cache=cache, origin="fake-client",
                max_calls=20, budget_usd=5.0, notes=notes)
    args.update(kw)
    return calls, cache, LL.run(calls, **args)


def test_plan_covers_the_demo_sets_and_skips_what_cannot_be_read():
    calls, _ = LL.build_plan()
    by = {c.label: c for c in calls}
    assert [d.id for d in by["purchase P-101..P-104 (with why)"].demos] == ["P-101", "P-102", "P-103", "P-104"]
    assert [d.id for d in by["purchase P-101..P-105 (with why)"].demos][-1] == "P-105"
    assert [d.id for d in by["expense E-301..E-306 (with why)"].demos] == [f"E-30{i}" for i in range(1, 7)]
    assert {d.id: d.action.kind for d in by["invoice INV-118, INV-204 (no why)"].demos} == {
        "INV-118": "draft_reminder", "INV-204": "schedule_follow_up"}
    assert all(d.why is None for d in by["purchase P-101..P-104 (no why, G-learn-3)"].demos)
    assert LL.readiness(by["purchase P-101..P-104 (with why)"]) is None
    assert "UNKNOWN" in LL.readiness(by["invoice INV-118, INV-204 (no why)"])  # no reply classifier on main


def test_dry_run_needs_no_key_and_makes_no_network_call(capsys, no_network):
    assert LL.main(["--dry-run", "--model", "gpt-4.1-mini"]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "planned calls: 5" in out and "estimated total $" in out and "fits the guards: yes" in out


def test_one_of_dry_run_or_live_is_required():
    with pytest.raises(SystemExit):
        LL.main([])


def test_model_default_order(monkeypatch):
    assert LL.resolve_model() == L.DEFAULT_MODEL
    monkeypatch.setenv("OPENAI_LEARNER_MODEL", "gpt-4.1")
    assert LL.resolve_model() == "gpt-4.1"
    monkeypatch.setenv("MARBLE_LLM_MODEL", "auto")
    assert LL.resolve_model() == "auto" and LL.price_for("auto") == LL.FALLBACK_PRICE
    assert LL.resolve_model("gpt-4o") == "gpt-4o"
    assert LL.price_for("gpt-4.1-mini-2025-04-14") == LL.PRICES["gpt-4.1-mini"]


def test_end_to_end_with_a_fake_client_records_verifies_and_reports(tmp_path):
    calls, cache, rep = run(tmp_path)
    status = {r["label"]: r["status"] for r in rep["results"]}
    assert [s for s in status.values()].count("learned") == 5 and status["invoice INV-118, INV-204 (no why)"] == "skipped"
    t = rep["totals"]
    assert t["calls"] == 5 and t["halted"] is None and t["input_tokens"] == 5 * 1500
    pin, pout = LL.PRICES["gpt-4.1-mini"]
    assert t["usd"] == pytest.approx(5 * (1500 * pin + 900 * pout) / 1e6, rel=1e-6)  # counted from response.usage
    assert all(e["usage"] == "response.usage" for e in rep["call_log"])
    for r in rep["results"]:
        if r["status"] != "learned":
            continue
        assert r["replay_check"] == {"same_rules": True, "accepted": True}
        assert all(v["accepted"] is not None and "loo" in v for v in r["verdicts"]) and r["verdicts"][0]["accepted"]
        assert r["decisions_differ"] == {}  # the fake mirrors the simple learner, so the diff is empty
        assert r["diff"] == []
        assert Path(r["recorded"]).name == f"{r['prompt_hash']}.json"
    purchase = next(r for r in rep["results"] if r["label"] == "purchase P-101..P-104 (with why)")
    assert [s["passed"] for s in purchase["safety"]] == [True] * 5  # fail-closed probes + pinned
    inv = next(r for r in rep["results"] if r["status"] == "skipped")
    assert [s["passed"] for s in inv["safety"]] == [True, True]  # bank details: pinned stop + hand policy ask
    j, m = LL.write_reports(rep, tmp_path / "out")
    assert j.is_file() and "# D3 live learner report" in m.read_text(encoding="utf-8")


def test_recording_then_replay_reproduces_the_same_rules_with_no_network(tmp_path, monkeypatch, no_network):
    calls, cache, rep = run(tmp_path)
    monkeypatch.setenv("MARBLE_LEARNER", "replay")
    monkeypatch.setenv("MARBLE_LEARNER_CACHE", str(cache.dir))
    for c in calls:
        r = next(x for x in rep["results"] if x["label"] == c.label)
        if r["status"] != "learned":
            continue
        learner = L.make_learner()  # the selector, as teach mode and the demo use it
        assert learner.name == "replay"
        out = V.learn_and_verify(learner, c.demos, c.workflow_id)
        assert out.learned and out.error is None
        assert dumps(out.ruleset) == dumps(L.ReplayLearner(cache).learn(c.demos, c.workflow_id)[0])
        assert out.ruleset.model_dump(mode="json") == r["live_rule"]
        doc = __import__("json").loads(cache.path(c.prompt.hash).read_text(encoding="utf-8"))
        assert doc["origin"] == "fake-client" and doc["model"] == "gpt-4.1-mini"  # honest about what answered


def test_max_calls_is_a_hard_stop(tmp_path):
    _, _, rep = run(tmp_path, max_calls=2)
    assert rep["totals"]["calls"] == 2 and "--max-calls 2" in rep["totals"]["halted"]
    assert [r["status"] for r in rep["results"]].count("not run") == 3  # the 3 after the stop; invoice is skipped, not run


def test_budget_is_a_hard_stop_checked_before_each_call(tmp_path):
    calls, _ = LL.build_plan()
    worst = LL.estimate(calls[0].chars, "gpt-4.1-mini")["usd_worst"]
    _, _, rep = run(tmp_path, budget_usd=worst * 1.05)  # room for one call's worst case; real usage is far lower, so the 2nd's check still trips
    assert rep["totals"]["calls"] == 1 and "--budget-usd" in rep["totals"]["halted"]
    _, _, rep = run(tmp_path, budget_usd=0.0)
    assert rep["totals"]["calls"] == 0 and rep["totals"]["usd"] == 0


def test_spend_without_usage_is_charged_the_estimate(tmp_path):
    _, _, rep = run(tmp_path, client_kw={"usage": None}, max_calls=1)
    assert rep["call_log"][0]["usage"] == "estimated (no usage)" and rep["totals"]["usd"] > 0


def test_a_failed_call_halts_the_run_with_no_retry(tmp_path):
    client_calls = LL.build_plan()[0]
    fake = FakeClient(client_calls, fail_on=2)
    _, _, rep = run(tmp_path, client=fake)
    assert fake.n == 2  # no second attempt at the failing call, nothing after it
    st = [r["status"] for r in rep["results"]]
    assert st[:2] == ["learned", "error"] and st.count("not run") == 3 and "call failed" in rep["totals"]["halted"]
    assert rep["totals"]["calls"] == 2 and rep["totals"]["usd"] > 0  # the failed call is charged its estimate
