"""D4: personal/llm_assist.py. Everything runs against a FAKE client; no network, no key, no ~/.marble."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from marble_cognition.personal import llm_assist as A
from marble_cognition.personal.contracts import Episode, LearnedRoutine, PageEvent, Step, Target

SECRETS = ("PLANTED-VALUE-123", "hunter2-PLANTED", "sel-PLANTED-selector", "qtoken-PLANTED", "frag-PLANTED")


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for k in ("MARBLE_LLM_OFF", "MARBLE_LLM_MODEL", "MARBLE_ASSIST_MODEL", "MARBLE_ASSIST_BUDGET_USD", "MARBLE_ASSIST_MAX_CALLS",
              "OPENAI_API_KEY", "OPENAI_BASE_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("MARBLE_ASSIST_CACHE", str(tmp_path / "cache"))
    monkeypatch.setattr(A, "_default", A.LLMAssist())


class FakeClient:
    """Same ``chat.completions.with_raw_response.parse`` shape as the SDK. ``outputs`` are popped per call; an Exception
    instance is raised. ``headers`` are the raw HTTP headers (Leash's ``x-leash-*``); ``model`` is ``response.model``."""

    def __init__(self, outputs, usage=(1000, 100), headers=None, model=None):
        self.outputs = list(outputs)
        self.calls: list[dict] = []
        self.usage = usage
        self.headers = dict(headers or {})
        self.model = model
        self.chat = SimpleNamespace(completions=SimpleNamespace(with_raw_response=SimpleNamespace(parse=self._parse)))

    def _parse(self, **kw):
        self.calls.append(kw)
        out = self.outputs.pop(0) if len(self.outputs) > 1 else self.outputs[0]
        if isinstance(out, Exception):
            raise out
        usage = SimpleNamespace(prompt_tokens=self.usage[0], completion_tokens=self.usage[1]) if self.usage else None
        completion = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=out, refusal=None))],
                                     model=self.model, usage=usage)
        return SimpleNamespace(headers=self.headers, parse=lambda: completion)


def name_out(title="Label new GitHub issues 'triage' after you open them", question="Want me to label it 'triage'?"):
    return A.NameOut(title=title, question=question)


def routine(**kw) -> LearnedRoutine:
    base = dict(rule_id="r1", origin="https://github.com", title="x", support=3, evidence=["e1"],
                trigger=[Step(kind="navigate", url="https://github.com/acme/w/issues/4?tab=" + SECRETS[3] + "#" + SECRETS[4])],
                steps=[Step(kind="click", target=Target(role="button", name="Labels", tag="button", selector="#" + SECRETS[2],
                                                         href="https://github.com/acme/w/labels?q=" + SECRETS[3]), value=SECRETS[0])])
    base.update(kw)
    return LearnedRoutine(**base)


def event(kind="click", name="Submit", value=None, value_class=None, key=None, url="https://github.com/acme/w/issues/new?x=" + SECRETS[3]):
    return PageEvent(ts=1.0, tab_id="t", url=url, origin="https://github.com", title="New issue", kind=kind,
                     target=Target(role="button", name=name, tag="button", selector="#" + SECRETS[2]), value_class=value_class,
                     value=value, key=key)


def episodes() -> list[Episode]:
    def ep(i, end):
        evs = [event("navigate"), event("input", "Title", value=SECRETS[0], value_class="text"),
               event("input", "Password", value=SECRETS[1], value_class="secret"), event("click", end)]
        return Episode(id=i, tab_id="t", origin="https://github.com", started=1, ended=2, events=evs)
    return [ep("a", "Submit"), ep("b", "Save draft")]


def assist(client, tmp_path, **kw) -> A.LLMAssist:
    return A.LLMAssist(client=client, cache_dir=tmp_path / "c", **kw)


# ------------------------------------------------------------------------------------------------ happy paths

