"""make_reply_data.py with a fake OpenAI client: CI never touches the network."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


M = _load("make_reply_data")


class FakeCompletions:
    """Generator labels from the spec; labeller agrees except on replies containing 'DISAGREE'."""

    def __init__(self, dup: bool = False):
        self.calls: list[dict] = []
        self.dup = dup
        self.n = 0

    def parse(self, *, model, messages, response_format, max_completion_tokens):
        self.calls.append({"model": model, "schema": response_format.__name__, "messages": messages})
        user = messages[-1]["content"]
        if response_format is M.GeneratedBatch:
            k = int(re.search(r"Write (\d+) replies", user).group(1))
            m = re.search(r"reply_issue=(\w+)", user)
            issue = m.group(1) if m else "none"
            replies = []
            for i in range(k):
                self.n += 1
                text = "Same reply every time." if self.dup else f"Fictional reply {self.n} about {issue}."
                if i == 0 and not self.dup:
                    text += " DISAGREE"
                replies.append(M.GeneratedReply(reply=text, reply_issue=issue, promise="none",
                                                promise_hedged=False, promise_conditional=False))
            parsed = M.GeneratedBatch(replies=replies)
        else:
            labels = []
            for line in user.splitlines()[1:]:
                idx, text = line.split(". ", 1)
                issue = re.search(r"about (\w+)", text)
                issue = issue.group(1) if issue else "none"
                promise = "vague" if "DISAGREE" in text else "none"
                labels.append(M.LabeledReply(index=int(idx), reply_issue=issue, promise=promise,
                                             promise_hedged=False, promise_conditional=False))
            parsed = M.LabeledBatch(labels=labels)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(parsed=parsed, refusal=None))],
                               usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=500))


class FakeClient:
    def __init__(self, **kw):
        self.chat = SimpleNamespace(completions=FakeCompletions(**kw))
        self.models = SimpleNamespace(list=lambda: [SimpleNamespace(id="model-b"), SimpleNamespace(id="model-a")])


def test_run_keeps_only_agreed_rows_and_logs_spend(tmp_path):
    client = FakeClient()
    ledger = tmp_path / "LEDGER.md"
    ledger.write_text("# Ledger\n", encoding="utf-8")
    out = tmp_path / "replies.jsonl"
    s = M.run(client, "gpt-4o-mini", n=36, budget=5.0, out_path=out, ledger_path=ledger, batch=12)

    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert s["generated"] == 36 and s["kept"] == 33 == len(rows)  # one DISAGREE row per batch dropped
    assert all("DISAGREE" not in r["reply"] for r in rows)
    assert rows[0]["id"] == "R0001" and set(rows[0]) >= {"reply", "reply_issue", "promise", "promise_hedged",
                                                          "promise_conditional", "spec"}
    rejected = (tmp_path / "replies_disagreements.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rejected) == 3 and json.loads(rejected[0])["second_pass"]["promise"] == "vague"
    # 3 generate + 3 label calls, each 1000 in / 500 out at gpt-4o-mini prices
    assert s["calls"] == 6 and s["input_tokens"] == 6000 and s["output_tokens"] == 3000
    assert s["est_cost_usd"] == pytest.approx((6000 * 0.15 + 3000 * 0.60) / 1e6, abs=1e-4)
    assert {c["schema"] for c in client.chat.completions.calls} == {"GeneratedBatch", "LabeledBatch"}
    # label pass is separate: it never sees the generator's labels
    label_msgs = [c["messages"][-1]["content"] for c in client.chat.completions.calls if c["schema"] == "LabeledBatch"]
    assert all("reply_issue=" not in m for m in label_msgs)
    led = ledger.read_text(encoding="utf-8")
    assert "| L11-data |" in led and "kept 33/36" in led and "gpt-4o-mini" in led
    assert "sk-" not in led


def test_every_label_value_is_targeted():
    text = " ".join(M.SPECS)
    for issue in ("bank_details", "already_paid", "not_received", "copy", "wrong_amount", "dispute", "partial",
                  "contact_change", "cant_pay", "none"):
        assert f"reply_issue={issue}" in text
    for p in ("dated", "vague", "negated", "none"):
        assert f"promise={p}" in text
    for hard in ("paid last Friday", "sarcasm", "two issues at once", "negation"):
        assert hard in text.lower() or hard in text


def test_budget_aborts_before_overspending(tmp_path):
    client = FakeClient()
    ledger = tmp_path / "LEDGER.md"
    s = M.run(client, "unknown-model", n=400, budget=0.01, out_path=tmp_path / "r.jsonl", ledger_path=ledger)
    assert s["aborted"] and s["calls"] == 0  # worst case of the first call already exceeds the cap
    assert s["est_cost_usd"] <= 0.01
    assert "ABORTED" in ledger.read_text(encoding="utf-8")


def test_budget_stops_mid_run(tmp_path):
    client = FakeClient()
    # gpt-4o-mini worst case per generate call ~ 6000*0.6/1e6 = $0.0036 + input; cap allows only a few calls
    s = M.run(client, "gpt-4o-mini", n=400, budget=0.012, out_path=tmp_path / "r.jsonl", ledger_path=None)
    assert s["aborted"] and 0 < s["calls"] < 2 * 34 and s["est_cost_usd"] <= 0.012


def test_duplicates_are_dropped(tmp_path):
    client = FakeClient(dup=True)
    s = M.run(client, "gpt-4o-mini", n=24, out_path=tmp_path / "r.jsonl", ledger_path=None)
    assert s["generated"] == 1  # 24 identical replies -> one row; the second batch has nothing new to label
    assert [c["schema"] for c in client.chat.completions.calls] == ["GeneratedBatch", "LabeledBatch", "GeneratedBatch"]


def test_prices():
    assert M.prices_for("gpt-4o-mini-2024-07-18") == (0.15, 0.60)
    assert M.prices_for("brand-new-model") == M.FALLBACK_PRICE
    assert M.prices_for("gpt-4o-mini", 1.0, 2.0) == (1.0, 2.0)


def test_main_with_injected_client(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(M, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("OPENAI_DATA_MODEL", raising=False)
    assert M.main(["--list-models"], client=FakeClient()) == 0
    assert capsys.readouterr().out.split() == ["model-a", "model-b"]
    assert M.main(["--out", str(tmp_path / "r.jsonl")], client=FakeClient()) == 2  # no model configured
    monkeypatch.setenv("OPENAI_DATA_MODEL", "gpt-4o-mini")
    rc = M.main(["--n", "12", "--out", str(tmp_path / "r.jsonl"), "--ledger", str(tmp_path / "L.md")],
                client=FakeClient())
    assert rc == 0 and (tmp_path / "r.jsonl").exists()


def test_main_without_key_never_calls_network(monkeypatch):
    monkeypatch.setattr(M, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert M.main([]) == 2


def test_dry_run_prints_plan_and_makes_no_call(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(M, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("MARBLE_LLM_MODEL", raising=False)
    monkeypatch.setattr(M, "openai_client", lambda **k: pytest.fail("dry run must not build a client"))
    assert M.main(["--dry-run", "--model", "gpt-4o-mini", "--n", "400", "--out", str(tmp_path / "x.jsonl")]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and '"planned_calls": 68' in out and '"model": "gpt-4o-mini"' in out
    assert not (tmp_path / "x.jsonl").exists()


def test_max_calls_stops_before_the_next_call(tmp_path):
    client = FakeClient()
    s = M.run(client, "gpt-4o-mini", n=400, out_path=tmp_path / "r.jsonl", ledger_path=None, max_calls=4)
    assert s["calls"] == 4 == len(client.chat.completions.calls) and "max-calls" in s["aborted"]


def test_manifest_records_model_usage_and_cost(tmp_path):
    out = tmp_path / "replies_llm.jsonl"
    M.run(FakeClient(), "gpt-4o-mini", n=12, out_path=out, ledger_path=None)
    man = json.loads((tmp_path / "replies_llm.manifest.json").read_text(encoding="utf-8"))
    assert man["model"] == "gpt-4o-mini" and man["calls"] == 2 and man["synthetic"] is True
    assert man["input_tokens"] == 2000 and man["output_tokens"] == 1000 and man["est_cost_usd"] > 0


def test_never_overwrites_existing_data(tmp_path):
    out = tmp_path / "r.jsonl"
    out.write_text("keep me\n", encoding="utf-8")
    client = FakeClient()
    with pytest.raises(FileExistsError):
        M.run(client, "gpt-4o-mini", n=12, out_path=out, ledger_path=None)
    assert out.read_text(encoding="utf-8") == "keep me\n" and not client.chat.completions.calls
    with pytest.raises(FileExistsError):
        M.run(client, "gpt-4o-mini", n=12, out_path=M.TEMPLATE_DATA, ledger_path=None)


def test_replies_with_real_world_identifiers_are_dropped():
    for bad in ("Mail me at jo.smith@acme.com", "see https://pay.example.com/x", "call +49 170 1234567"):
        assert M.looks_real(bad)
    assert not M.looks_real("We will pay on the 14th, invoice INV-204 attached.")


def test_clients_come_from_the_llm_helper(monkeypatch):
    from marble_cognition.learn import text
    calls = []
    monkeypatch.setattr(text, "openai_client", lambda **k: calls.append(k) or "client")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.delenv("MARBLE_OFFLINE", raising=False)
    assert text.LLMExtractor.from_env(cache_dir="x").client == "client" and calls == [{}]
    monkeypatch.setenv("MARBLE_LLM_MODEL", "auto")
    assert text.LLMExtractor(client=None).model == "auto"
