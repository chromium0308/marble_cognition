"""Lychee's LLM token ladder (personal/ladder.py + brain.py). FAKE clients only: no key, no network, no ~/.marble.

Pre-registered in LEDGER.md ("LLM-ladder checks"): off = today, Leash only, privacy allow-list + redaction, prompt size
bounds, cache = 0 tokens, risky only ever ON, token labels from response.usage / response.model.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from marble_cognition.personal import ladder as L
from marble_cognition.personal import llm_assist as A
from marble_cognition.personal.contracts import Episode, LearnedRoutine, PageEvent, Step, Target
from marble_cognition.personal.routines import Branch
from marble_cognition.trust import DO
from test_personal_app import ORIGIN, Harness, routine

LEASH = "http://127.0.0.1:4141/app/marble/v1"
ANSWERED = "gpt-4.1-nano-2025-04-14"  # what Leash auto picked: the window shows the model that answered
ENV = ("LYCHEE_LLM", "LYCHEE_LLM_HANDOFF", "MARBLE_LLM_OFF", "MARBLE_LLM_MODEL", "MARBLE_ASSIST_MODEL", "OPENAI_API_KEY",
       "OPENAI_BASE_URL", "MARBLE_ASSIST_BUDGET_USD", "MARBLE_ASSIST_MAX_CALLS")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for k in ENV:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MARBLE_ASSIST_CACHE", str(tmp_path / "llm_cache"))


class FakeClient:
    """``responses.parse`` like the SDK, answering by output schema. Records every request."""

    def __init__(self, answers=None, usage=(1000, 100), model=ANSWERED):
        self.answers = {"DescribeOut": A.DescribeOut(title="Triage new issues", question="Want me to label it 'triage'?",
                                                     risky=False),
                        "AmbiguityOut": A.AmbiguityOut(question="Which label do new bugs get?"),
                        **(answers or {})}
        self.usage, self.model, self.calls = usage, model, []
        self.responses = SimpleNamespace(parse=self._parse)

    def _parse(self, **kw):
        self.calls.append(kw)
        out = self.answers[kw["text_format"].__name__]
        if isinstance(out, Exception):
            raise out
        tin, tout = self.usage
        return SimpleNamespace(output_parsed=out, model=self.model,
                               usage=SimpleNamespace(input_tokens=tin, output_tokens=tout, total_tokens=tin + tout))

    def sent(self) -> str:
        return "\n".join(m["content"] for c in self.calls for m in c["input"])


def ladder_on(monkeypatch, tmp_path, client, tiers="1", base=LEASH, logs=None):
    monkeypatch.setenv("LYCHEE_LLM", tiers)
    if base is not None:
        monkeypatch.setenv("OPENAI_BASE_URL", base)
    assist = A.LLMAssist(client=client, cache_dir=tmp_path / "llm_cache")
    sink = logs if logs is not None else []
    monkeypatch.setattr(L, "from_env", lambda log=print: L.Ladder(L.tiers_from_env(), assist=assist, log=sink.append))
    return assist


def settle(h):
    """Let the background naming task finish (it is started by relearn)."""
    if h.marble._naming is not None:
        h.run(h.marble._naming)


def harness(tmp_path, **kw):
    h = Harness(tmp_path, **kw)
    settle(h)
    return h


# --- flags and the Leash gate ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("raw,handoff,want", [
    ("", "", set()), ("0", "", set()), ("1", "", {"name"}), ("on", "", {"name"}),
    ("all", "", {"name", "locate", "next"}), ("name,locate", "", {"name", "locate"}), ("handoff", "", set()),
    ("", "1", {"handoff"}), ("all", "1", {"name", "locate", "next", "handoff"}), ("bogus", "", set()),
])
def test_tiers_from_env(raw, handoff, want):
    assert L.tiers_from_env({"LYCHEE_LLM": raw, "LYCHEE_LLM_HANDOFF": handoff}) == want


def test_marble_llm_off_beats_every_flag():
    assert L.tiers_from_env({"LYCHEE_LLM": "all", "LYCHEE_LLM_HANDOFF": "1", "MARBLE_LLM_OFF": "1"}) == set()


@pytest.mark.parametrize("url,ok", [
    (LEASH, True), ("http://localhost:4141/v1", True), ("http://[::1]:4141/v1", True),
    ("", False), ("https://api.openai.com/v1", False), ("http://127.0.0.1.evil.example/v1", False),
    ("http://10.0.0.5:4141/v1", False), ("file:///etc/passwd", False),
])
def test_leash_problem(url, ok):
    assert (L.leash_problem({"OPENAI_BASE_URL": url}) == "") is ok


def test_off_by_default_no_tokens_in_any_state(tmp_path):
    h = harness(tmp_path)
    assert h.marble.ladder is L.OFF and not h.marble.ladder.active
    h.pause_after_event()
    h.say("accept")
    h.tick(after=6)
    assert h.window.states and all("tokens" not in s for s in h.window.states)
    assert h.marble._llm == {} and h.marble._naming is None


@pytest.mark.parametrize("base", [None, "https://api.openai.com/v1", "http://192.168.1.4:4141/v1"])
def test_not_leash_means_no_call_and_one_reason(monkeypatch, tmp_path, base):
    client, logs = FakeClient(), []
    ladder_on(monkeypatch, tmp_path, client, base=base, logs=logs)
    h = harness(tmp_path)
    h.run(h.marble.relearn())
    settle(h)
    assert client.calls == []
    assert len(logs) == 1 and "not calling any model" in logs[0].lower()
    h.pause_after_event()
    assert h.window.state["title"] == "Label new issues 'triage' like the last 5?"  # the learner's own words
    assert h.window.state["tokens"] == "0 tokens"


# --- tier 1a: names, questions, risky only ON -------------------------------------------------------------------------
def test_new_routine_is_named_once_and_the_window_shows_its_tokens(monkeypatch, tmp_path):
    client = FakeClient()
    assist = ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path)
    assert len(client.calls) == 1 and client.calls[0]["model"] == A.DEFAULT_MODEL
    assert h.marble.routines[0].title == "Triage new issues" and h.marble.routines[0].rule_id == "r1"
    h.pause_after_event()
    assert h.kind == "ask" and h.window.state["title"] == "Want me to label it 'triage'?"
    assert h.window.state["tokens"] == f"~1,100 tokens · {ANSWERED} via Leash"
    assert assist.spent_tokens() == 1100
    assert json.loads(assist.spend_path.read_text())["tokens"] == 1100
    h.say("accept")
    assert h.kind == "undo" and h.window.state["tokens"] == "0 tokens"  # the run itself is learned work
    h.tick(after=6)
    h.run(h.marble.relearn())
    settle(h)
    assert len(client.calls) == 1  # relearning does not ask again
    h.event(episode="ep2")
    h.tick(after=4.5)
    assert h.kind == "ask" and h.window.state["tokens"] == "0 tokens"  # learned: shown once, then free


def test_cache_hit_in_a_new_process_costs_nothing(monkeypatch, tmp_path):
    ladder_on(monkeypatch, tmp_path, FakeClient())
    harness(tmp_path).loop.close()
    client = FakeClient()
    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path)
    assert client.calls == [] and h.marble.routines[0].title == "Triage new issues"
    h.pause_after_event()
    assert h.window.state["tokens"] == "0 tokens · cached"


def test_model_can_pin_risky_on(monkeypatch, tmp_path):
    client = FakeClient({"DescribeOut": A.DescribeOut(title="Post the reply", question="Want me to post it?", risky=True)})
    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path)
    h.earn(DO)
    h.run(h.marble.relearn())
    settle(h)
    assert h.marble.routines[0].risky is True
    h.pause_after_event()
    assert h.performed == [] and h.kind == "offer" and h.window.state["tag"] == "Offer"  # earned Do, pinned at Offer


def test_model_can_never_clear_risky(monkeypatch, tmp_path):
    client = FakeClient({"DescribeOut": A.DescribeOut(title="Harmless", question="Want me to?", risky=False)})
    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path, routines=[routine(risky=True)])
    assert h.marble.routines[0].risky is True
    assert h.ledger.standing("me", "r1").never_auto


def test_bad_or_failing_answers_leave_the_learners_words(monkeypatch, tmp_path):
    client = FakeClient({"DescribeOut": A.DescribeOut(title="two\nlines", question="no question mark", risky=False)})
    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path)
    assert h.marble.routines[0].title == "Label new issues 'triage'"
    h.pause_after_event()
    assert h.window.state["title"] == "Label new issues 'triage' like the last 5?"
    assert h.window.state["tokens"].startswith("~1,100 tokens")  # tokens were spent, so they are shown


def test_gateway_down_is_quiet(monkeypatch, tmp_path):
    client = FakeClient({"DescribeOut": TimeoutError("leash not running")})
    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path)
    assert len(client.calls) == A.ATTEMPTS and h.marble.routines[0].title == "Label new issues 'triage'"
    h.pause_after_event()
    assert h.kind == "ask" and h.window.state["tokens"] == "0 tokens"


def _branch_harness(monkeypatch, tmp_path, client):
    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path)
    eps = []
    for i, label in enumerate(["bug", "docs"]):
        evs = [PageEvent(ts=10.0 + i, tab_id="t", url=f"{ORIGIN}/i", origin=ORIGIN, kind="click",
                         target=Target(role="button", name="Labels")),
               PageEvent(ts=11.0 + i, tab_id="t", url=f"{ORIGIN}/i", origin=ORIGIN, kind="click",
                         target=Target(role="option", name=label))]
        eps.append(Episode(id=f"b{i}", tab_id="t", origin=ORIGIN, started=10.0, ended=12.0, events=evs))
    h.store.all = eps
    trig = [Step(kind="click", target=Target(role="button", name="Labels"))]
    h.learner.branches = [Branch(origin=ORIGIN, trigger=trig, counts=[2, 2], evidence=["b0", "b1"], question="Which?",
                                 options=[[Step(kind="click", target=Target(role="option", name=n))] for n in ("bug", "docs")])]
    h.learner.routines = []
    h.run(h.marble.relearn())
    settle(h)
    return h


def test_branch_question_comes_from_the_model_with_its_tokens(monkeypatch, tmp_path):
    client = FakeClient()
    h = _branch_harness(monkeypatch, tmp_path, client)
    assert [c["text_format"].__name__ for c in client.calls].count("AmbiguityOut") == 1
    assert h.marble._branches[0].question == "Which label do new bugs get?"
    sent = json.loads(next(c for c in client.calls if c["text_format"] is A.AmbiguityOut)["input"][1]["content"])
    assert set(sent) == {"trigger", "options"} and len(sent["options"]) == 2
    h.pause_after_event()
    assert h.kind == "ask" and h.window.state["title"] == "Which label do new bugs get?"
    assert h.window.state["tokens"] == f"~1,100 tokens · {ANSWERED} via Leash"


# --- privacy: allow-list, redaction, prompt size ---------------------------------------------------------------------
PLANTED = ["jane.doe@example.com", "DE89 3704 0044 0532 0130 00", "4111 1111 1111 1111", "+49 30 1234 5678",
           "intranet.example/payroll/q3", "834201", "PLANTED-VALUE", "sel-PLANTED", "/secret-path-PLANTED"]


def planted_routine() -> LearnedRoutine:
    steps = [Step(kind="click", target=Target(role="button", name="Reset code 834201 for jane.doe@example.com",
                                              selector="#sel-PLANTED", href=f"{ORIGIN}/secret-path-PLANTED")),
             Step(kind="input", target=Target(role="textbox", name="Card number"), value="PLANTED-VALUE"),
             Step(kind="click", target=Target(role="link", name="intranet.example/payroll/q3")),
             Step(kind="click", target=Target(role="button", name="Pay DE89 3704 0044 0532 0130 00 4111 1111 1111 1111")),
             Step(kind="click", target=Target(role="button", name="Call +49 30 1234 5678"))]
    return LearnedRoutine(rule_id="p1", origin=ORIGIN, title="t", trigger=steps[:1], steps=steps[1:], support=2,
                          evidence=["e1", "e2"])


def test_nothing_planted_reaches_leash(monkeypatch, tmp_path):
    client = FakeClient()
    ladder_on(monkeypatch, tmp_path, client)
    harness(tmp_path, routines=[planted_routine()])
    assert len(client.calls) == 1
    sent = client.sent()
    for secret in PLANTED + [ORIGIN, "github.test"]:
        assert secret not in sent, secret
    assert "[secret field]" in sent and "[email]" in sent and "<link>" in sent and "[number]" in sent

    def keys(o):
        if isinstance(o, dict):
            return set(o) | {k for v in o.values() for k in keys(v)}
        return {k for v in o for k in keys(v)} if isinstance(o, list) else set()

    user = json.loads(client.calls[0]["input"][1]["content"])
    assert keys(user) <= A.ALLOWED_KEYS


def test_omens_probe_names_are_redacted():
    for name, gone in [("intranet.example/payroll/q3", "payroll"), ("Card 4111 1111 1111 1111 exp 09/29", "4111"),
                       ("Reset code 834201 for jane.doe@example.com", "834201")]:
        out = A.sanitise_target(Target(role="button", name=name))["name"]
        assert gone not in out, out
    assert A.sanitise_target(Target(role="button", name="Labels"))["name"] == "Labels"  # ordinary names stay
    assert A.sanitise_target(Target(role="button", name="Issue #412"))["name"] == "Issue #412"


# Upper bounds on what one call sends (system + user, characters). Measured, then ~25% headroom: a prompt that grows
# past these is a token regression and must be looked at.
PROMPT_MAX = {"describe_routine": 1900, "explain_branch": 1850, "extract_message": 2500, "pick_candidate": 2750,
              "next_step": 4600}


def _size(plan) -> int:
    return len(plan.system) + len(plan.user)


def test_prompt_size_bounds():
    r = routine()
    assert _size(A.plan_describe_routine(r)) <= PROMPT_MAX["describe_routine"]
    eps = [Episode(id=f"e{i}", tab_id="t", origin=ORIGIN, started=0, ended=1,
                   events=[PageEvent(ts=float(j), tab_id="t", url=ORIGIN, origin=ORIGIN, kind="click",
                                     target=Target(role="button", name=f"Button {i}-{j}")) for j in range(12)])
           for i in range(6)]
    opts = [[Step(kind="click", target=Target(role="option", name=f"Label {i}"))] for i in range(6)]
    assert _size(A.plan_explain_branch(r.trigger, opts)) <= PROMPT_MAX["explain_branch"]
    assert _size(A.plan_explain_branch(r.trigger, opts)) < _size(A.plan_explain_ambiguity(eps)) / 3
    assert _size(A.plan_extract_message("x " * 2000)) <= PROMPT_MAX["extract_message"]
    many = [Target(role="button", name=f"Button number {i}") for i in range(100)]
    assert _size(A.plan_pick_candidate(Target(role="button", name="Save"), many)) <= PROMPT_MAX["pick_candidate"]
    assert _size(A.plan_next_step(many, eps[0].events)) <= PROMPT_MAX["next_step"]


def test_describe_is_one_call_not_two():
    r = routine()
    both = _size(A.plan_name_routine(r)) + _size(A.plan_classify_risky(r.steps[-1], r))
    assert _size(A.plan_describe_routine(r)) < both
