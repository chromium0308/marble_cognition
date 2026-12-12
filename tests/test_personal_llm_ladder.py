"""Lychee's LLM token ladder (personal/ladder.py + brain.py). FAKE clients only: no key, no network, no ~/.marble.

Pre-registered in LEDGER.md ("LLM-ladder checks"): off = today, Leash only, privacy allow-list + redaction, prompt size
bounds, cache = 0 tokens, risky only ever ON, token labels from response.usage and the x-leash-model header / response.model.
"""
from __future__ import annotations

import json
from pathlib import Path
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
    """``chat.completions.with_raw_response.parse`` like the SDK, answering by ``response_format``. Records every request.
    ``headers`` are the raw response's HTTP headers (Leash's ``x-leash-*``); none by default, like a plain OpenAI reply."""

    def __init__(self, answers=None, usage=(1000, 100), model=ANSWERED, headers=None):
        self.answers = {"DescribeOut": A.DescribeOut(title="Triage new issues", question="Want me to label it 'triage'?",
                                                     risky=False),
                        "AmbiguityOut": A.AmbiguityOut(question="Which label do new bugs get?"),
                        **(answers or {})}
        self.usage, self.model, self.headers, self.calls = usage, model, dict(headers or {}), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(with_raw_response=SimpleNamespace(parse=self._parse)))

    def _parse(self, **kw):
        self.calls.append(kw)
        out = self.answers[kw["response_format"].__name__]
        if isinstance(out, Exception):
            raise out
        tin, tout = self.usage
        completion = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(parsed=out, refusal=None))], model=self.model,
            usage=SimpleNamespace(prompt_tokens=tin, completion_tokens=tout, total_tokens=tin + tout))
        return SimpleNamespace(headers=self.headers, parse=lambda: completion)

    def sent(self) -> str:
        return "\n".join(m["content"] for c in self.calls for m in c["messages"])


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
ALL = {"name", "handoff", "locate", "next"}


@pytest.mark.parametrize("raw,want", [
    ("", ALL), ("1", ALL), ("all", ALL), ("on", ALL), ("0", set()), ("off", set()),
    ("name,handoff", {"name", "handoff"}), ("locate next", {"locate", "next"}), ("bogus", set()),
])
def test_tiers_from_env_on_by_default(raw, want):
    assert L.tiers_from_env({"LYCHEE_LLM": raw}) == want


def test_marble_llm_off_is_the_kill_switch():
    assert L.tiers_from_env({"LYCHEE_LLM": "all", "MARBLE_LLM_OFF": "1"}) == set()
    assert L.tiers_from_env({"MARBLE_LLM_OFF": "1"}) == set()


@pytest.mark.parametrize("url,ok", [
    (LEASH, True), ("http://localhost:4141/v1", True), ("http://[::1]:4141/v1", True),
    ("", False), ("https://api.openai.com/v1", False), ("http://127.0.0.1.evil.example/v1", False),
    ("http://10.0.0.5:4141/v1", False), ("file:///etc/passwd", False),
])
def test_leash_problem(url, ok):
    assert (L.leash_problem({"OPENAI_BASE_URL": url}) == "") is ok


def test_kill_switch_is_exactly_the_old_window(monkeypatch, tmp_path):
    monkeypatch.setenv("MARBLE_LLM_OFF", "1")
    h = harness(tmp_path)
    assert h.marble.ladder is L.OFF and not h.marble.ladder.active
    h.marble.announce()
    h.pause_after_event()
    h.say("accept")
    h.tick(after=6)
    assert h.window.states and all("tokens" not in s and "leash" not in s for s in h.window.states)
    assert h.marble._llm == {} and h.marble._naming is None