def test_name_routine_returns_title_and_question(tmp_path):
    c = FakeClient([name_out()])
    assert assist(c, tmp_path).name_routine(routine()) == ("Label new GitHub issues 'triage' after you open them", "Want me to label it 'triage'?")
    assert c.calls[0]["model"] == "gpt-4.1-mini"
    assert c.calls[0]["response_format"] is A.NameOut


def test_explain_ambiguity_and_classify(tmp_path):
    c = FakeClient([A.AmbiguityOut(question="Do you submit it or save it as a draft?")])
    assert assist(c, tmp_path).explain_ambiguity(episodes()) == "Do you submit it or save it as a draft?"
    c2 = FakeClient([A.RiskOut(risky=True)])
    assert assist(c2, tmp_path).classify_risky(Step(kind="click", target=Target(role="button", name="Pay now"))) is True


def test_ambiguity_needs_a_real_divergence(tmp_path):
    c = FakeClient([A.AmbiguityOut(question="Which one?")])
    a = assist(c, tmp_path)
    assert a.explain_ambiguity(episodes()[:1]) is None
    assert a.explain_ambiguity([episodes()[0], episodes()[0]]) is None
    assert c.calls == []


def test_model_override_order(monkeypatch, tmp_path):
    c = FakeClient([name_out()])
    monkeypatch.setenv("MARBLE_LLM_MODEL", "auto")
    assert assist(c, tmp_path).model == "auto"
    monkeypatch.setenv("MARBLE_ASSIST_MODEL", "gpt-4.1-nano")
    assert assist(c, tmp_path).model == "gpt-4.1-nano"


# ------------------------------------------------------------------------------------------------ off / no key

