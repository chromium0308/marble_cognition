"""Lychee's LLM draft step (through Leash): off by default, falls back silently, shows in the preview before any write,
replays offline, and the readout shows only what Leash reported. Fake client, fake stats endpoint: no network, no spend."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from marble_cognition import llm
from marble_cognition.lychee import draft as D
from test_lychee_runtime import BUG, Rig, accept_all, accept_msg, file_and_reply


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("LYCHEE_LLM", "LYCHEE_LLM_BASE_URL", "LYCHEE_LLM_MODEL", "LYCHEE_LLM_CACHE", "OPENAI_BASE_URL", "OPENAI_API_KEY",
              "LYCHEE_LEASH_STATS_URL"):
        monkeypatch.delenv(k, raising=False)


class FakeResponses:
    def __init__(self, owner):
        self.owner = owner

    def parse(self, **kw):
        self.owner.calls.append(kw)
        if self.owner.error:
            raise self.owner.error
        wire = D.WireDraft(summary="Checkout freezes on Firefox after 2.4. ", description="1. open cart\n2. Place order\nSpinner never stops.")
        return SimpleNamespace(output_parsed=wire, usage=SimpleNamespace(input_tokens=300, output_tokens=112, total_tokens=412))


class FakeClient:
    def __init__(self, error=None):
        self.calls, self.error = [], error
        self.responses = FakeResponses(self)


class FakeLeash:
    """Stands in for GET /api/stats: the first read (before the call) has an old entry; later reads add a new lychee entry."""

    def __init__(self, entry=None):
        self.n = 0
        self.entry = ({"id": "e2", "ts": 20, "app": "lychee", "model": "small", "tokens": 412, "cost": 0.0003, "baseline": 0.0005,
                       "saved": 0.0002} if entry is None else entry)

    def __call__(self):
        self.n += 1
        log = [{"id": "e1", "ts": 10, "app": "lychee", "cost": 9.0, "saved": 9.0}, {"id": "e9", "ts": 30, "app": "marble", "cost": 7.0}]
        if self.n % 2 == 0 and self.entry:  # reads come in pairs: (before, after)
            log.append(self.entry)
        return {"version": "x", "log": log, "apps": [{"app": "lychee", "requests": 2, "cost": 0.5}]}


def drafter(tmp_path, mode="live", client=None, stats=None, **kw):
    return D.Drafter(mode, client=client or FakeClient(), stats=stats or FakeLeash(), cache_dir=tmp_path / "cache", **kw)


def to_preview(rig):
    accept_all(rig, answer=1)
    return dict(rig.slack.views[-1]["fields"]), rig.slack.views[-1]


# --- off by default ---------------------------------------------------------------------------------------------------
def test_off_by_default_and_flag_or_env_turns_it_on(monkeypatch):
    assert D.mode_from({}) == "off" and D.Drafter.from_env() is None
    assert D.mode_from({"LYCHEE_LLM": "0"}) == "off" and D.mode_from({"LYCHEE_LLM": "1"}) == "live"
    assert D.mode_from({"LYCHEE_LLM": "replay"}) == "replay" and D.mode_from({}, flag=True) == "live"
    monkeypatch.setenv("LYCHEE_LLM", "replay")
    assert D.Drafter.from_env().mode == "replay"


def test_step_off_preview_is_the_deterministic_one(tmp_path):
    rig = Rig(tmp_path, [BUG])
    assert rig.rt.drafter is None
    rows, view = to_preview(rig)
    assert rows["Summary"] == "Checkout page freezes on Firefox" and rows["Steps to reproduce"].startswith("1. open the cart")
    assert view["sub"] == ""
    file_and_reply(rig)
    assert rig.ex.filed[0][1]["summary"] == "Checkout page freezes on Firefox"


# --- the draft appears in the preview before anything is filed ------------------------------------------------------------
def test_draft_shows_in_preview_before_filing_and_only_replaces_summary_and_steps(tmp_path):
    client = FakeClient()
    rig = Rig(tmp_path, [BUG])
    rig.rt.drafter = drafter(tmp_path, client=client)
    rows, view = to_preview(rig)
    assert rows["Summary"] == "Checkout freezes on Firefox after 2.4"
    assert rows["Steps to reproduce"].startswith("1. open cart")
    assert rows["Priority"] == "P2" and rows["Component"] == "Checkout" and "firefox" in rows["Labels"]  # the recipe's, untouched
    assert view["sub"] == "Drafted via Leash · 412 tokens · $0.0003 · baseline $0.0005 · saved $0.0002 (Leash)"
    assert not rig.ex.filed, "nothing is written before the Tab on the preview"
    assert len(client.calls) == 1 and "temperature" not in client.calls[0] and client.calls[0]["model"] == "auto"
    file_and_reply(rig)
    assert rig.ex.filed[0][1]["summary"] == "Checkout freezes on Firefox after 2.4"  # exactly what the person saw


def test_nothing_is_drafted_or_filed_without_confirmation(tmp_path):
    client = FakeClient()
    rig = Rig(tmp_path, [BUG])
    rig.rt.drafter = drafter(tmp_path, client=client)
    rig.advance(3000)
    assert rig.rt.mode == "offer" and not client.calls  # no call just for noticing a bug
    rig.rt.handle({"kind": "dismiss"})
    assert not client.calls and not rig.ex.filed
    rig2 = Rig(tmp_path / "c", [BUG])
    rig2.rt.drafter = drafter(tmp_path, client=client)
    accept_all(rig2)
    assert rig2.rt.mode == "preview" and len(client.calls) == 1
    rig2.rt.handle({"kind": "dismiss"})  # Esc in the preview
    assert not rig2.ex.filed and not rig2.ex.replied


# --- fallback ---------------------------------------------------------------------------------------------------------
def test_no_key_falls_back_without_calling(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(llm, "openai_client", lambda **kw: made.append(kw))
    d = D.Drafter("live", cache_dir=tmp_path / "cache", stats=FakeLeash())
    assert d.draft(BUG["text"]) is None and not made
    rig = Rig(tmp_path, [BUG])
    rig.rt.drafter = d
    rows, view = to_preview(rig)
    assert rows["Summary"] == "Checkout page freezes on Firefox" and view["sub"] == ""


@pytest.mark.parametrize("err", [TimeoutError("timed out"), RuntimeError("503")])
def test_call_error_or_timeout_falls_back_and_writes_no_cache(tmp_path, err):
    d = drafter(tmp_path, client=FakeClient(error=err))
    assert d.draft(BUG["text"]) is None
    assert not (tmp_path / "cache").exists()
    rig = Rig(tmp_path, [BUG])
    rig.rt.drafter = d
    rows, _ = to_preview(rig)
    assert rows["Summary"] == "Checkout page freezes on Firefox"


def test_client_is_built_with_the_lychee_leash_path_and_env_overrides(monkeypatch, tmp_path):
    made = []
    fake = SimpleNamespace(responses=FakeResponses(SimpleNamespace(calls=[], error=None)))
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda **kw: made.append(kw) or fake))
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://elsewhere/v1")  # main's global base URL must not win over Lychee's own path
    D.Drafter("live", cache_dir=tmp_path, stats=lambda: None).draft(BUG["text"])
    assert made[0]["base_url"] == "http://127.0.0.1:4141/app/lychee/v1"
    monkeypatch.setenv("LYCHEE_LLM_BASE_URL", "http://127.0.0.1:9/app/x/v1")
    D.Drafter("live", cache_dir=tmp_path, stats=lambda: None).draft(BUG["text"])
    assert made[1]["base_url"] == "http://127.0.0.1:9/app/x/v1"
    assert D.Drafter("live").model == "auto"
    monkeypatch.setenv("LYCHEE_LLM_MODEL", "m1")
    assert D.Drafter("live").model == "m1"


def test_main_llm_client_behaviour_is_unchanged(monkeypatch):
    built = []
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=lambda **kw: built.append(kw) or kw))
    llm.openai_client(timeout=3)
    monkeypatch.setenv("OPENAI_BASE_URL", "http://x/v1")
    llm.openai_client(timeout=3)
    assert built == [{"timeout": 3}, {"timeout": 3, "base_url": "http://x/v1"}]


# --- record + replay --------------------------------------------------------------------------------------------------
def test_record_then_replay_offline_with_recorded_numbers(tmp_path):
    live = drafter(tmp_path)
    d = live.draft(BUG["text"])
    assert d["source"] == "live" and d["usage"]["total_tokens"] == 412 and d["leash"]["saved"] == 0.0002
    (f,) = (tmp_path / "cache").glob("*.json")
    rec = json.loads(f.read_text())
    assert rec["leash"]["cost"] == 0.0003 and rec["leash"]["leash_entry"] == "e2" and rec["leash"]["app_totals"]["cost"] == 0.5
    assert f.stem == D.cache_key("auto", BUG["text"])

    offline = D.Drafter("replay", cache_dir=tmp_path / "cache", client=None, stats=lambda: pytest.fail("replay must not touch the network"))
    r = offline.draft(BUG["text"])
    assert r["source"] == "replay" and r["summary"] == "Checkout freezes on Firefox after 2.4"
    assert offline.line(r) == "Drafted via Leash · 412 tokens · $0.0003 · baseline $0.0005 · saved $0.0002 (Leash) · recorded"
    assert offline.draft("a message that was never recorded") is None  # a miss: deterministic fields
    assert D.cache_key("auto", BUG["text"]) != D.cache_key("other", BUG["text"])

    rig = Rig(tmp_path / "r", [BUG])
    rig.rt.drafter = offline
    rows, view = to_preview(rig)
    assert rows["Summary"] == "Checkout freezes on Firefox after 2.4" and view["sub"].endswith("· recorded")


# --- the readout shows only what Leash reported -----------------------------------------------------------------------------
def test_readout_omits_fields_leash_did_not_report(tmp_path):
    d = drafter(tmp_path, stats=FakeLeash({"id": "e2", "ts": 20, "app": "lychee", "cost": 0.0003}))
    r = d.draft(BUG["text"])
    assert d.line(r) == "Drafted via Leash · $0.0003 (Leash)"  # no tokens, no savings invented
    assert r["usage"]["total_tokens"] == 412  # the response's own usage is kept in the record but not shown as Leash's


def test_no_new_lychee_entry_means_no_numbers_and_never_an_estimate(tmp_path):
    d = drafter(tmp_path, stats=FakeLeash(entry={}))  # the log gained nothing for lychee
    r = d.draft(BUG["text"])
    assert r["leash"] == {} and d.line(r) == "Drafted by AI"
    unreachable = drafter(tmp_path, stats=lambda: None)
    assert unreachable.line(unreachable.draft("it is broken again")) == "Drafted by AI"


def test_other_apps_and_old_entries_are_not_picked():
    before = {"log": [{"id": "a", "ts": 1, "app": "lychee", "cost": 5}]}
    after = {"log": before["log"] + [{"id": "b", "ts": 5, "app": "marble", "cost": 6},
                                      {"id": "c", "ts": 4, "app": "lychee", "input": 10, "output": 4, "saved": 0.5}]}
    out = D.leash_readout(before, after)
    assert out == {"input": 10, "output": 4, "saved": 0.5, "leash_entry": "c"}
    assert D.readout_line(out, recorded=False) == "Drafted via Leash · in 10 · out 4 tokens · saved $0.5000 (Leash)"


def test_stats_url_comes_from_the_base_url_origin():
    assert D.stats_url("http://127.0.0.1:4141/app/lychee/v1") == "http://127.0.0.1:4141/api/stats"


# --- the runner script ----------------------------------------------------------------------------------------------------
def test_record_script_dry_run_makes_no_call_and_never_prints_a_key(capsys, monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("lychee_llm_record", Path(__file__).parents[1] / "scripts" / "lychee_llm_record.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-SECRET")
    assert mod.main(["--dry-run", "--cache-dir", str(tmp_path / "c")]) == 0
    out = capsys.readouterr().out
    assert "dry run" in out and "sk-SECRET" not in out and "3 call(s) planned" in out and not (tmp_path / "c").exists()
    monkeypatch.delenv("OPENAI_API_KEY")
    assert mod.main(["--cache-dir", str(tmp_path / "c")]) == 2


def test_replay_finds_the_committed_live_recordings_with_the_default_model(monkeypatch):
    """The committed live drafts were recorded with gpt-4.1-mini (Leash refused auto routing); replay with the
    default model and no key or network still serves them."""
    monkeypatch.delenv("LYCHEE_LLM_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    recorded = [p for p in D.CACHE_DIR.glob("*.json")]
    assert len(recorded) >= 3
    texts = {json.loads(p.read_text())["model"] for p in recorded}
    assert texts == {"gpt-4.1-mini"}
    from marble_cognition.lychee.desks import DESKS_DIR
    from marble_cognition.lychee.matcher import is_task
    data = json.loads((DESKS_DIR / "messages.json").read_text(encoding="utf-8"))
    msgs = [m["text"] for m in data["seed"] + data["queue"] if is_task(m["text"])[0]]
    d = D.Drafter("replay")
    got = [d.draft(t) for t in msgs]
    assert all(g is not None and g["source"] == "replay" for g in got), got