def test_on_by_default_but_not_connected_says_so(tmp_path):
    logs = []
    h = Harness(tmp_path)  # nothing set: no Leash URL, no key
    h.marble.log = logs.append
    h.marble.ladder.log = logs.append
    assert h.marble.ladder.active and not h.marble.ladder.connected
    h.marble.announce()
    h.tick()
    assert h.kind == "hint" and "Not connected to Leash" in h.window.state["text"]
    assert h.window.state["leash"] == "Not connected to Leash"
    assert any("NOT connected to Leash" in line for line in logs)
    h.tick(after=7)
    assert h.kind == "presence" and h.window.state["leash"] == "Not connected to Leash"  # the dot keeps saying it
    h.pause_after_event()
    assert h.kind == "ask" and h.window.state["tokens"] == "Not connected to Leash"
    h.say("accept")
    assert h.window.state["tokens"] == "Not connected to Leash"


def test_startup_line_when_connected(monkeypatch, tmp_path):
    ladder_on(monkeypatch, tmp_path, FakeClient())
    monkeypatch.setenv("MARBLE_LLM_MODEL", "auto")
    line = L.startup_line(L.from_env())
    assert line.startswith("Lychee: connected to Leash at " + LEASH) and "model auto" in line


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
    assert h.window.state["tokens"] == "Not connected to Leash" and h.window.state["leash"] == "Not connected to Leash"


# --- tier 1a: names, questions, risky only ON -------------------------------------------------------------------------
def test_new_routine_is_named_once_and_the_window_shows_its_tokens(monkeypatch, tmp_path):
    client = FakeClient()
    assist = ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path)
    assert len(client.calls) == 1 and client.calls[0]["model"] == A.DEFAULT_MODEL
    assert h.marble.routines[0].title == "Triage new issues" and h.marble.routines[0].rule_id == "r1"
    h.pause_after_event()
    assert h.kind == "ask" and h.window.state["title"] == "Want me to label it 'triage'?"
    assert h.window.state["tokens"] == f"Leash · model: {ANSWERED} · 1,100 tokens"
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
    assert h.window.state["tokens"] == f"Leash · model: {ANSWERED} · 0 tokens · cached"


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
    assert h.window.state["tokens"].endswith(" · 1,100 tokens")  # tokens were spent, so they are shown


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
    assert [c["response_format"].__name__ for c in client.calls].count("AmbiguityOut") == 1
    assert h.marble._branches[0].question == "Which label do new bugs get?"
    sent = json.loads(next(c for c in client.calls if c["response_format"] is A.AmbiguityOut)["messages"][1]["content"])
    assert set(sent) == {"trigger", "options"} and len(sent["options"]) == 2
    h.pause_after_event()
    assert h.kind == "ask" and h.window.state["title"] == "Which label do new bugs get?"
    assert h.window.state["tokens"] == f"Leash · model: {ANSWERED} · 1,100 tokens"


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

    user = json.loads(client.calls[0]["messages"][1]["content"])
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


# --- Leash routes Chat Completions only (github.com/Daksh24v/Leash, local/README.md, "What Leash changes") ----------
LEASH_HEADERS = {"x-leash-model": "gpt-5.4-mini", "x-leash-reason": "simple request", "x-leash-saved-usd": "0.000412"}


def test_requests_go_to_chat_completions_with_model_auto(monkeypatch, tmp_path):
    monkeypatch.setenv("MARBLE_LLM_MODEL", "auto")
    client = FakeClient()
    ladder_on(monkeypatch, tmp_path, client)
    harness(tmp_path)
    (call,) = client.calls
    assert call["model"] == "auto"
    assert [m["role"] for m in call["messages"]] == ["system", "user"]
    json.loads(call["messages"][1]["content"])  # the user message is the sanitised JSON
    assert call["response_format"] is A.DescribeOut and call["max_tokens"] == A.MAX_OUTPUT_TOKENS
    assert call["store"] is False
    assert not {"input", "text_format", "max_output_tokens", "temperature"} & set(call)


def test_leash_headers_name_the_model_reason_and_saving(monkeypatch, tmp_path):
    client = FakeClient(headers=LEASH_HEADERS, model="gpt-5.4-mini-2026-03-05")
    assist = ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path)
    h.pause_after_event()
    assert h.window.state["tokens"] == "Leash · model: gpt-5.4-mini (simple request) · 1,100 tokens · saved $0.0004"
    _, usage = A.LLMAssist(client=FakeClient(headers=LEASH_HEADERS), cache_dir=tmp_path / "c2").run_metered(
        A.plan_describe_routine(routine()))
    assert (usage.model, usage.reason, usage.saved_usd) == ("gpt-5.4-mini", "simple request", pytest.approx(0.000412))
    assert assist.spent_tokens() == 1100