def test_off_switch_imports_and_calls_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv("MARBLE_LLM_OFF", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(A, "openai_client", lambda **kw: pytest.fail("client built while off"))
    c = FakeClient([name_out()])
    assert A.name_routine(routine()) is None and A.explain_ambiguity(episodes()) is None
    assert A.classify_risky(Step(kind="click")) is None
    assert assist(c, tmp_path).name_routine(routine()) is None  # even with an injected client
    assert c.calls == [] and not (tmp_path / "c").exists()


def test_no_key_returns_none_without_a_client(monkeypatch):
    monkeypatch.setattr(A, "openai_client", lambda **kw: pytest.fail("client built without a key"))
    assert A.name_routine(routine()) is None
    assert A.explain_ambiguity(episodes()) is None
    assert A.classify_risky(Step(kind="click")) is None


def test_openai_not_installed_returns_none(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(A.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(A, "openai_client", lambda **kw: pytest.fail("client built without openai"))
    assert A.name_routine(routine()) is None


# ------------------------------------------------------------------------------------------------ errors, retry, bad output

def test_error_returns_none_with_at_most_one_retry(tmp_path):
    c = FakeClient([TimeoutError("slow")])
    assert assist(c, tmp_path).name_routine(routine()) is None
    assert len(c.calls) == 2  # first try + exactly one retry


def test_retry_recovers(tmp_path):
    c = FakeClient([ConnectionError("blip"), name_out()])
    assert assist(c, tmp_path).name_routine(routine()) is not None
    assert len(c.calls) == 2


def test_client_factory_error_returns_none(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setattr(A, "openai_client", lambda **kw: (_ for _ in ()).throw(RuntimeError("boom")))
    assert A.name_routine(routine()) is None


def test_no_parsed_output_returns_none(tmp_path):
    assert assist(FakeClient([None]), tmp_path).name_routine(routine()) is None


@pytest.mark.parametrize("title,question", [
    ("", "Want me to label it?"),
    ("   ", "Want me to label it?"),
    ("Label issues", "Label it."),
    ("Label issues", ""),
    ("x" * 81, "Want me to?"),
    ("Label issues", "Want me to " + "x" * 120 + "?"),
    ("Label\nissues", "Want me to?"),
])
def test_bad_name_outputs_rejected(tmp_path, title, question):
    c = FakeClient([A.NameOut(title=title, question=question)])
    a = assist(c, tmp_path)
    assert a.name_routine(routine()) is None
    assert not list((tmp_path / "c").glob("[0-9a-f]*.json"))  # nothing bad is cached


def test_bad_ambiguity_outputs_rejected(tmp_path):
    for q in ("Which one", "", "x" * 250 + "?"):
        assert assist(FakeClient([A.AmbiguityOut(question=q)]), tmp_path / q[:3]).explain_ambiguity(episodes()) is None


# ------------------------------------------------------------------------------------------------ cache

def test_cache_hit_makes_no_second_call(tmp_path):
    c = FakeClient([name_out()])
    a = assist(c, tmp_path)
    first = a.name_routine(routine())
    assert a.name_routine(routine()) == first
    assert len(c.calls) == 1
    fresh = assist(FakeClient([name_out(title="other")]), tmp_path)  # a new process with the same cache dir
    assert fresh.name_routine(routine()) == first and fresh._client.calls == []


def test_cache_key_covers_helper_model_and_input(tmp_path):
    a = assist(FakeClient([name_out()]), tmp_path)
    p = A.plan_name_routine(routine())
    assert a.cache_key(p) == a.cache_key(A.plan_name_routine(routine()))
    assert a.cache_key(p) != a.cache_key(A.plan_name_routine(routine(support=9)))
    assert a.cache_key(p) != A.LLMAssist(client=FakeClient([]), cache_dir=tmp_path, model="other").cache_key(p)


def test_cache_dir_env_and_default(monkeypatch, tmp_path):
    monkeypatch.setenv("MARBLE_ASSIST_CACHE", str(tmp_path / "envdir"))
    assert A.LLMAssist().cache_dir == tmp_path / "envdir"
    monkeypatch.delenv("MARBLE_ASSIST_CACHE")
    assert A.LLMAssist().cache_dir.parts[-3:] == (".marble", "personal", "llm_cache")  # not "/": Windows uses "\\"


# ------------------------------------------------------------------------------------------------ spend

def test_spend_is_tracked_from_usage_and_persists(tmp_path):
    a = assist(FakeClient([name_out()], usage=(10_000, 1_000)), tmp_path)
    a.name_routine(routine())
    assert a.spent_usd() == pytest.approx((10_000 * 0.50 + 1_000 * 2.00) / 1e6)
    assert assist(FakeClient([]), tmp_path).spent_usd() == a.spent_usd()  # next process sees it


def test_budget_cap_stops_calls(tmp_path):
    c = FakeClient([name_out()], usage=(1_998_000, 0))  # one call costs ~$0.999: less than a worst case is left
    a = assist(c, tmp_path, budget_usd=1.00)
    assert a.name_routine(routine(support=3)) is not None
    assert a.spent_usd() < 1.00
    assert a.name_routine(routine(support=4)) is None  # the worst case would cross the cap
    a._add_spend(5.0)
    assert a.name_routine(routine(support=5)) is None and a.name_routine(routine(support=3)) is None  # cap hit: even a cache hit
    assert len(c.calls) == 1


def test_zero_budget_and_env_budget(monkeypatch, tmp_path):
    c = FakeClient([name_out()])
    assert assist(c, tmp_path, budget_usd=0).name_routine(routine()) is None
    monkeypatch.setenv("MARBLE_ASSIST_BUDGET_USD", "0")
    assert A.LLMAssist(client=c, cache_dir=tmp_path / "e").name_routine(routine()) is None
    assert c.calls == []


def test_missing_usage_is_charged_the_estimate(tmp_path):
    a = assist(FakeClient([name_out()], usage=None), tmp_path)
    a.name_routine(routine())
    assert a.spent_usd() > 0


def test_max_calls_per_process(tmp_path):
    c = FakeClient([name_out()])
    a = assist(c, tmp_path, max_calls=2)
    assert a.name_routine(routine(support=3)) is not None
    assert a.name_routine(routine(support=4)) is not None
    assert a.name_routine(routine(support=5)) is None
    assert len(c.calls) == 2


# ------------------------------------------------------------------------------------------------ privacy

def _all_payload(c: FakeClient) -> str:
    return json.dumps([kw["messages"] for kw in c.calls], ensure_ascii=False)


def test_planted_values_never_leave_the_machine(tmp_path):
    c = FakeClient([name_out(), A.AmbiguityOut(question="Submit or draft?"), A.RiskOut(risky=False)])
    a = assist(c, tmp_path)
    r = routine()
    a.name_routine(r)
    a.explain_ambiguity(episodes())
    a.classify_risky(r.steps[0], r)
    assert len(c.calls) == 3
    blob = _all_payload(c)
    for s in SECRETS:
        assert s not in blob, s
    assert "fills_a_value" in blob and "secret" in blob  # value_class, not value


def test_sanitiser_allow_list():
    e = event("input", "Email", value=SECRETS[0], value_class="email", key="p")
    d = A.sanitise_event(e)
    assert set(d) == {"kind", "target", "value_class"} and d["value_class"] == "email" and d["target"]["name"] == "Email"
    assert A.sanitise_event(event(key="Enter"))["key"] == "Enter"
    assert A.sanitise_event(event(key="Ctrl+S"))["key"] == "Ctrl+S"
    t = A.sanitise_target(Target(role="link", name="See https://x.test/p?token=" + SECRETS[3], selector="#s", href="https://x.test/a/b?c=" + SECRETS[3]))
    assert t == {"role": "link", "name": "See <link>"}
    assert A.sanitise_step(Step(kind="navigate", url="https://bank.example.test/accounts/42")) == {"kind": "navigate"}


def _keys(obj) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | set().union(*(_keys(v) for v in obj.values()))
    if isinstance(obj, list):
        return set().union(*(_keys(v) for v in obj)) if obj else set()
    return set()


def test_only_permitted_fields_reach_leash(tmp_path):
    """Regression for Omen's review of #81: the real request carries names, roles and kinds only, never where the
    owner works (origin, host, URL or href path, page title, routine title)."""
    c = FakeClient([name_out(), A.AmbiguityOut(question="Submit or draft?"), A.RiskOut(risky=True)])
    a = assist(c, tmp_path)
    r = routine(origin="https://payroll.private-co.example", title="Pay the team on payroll.private-co.example",
                steps=[Step(kind="click", target=Target(role="link", name="Download PDF", href="https://payroll.private-co.example/runs/2026-12.pdf")),
                       Step(kind="navigate", url="https://payroll.private-co.example/approve/run-77")])
    a.name_routine(r)
    a.explain_ambiguity(episodes())
    a.classify_risky(r.steps[0], r)
    assert len(c.calls) == 3
    for kw in c.calls:
        user = json.loads(kw["messages"][1]["content"])
        assert _keys(user) <= A.ALLOWED_KEYS, _keys(user) - A.ALLOWED_KEYS
    blob = _all_payload(c)
    for leak in ("payroll", "private-co", "github.com", "/acme/", "/runs/", "/approve/", "New issue", "http", ".pdf"):
        assert leak not in blob, leak


# ------------------------------------------------------------------------------------------------ merge_risky, request shape

@pytest.mark.parametrize("current,opinion,expected", [
    (True, None, True), (True, False, True), (True, True, True),
    (False, None, False), (False, False, False), (False, True, True),
])
def test_merge_risky_never_turns_risky_off(current, opinion, expected):
    assert A.merge_risky(current, opinion) is expected


def test_no_temperature_is_sent(tmp_path):
    c = FakeClient([name_out(), A.AmbiguityOut(question="Which?"), A.RiskOut(risky=True)])
    a = assist(c, tmp_path)
    a.name_routine(routine())
    a.explain_ambiguity(episodes())
    a.classify_risky(Step(kind="click", target=Target(name="Pay")))
    assert len(c.calls) == 3
    assert all("temperature" not in kw for kw in c.calls)


def test_voice_rules_are_in_the_prompt(tmp_path):
    c = FakeClient([name_out()])
    assist(c, tmp_path).name_routine(routine())
    system = c.calls[0]["messages"][0]["content"]
    assert "first person" in system and "question mark" in system
    assert "Marble Glass README" in open(A.__file__, encoding="utf-8").read()


# ------------------------------------------------------------------------------------------------ billed but unparsed
# PR #97 backtest finding A: a cut-off (finish_reason "length") or refused ("content_filter") answer was billed, but
# raw.parse() raised and only an input estimate was booked, then the call was retried. Book the real usage, once.

def _completion(finish: str, usage=(1000, 300), model="gpt-5.4-2026-03-05"):
    from openai.types.chat import ChatCompletion

    return ChatCompletion.model_validate({
        "id": "c", "object": "chat.completion", "created": 1, "model": model,
        "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": '{"ti'}}],
        "usage": {"prompt_tokens": usage[0], "completion_tokens": usage[1], "total_tokens": sum(usage)}})


class FailingParseClient:
    """``with_raw_response.parse`` returns a raw response whose ``parse()`` raises ``error``; ``text`` is the body."""

    def __init__(self, error, headers=None, text=""):
        self.error, self.headers, self.text, self.calls = error, dict(headers or {}), text, []
        self.chat = SimpleNamespace(completions=SimpleNamespace(with_raw_response=SimpleNamespace(parse=self._parse)))

    def _parse(self, **kw):
        self.calls.append(kw)

        def boom():
            raise self.error
        return SimpleNamespace(headers=self.headers, text=self.text, parse=boom)


HEADERS = {"x-leash-model": "gpt-5.4", "x-leash-reason": "long message", "x-leash-saved-usd": "0.000000"}


@pytest.mark.parametrize("make_error", [
    lambda: __import__("openai").LengthFinishReasonError(completion=_completion("length")),
    lambda: __import__("openai").ContentFilterFinishReasonError(completion=_completion("content_filter")),
])
def test_cut_off_or_refused_answer_books_its_real_usage_once(tmp_path, make_error):
    pytest.importorskip("openai")  # optional `llm` extra; CI runs `uv sync --locked` without it
    c = FailingParseClient(make_error(), headers=HEADERS)
    a = assist(c, tmp_path)
    result, usage = a.run_metered(A.plan_name_routine(routine()))
    assert result is None and len(c.calls) == 1  # not retried: the same prompt would be cut off again
    assert (usage.tokens, usage.model, usage.reason, usage.saved_usd) == (1300, "gpt-5.4", "long message", 0.0)
    assert a.spent_usd() == pytest.approx(A.cost_usd("gpt-5.4", 1000, 300), abs=1e-6)
    assert a.spent_tokens() == 1300


def test_unparseable_answer_books_usage_from_the_raw_body(tmp_path):
    body = json.dumps({"model": "gpt-5.4-mini-2026-03-05",
                       "usage": {"prompt_tokens": 800, "completion_tokens": 120, "total_tokens": 920}})
    c = FailingParseClient(ValueError("not the schema"), text=body)  # no x-leash-* headers: model from the body
    a = assist(c, tmp_path)
    result, usage = a.run_metered(A.plan_name_routine(routine()))
    assert result is None and len(c.calls) == 1
    assert (usage.tokens, usage.model) == (920, "gpt-5.4-mini-2026-03-05")
    assert a.spent_usd() == pytest.approx(A.cost_usd("gpt-5.4-mini-2026-03-05", 800, 120), abs=1e-6)


def test_unparseable_answer_without_usage_is_charged_the_worst_case(tmp_path):
    c = FailingParseClient(ValueError("garbage"), text="not json")
    a = assist(c, tmp_path, model="auto")
    plan = A.plan_name_routine(routine())
    _, usage = a.run_metered(plan)
    assert usage.tokens == 0 and a.spent_usd() == pytest.approx(A.estimate_usd("auto", plan, attempts=1), abs=1e-6)