def test_missing_leash_headers_fall_back_to_response_model_and_never_invent_a_saving(monkeypatch, tmp_path):
    client = FakeClient(model="gpt-4.1-nano-2025-04-14")  # e.g. a gateway that sent no x-leash-* headers
    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path)
    h.pause_after_event()
    line = h.window.state["tokens"]
    assert line == "Leash · model: gpt-4.1-nano-2025-04-14 · 1,100 tokens"
    assert "saved" not in line and "(" not in line


@pytest.mark.parametrize("headers,want", [
    ({}, ("", "", None)),
    ({"x-leash-model": " gpt-5.4 ", "x-leash-reason": "fallback to large model: empty answer",
      "x-leash-saved-usd": "-0.001200"}, ("gpt-5.4", "fallback to large model: empty answer", -0.0012)),
    ({"x-leash-model": "gpt-5.4-mini", "x-leash-saved-usd": "not a number"}, ("gpt-5.4-mini", "", None)),
])
def test_leash_header_parsing(headers, want):
    assert A.leash_headers(headers) == want
    assert A.leash_headers(None) == ("", "", None)


def test_saving_shows_only_when_leash_sent_it():
    assert L.label(A.Usage(1100, "gpt-5.4")) == "Leash · model: gpt-5.4 · 1,100 tokens"
    assert L.label(A.Usage(1100, "gpt-5.4", reason="long message", saved_usd=0.0)) == \
        "Leash · model: gpt-5.4 (long message) · 1,100 tokens · saved $0.0000"
    assert L.label(A.Usage(1100, "gpt-5.4", saved_usd=-0.0012)).endswith("· saved -$0.0012")
    total = A.Usage(1100, "gpt-5.4-mini", saved_usd=0.0004) + A.Usage(900, "gpt-5.4", reason="long message")
    assert (total.tokens, total.model, total.reason, total.saved_usd) == (2000, "gpt-5.4", "long message", 0.0004)


def test_chat_messages_sent_stay_within_the_prompt_size_bounds(monkeypatch, tmp_path):
    """The bounds above, measured on what actually goes to Leash's /chat/completions (system + user content)."""
    client = FakeClient({"MessageOut": A.MessageOut(title="x", description="", priority="", label=""),
                         "PickOut": A.PickOut(index=0), "NextOut": A.NextOut(index=0, question="Click it?")})
    a = A.LLMAssist(client=client, cache_dir=tmp_path / "c")
    r = routine()
    many = [Target(role="button", name=f"Button number {i}") for i in range(100)]
    opts = [[Step(kind="click", target=Target(role="option", name=f"Label {i}"))] for i in range(6)]
    a.describe_routine(r)
    a.explain_branch(r.trigger, opts)
    a.extract_message("x " * 2000)
    a.pick_candidate(Target(role="button", name="Save"), many)
    a.next_step(many, [])
    sizes = [sum(len(m["content"]) for m in c["messages"]) for c in client.calls]
    assert len(sizes) == 5
    for size, helper in zip(sizes, ["describe_routine", "explain_branch", "extract_message", "pick_candidate",
                                    "next_step"]):
        assert size <= PROMPT_MAX[helper], helper


def test_output_cap_leaves_room_for_reasoning_and_bounds_spend_per_call():
    """Leash sends max_tokens as max_completion_tokens (reasoning tokens included) with reasoning_effort "low"."""
    assert A.MAX_OUTPUT_TOKENS >= 1000
    worst = SimpleNamespace(system="x" * max(PROMPT_MAX.values()), user="")
    assert A.estimate_usd("auto", worst) <= 0.06  # 2 attempts at FALLBACK_PRICE: the documented per-call bound


def test_describe_is_one_call_not_two():
    r = routine()
    both = _size(A.plan_name_routine(r)) + _size(A.plan_classify_risky(r.steps[-1], r))
    assert _size(A.plan_describe_routine(r)) < both


# --- the pull request window and main --------------------------------------------------------------------------------
def test_offer_is_a_pull_request_with_a_diff(monkeypatch, tmp_path):
    from marble_cognition.trust import OFFER

    ladder_on(monkeypatch, tmp_path, FakeClient())
    h = harness(tmp_path)
    h.earn(OFFER)
    h.pause_after_event()
    st = h.window.state
    assert st["kind"] == "offer" and st["title"] == "Lychee opened a pull request: Triage new issues"
    assert st["accept"] == "Merge" and st["dismiss_label"] == "Close"
    assert st["diff"] == [{"field": "click", "after": "Labels"}, {"field": "Filter", "after": "triage"}]


def test_merged_joins_main_and_revert_does_not(monkeypatch, tmp_path):
    ladder_on(monkeypatch, tmp_path, FakeClient())
    h = harness(tmp_path)
    h.pause_after_event()
    h.say("accept")
    assert h.window.state["undo_label"] == "Revert" and h.window.state["text"] == "Merged: Triage new issues"
    h.say("undo")  # Revert inside the window: not part of main
    h.tick(after=6)
    assert h.marble._main == []
    h.event(episode="ep2")
    h.tick(after=4.5)
    h.say("accept")
    h.tick(after=6)
    assert [m["text"] for m in h.marble._main] == ["Triage new issues"]
    h.say("learned")
    assert h.window.state["main"] == [{"text": "Triage new issues", "tokens": "0 tokens"}]
    assert json.loads((tmp_path / "main.json").read_text())[0]["text"] == "Triage new issues"


# --- tier 1b: a messy Slack message -> issue fields ----------------------------------------------------------------
SLACK = "https://slack.test"
MESSY = ("hey can you file this, the budget alert fires twice when a call is retried after a 429. "
         "pretty urgent, it's a bug. ping me at jane.doe@example.com")


def _handoff():
    from marble_cognition.personal.handoff import Handoff

    steps = [Step(kind="click", target=Target(role="button", name="New issue")),
             Step(kind="input", target=Target(role="textbox", name="Issue title"), value="{{message.title}}"),
             Step(kind="input", target=Target(role="textbox", name="Add description"), value="{{message.description}}")]
    return Handoff(rule_id="ho_x", sender="Shaurya", source_origin=SLACK, origin=ORIGIN, start_url=f"{ORIGIN}/leash/team",
                   steps=steps, commit=Step(kind="click", target=Target(role="button", name="Create issue")), support=3,
                   evidence=["m1", "m2", "m3"], site_name="Linear", source_name="Slack")


def _message(h, text, sender="Shaurya"):
    e = PageEvent(ts=h.clock.t, tab_id="slack", url=f"{SLACK}/dm", origin=SLACK, kind="message",
                  target=Target(role="message", name=sender), value=text)
    h.marble.on_event(e, h.page)
    h.tick()
    if h.marble._extracting is not None:
        h.run(h.marble._extracting)
    h.tick()


def _handoff_harness(monkeypatch, tmp_path, client):
    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path, routines=[])
    h.marble.handoffs = [_handoff()]
    client.calls.clear()
    return h


def test_messy_message_is_extracted_into_a_pull_request(monkeypatch, tmp_path):
    out = A.MessageOut(title="Budget alert fires twice when a call is retried",
                       description="the budget alert fires twice when a call is retried after a 429.",
                       priority="urgent", label="bug")
    client = FakeClient({"MessageOut": out})
    h = _handoff_harness(monkeypatch, tmp_path, client)
    _message(h, MESSY)
    assert len(client.calls) == 1 and "jane.doe" not in client.sent() and "[email]" in client.sent()
    st = h.window.state
    assert st["title"] == "Lychee opened a pull request to create it in Linear: Merge?"
    assert st["quote"] == "From Shaurya's Slack message about Leash"
    rows = {d["field"]: (d["before"], d["after"]) for d in st["diff"]}
    assert rows["Title"] == ("(empty)", "Budget alert fires twice when a call is retried")
    assert rows["Priority"] == ("(empty)", "urgent") and rows["Label"] == ("(empty)", "bug")
    assert st["tokens"] == f"Leash · model: {ANSWERED} · 1,100 tokens"
    filled = {s.target.name: s.value for s in h.marble._shown.suggestion.steps if s.kind == "input"}
    assert filled["Issue title"] == "Budget alert fires twice when a call is retried"


def test_invented_values_are_dropped_or_refused(monkeypatch, tmp_path):
    out = A.MessageOut(title="Budget alert fires twice", description="", priority="P0", label="infra")
    h = _handoff_harness(monkeypatch, tmp_path, FakeClient({"MessageOut": out}))
    _message(h, MESSY)
    rows = {d["field"] for d in h.window.state["diff"]}
    assert rows == {"Title"}  # "P0" and "infra" are not in the message: never guessed
    made_up = A.MessageOut(title="Database migration failed overnight", description="", priority="", label="")
    assert A.grounded_fields(made_up.model_dump(), MESSY) is None


def test_clean_messages_and_strangers_make_no_call(monkeypatch, tmp_path):
    client = FakeClient({"MessageOut": A.MessageOut(title="x", description="", priority="", label="")})
    h = _handoff_harness(monkeypatch, tmp_path, client)
    _message(h, "Title: Gateway returns 502\nDescription: after 30s\nPriority: High")
    assert client.calls == [] and h.window.state["tokens"] == "0 tokens"  # learned: the local parser reads it
    h.say("dismiss")
    _message(h, MESSY, sender="Someone else")
    assert client.calls == []  # no learned handoff waits for this sender: the message never leaves the machine


def test_not_connected_falls_back_to_the_local_parser(monkeypatch, tmp_path):
    client = FakeClient()
    h = _handoff_harness(monkeypatch, tmp_path, client)
    monkeypatch.delenv("OPENAI_BASE_URL")
    h.marble.ladder._status = None
    _message(h, MESSY)
    assert client.calls == [] and h.window.state["tokens"] == "Not connected to Leash"
    assert h.window.state["diff"][0]["after"].startswith("hey can you file this")  # local values only


# --- Slack -> Linear demo with the ladder ON (fake client) ----------------------------------------------------------
def test_linear_demo_rehearsal_with_the_ladder_on(monkeypatch, tmp_path):
    import asyncio
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    client = FakeClient({"MessageOut": A.MessageOut(title="unused", description="", priority="", label="")})
    ladder_on(monkeypatch, tmp_path, client)
    spec = importlib.util.spec_from_file_location("linear_demo_rehearse", root / "scripts" / "linear_demo_rehearse.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    try:
        checks = asyncio.run(mod.rehearse(tmp_path / "out", headed=False, fallback=False))
    except Exception as e:  # pragma: no cover
        if "Executable doesn't exist" in str(e) or "channel" in str(e):
            pytest.skip(f"Chrome can't launch: {e}")
        raise
    bad = [(c, d) for c, ok, d in checks if not ok]
    assert not bad, bad
    assert [c["response_format"].__name__ for c in client.calls].count("MessageOut") == 0  # the demo message is clean


# --- tier 1c: locate repair (real headless Chrome) -------------------------------------------------------------------
def _chrome_page(html):
    import asyncio

    from playwright.async_api import async_playwright

    async def run(body):
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(channel="chrome", headless=True)
            except Exception as e:  # pragma: no cover
                pytest.skip(f"Chrome can't launch: {e}")
            page = await browser.new_page()
            await page.set_content(html)
            try:
                return await body(page)
            finally:
                await browser.close()
    return lambda body: asyncio.run(run(body))


def test_locate_repair_picks_exactly_one_and_still_verifies(monkeypatch, tmp_path):
    from marble_cognition.personal import act

    client = FakeClient({"PickOut": A.PickOut(index=1)})
    assist = ladder_on(monkeypatch, tmp_path, client)
    ladder = L.from_env()
    html = ("<button onclick=\"document.title='nope'\">Cancel</button>"
            "<button onclick=\"this.textContent='Saved'\">Save changes</button>")

    async def body(page):
        async def repair(pg, target):
            cands = await act.visible_candidates(pg, target.role)
            idx, _usage = ladder.pick(target, cands)
            return await act.exactly_one(pg, cands[idx]) if idx is not None else None

        token = act.REPAIR.set(repair)
        try:
            await act.perform(page, Step(kind="click", target=Target(role="button", name="Save")), timeout_ms=300)
        finally:
            act.REPAIR.reset(token)
        return await page.inner_text("body")

    assert "Saved" in _chrome_page(html)(body)
    sent = json.loads(client.calls[0]["messages"][1]["content"])
    assert sent == {"target": {"role": "button", "name": "Save"},
                    "candidates": [{"role": "button", "name": "Cancel"}, {"role": "button", "name": "Save changes"}]}
    assert assist.spent_tokens() == 1100


def test_locate_repair_still_needs_exactly_one(monkeypatch, tmp_path):
    from marble_cognition.personal import act

    client = FakeClient({"PickOut": A.PickOut(index=0)})
    ladder_on(monkeypatch, tmp_path, client)
    ladder = L.from_env()
    html = "<button>Save changes</button><button>Save changes</button>"

    async def body(page):
        async def repair(pg, target):
            cands = await act.visible_candidates(pg, target.role)
            idx, _usage = ladder.pick(target, cands)
            return await act.exactly_one(pg, cands[idx]) if idx is not None else None

        token = act.REPAIR.set(repair)
        try:
            await act.perform(page, Step(kind="click", target=Target(role="button", name="Save")), timeout_ms=300)
        except act.ActError as e:
            return str(e)
        finally:
            act.REPAIR.reset(token)
        return "clicked"

    assert _chrome_page(html)(body).startswith("I couldn't find exactly one button")


def test_repair_is_offered_only_to_merged_runs(monkeypatch, tmp_path):
    from marble_cognition.personal import act
    from marble_cognition.trust import DO

    ladder_on(monkeypatch, tmp_path, FakeClient())
    h = harness(tmp_path)
    seen = []

    async def spy(page, step, *, guard=None, automatic=False):
        seen.append((automatic, act.REPAIR.get() is not None))

        async def undo():
            pass
        return undo

    h.marble.perform = spy
    h.pause_after_event()
    h.say("accept")  # merged by the person
    assert seen and all(rep for auto, rep in seen if not auto)
    h.tick(after=6)
    seen.clear()
    h.earn(DO)
    h.event(episode="ep9")
    h.tick(after=4.5)  # automatic run at Do
    assert seen and all(auto and not rep for auto, rep in seen)
    assert act.REPAIR.get() is None


def test_repair_tokens_show_on_the_merged_toast(monkeypatch, tmp_path):
    client = FakeClient({"PickOut": A.PickOut(index=0)})
    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path)

    async def perform(page, step, *, guard=None, automatic=False):
        from marble_cognition.personal import act

        await act.REPAIR.get()(page, step.target)

        async def undo():
            pass
        return undo

    async def cands(page, role=""):
        return [Target(role="button", name="Labels (new)")]

    async def one(page, t):
        return object()

    from marble_cognition.personal import act
    monkeypatch.setattr(act, "visible_candidates", cands)
    monkeypatch.setattr(act, "exactly_one", one)
    h.marble.perform = perform
    h.pause_after_event()
    h.say("accept")
    assert h.window.state["tokens"] == f"Leash · model: {ANSWERED} · 2,200 tokens"  # two repaired steps


# --- tier 1d: Option+L when nothing learned fits ------------------------------------------------------------------
def _force_harness(monkeypatch, tmp_path, client, outline):
    from marble_cognition.personal import act

    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path, routines=[])
    client.calls.clear()

    async def cands(page, role=""):
        return list(outline)

    async def one(page, t):
        return object()

    monkeypatch.setattr(act, "visible_candidates", cands)
    monkeypatch.setattr(act, "exactly_one", one)
    h.event()
    h.marble.activity(h.page, "force")
    h.tick()
    return h


def test_option_l_llm_proposal_is_a_pull_request_that_waits_for_merge(monkeypatch, tmp_path):
    client = FakeClient({"NextOut": A.NextOut(index=1, question="Want me to open Labels?")})
    h = _force_harness(monkeypatch, tmp_path, client,
                       [Target(role="link", name="Inbox"), Target(role="button", name="Labels")])
    assert [c["response_format"].__name__ for c in client.calls] == ["NextOut"]
    st = h.window.state
    assert st["kind"] == "offer" and st["accept"] == "Merge" and st["diff"] == [{"field": "click", "after": "Labels"}]
    assert st["tokens"] == f"Leash · model: {ANSWERED} · 1,100 tokens" and h.performed == []
    rid = h.marble._shown.suggestion.routine.rule_id
    assert rid.startswith("llm_") and h.ledger.standing("me", rid).never_auto
    h.say("accept")
    assert [s.target.name for s in h.performed] == ["Labels"]
    h.tick(after=6)
    assert h.ledger.standing("me", rid).accepts == 0  # a model's guess never earns trust


def test_option_l_never_proposes_a_commit(monkeypatch, tmp_path):
    client = FakeClient({"NextOut": A.NextOut(index=0, question="Want me to send it?")})
    h = _force_harness(monkeypatch, tmp_path, client, [Target(role="button", name="Send")])
    assert h.kind == "hint" and h.window.state["text"] == "Nothing I've learned fits here yet."
    assert h.window.state["tokens"].endswith(" · 1,100 tokens") and h.performed == []


def test_option_l_population_prior_comes_before_the_llm(monkeypatch, tmp_path):
    client = FakeClient({"NextOut": A.NextOut(index=0, question="Want me to?")})
    ladder_on(monkeypatch, tmp_path, client)
    h = harness(tmp_path, routines=[])
    client.calls.clear()
    popular = routine(rule_id="pop_x").model_copy(update={"steps": [Step(kind="click", target=Target(role="button", name="Go"))]})


    from marble_cognition.personal.contracts import Suggestion

    async def pop(page, live):
        return Suggestion(routine=popular, episode_id=live.id, confidence=0.5, question="Go?", steps=popular.steps), []

    monkeypatch.setattr(h.marble, "_popular_suggestion", pop)
    h.event()
    h.marble.activity(h.page, "force")
    h.tick()
    assert client.calls == [] and h.kind == "offer"


# --- docs/LLM_LADDER.md must describe Leash as its code behaves (PR #97 backtest findings B and C) --------------------
DOC = Path(__file__).resolve().parents[1] / "docs" / "LLM_LADDER.md"


def _leash_section() -> str:
    text = DOC.read_text(encoding="utf-8")
    return text[text.index("## What Leash adds"):text.index("## Status")]


def test_doc_says_leash_never_re_asks_structured_output():
    sec = " ".join(_leash_section().split())
    assert "Quality fallback: not for Lychee" in sec and "skips that check for structured output" in sec


def test_doc_says_long_messages_go_to_the_large_model():
    assert "messages over 220 chars go to gpt-5.4" in " ".join(_leash_section().split())


def test_no_local_machine_paths_and_leash_rewrites_are_documented():
    """PR #97 backtest nits (D): links must work on GitHub; the doc says what OpenAI actually receives from Leash."""
    root = DOC.parents[1]
    for rel in ("docs/LLM_LADDER.md", "src/marble_cognition/personal/llm_assist.py", "src/marble_cognition/llm.py"):
        assert "/home/user" not in (root / rel).read_text(encoding="utf-8"), rel
    doc = " ".join(DOC.read_text(encoding="utf-8").split())
    assert "https://github.com/Daksh24v/Leash" in doc
    assert "`max_tokens` rewritten to `max_completion_tokens`" in doc and '`reasoning_effort: "low"` added' in doc
    llm_doc = (root / "src/marble_cognition/llm.py").read_text(encoding="utf-8")
    for model in ("``auto``", "``leash``", "``leash-auto``", "``gpt-5.4``", "``gpt-5.4-20*``", "empty or missing"):
        assert model in llm_doc, model
