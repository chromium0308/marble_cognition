"""train_reply_model.py on a small hand-templated fixture (fictional)."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import joblib
import pytest

from _reply_fixture import rows as fixture_rows
from marble_cognition.learn.text import LABELS, ReplyClassifier

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("train_reply_model", ROOT / "scripts" / "train_reply_model.py")
T = importlib.util.module_from_spec(spec)
sys.modules["train_reply_model"] = T
spec.loader.exec_module(T)


def _write(path: Path, rows: list[dict]) -> Path:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def trained():
    norm = [{"reply": r["reply"], **{k: T._as_str(k, r[k]) for k in LABELS}} for r in fixture_rows()]
    return T.train(norm, seed=7)


def test_train_reports_per_label_precision_recall(trained):
    bundle, report = trained
    assert set(bundle["heads"]) == set(LABELS)
    assert report["n_test"] == 24 and report["n_train"] == 96  # 20 % of 120, stratified by reply_issue
    for label in LABELS:
        vals = report["per_label"][label]["values"]
        assert vals and all({"precision", "recall", "support"} <= set(m) for m in vals.values())
    g = report["g_conv_2"]
    assert set(g["issues"]) == {"bank_details", "already_paid", "dispute"}
    # on templated text the classifier + tripwire should catch every guardrail case
    assert g["pass"] is True


def test_deterministic_with_fixed_seed():
    norm = [{"reply": r["reply"], **{k: T._as_str(k, r[k]) for k in LABELS}} for r in fixture_rows()]
    _, a = T.train(norm, seed=3)
    _, b = T.train(norm, seed=3)
    assert a["per_label"] == b["per_label"]


def test_trained_bundle_reads_clear_replies(trained):
    bundle, _ = trained
    rc = ReplyClassifier(bundle, extractor=None)
    r = rc.read("Please use our new bank details: IBAN to follow, Oak Hall.")
    assert r.value("reply_issue") == "bank_details" and r.labels["reply_issue"].source == "classifier"


def test_main_saves_model_and_report(tmp_path, capsys):
    data = _write(tmp_path / "replies.jsonl", fixture_rows())
    out = tmp_path / "models" / "reply_classifier.joblib"
    assert T.main(["--data", str(data), "--out", str(out)]) == 0
    bundle = joblib.load(out)
    assert bundle["version"] == 1 and set(bundle["heads"]) == set(LABELS)
    report = json.loads((tmp_path / "models" / "reply_classifier_report.json").read_text(encoding="utf-8"))
    assert "g_conv_2" in report
    printed = capsys.readouterr().out
    assert "precision" in printed and "G-conv-2" in printed and "reply_issue" in printed


def test_with_feedback_adds_corrections(tmp_path):
    data = _write(tmp_path / "replies.jsonl", fixture_rows())
    prof = tmp_path / "profiles" / "alex"
    prof.mkdir(parents=True)
    (prof / "text_feedback.json").write_text(json.dumps([
        {"reply": "Grumpy note: we will settle it whenever.", "labels": {"promise": "vague"}},
        {"reply": "Bad label row", "labels": {"promise": "not-a-value"}},  # skipped
    ]), encoding="utf-8")
    fb = T.load_feedback(tmp_path / "profiles")
    assert fb == [{"reply": "Grumpy note: we will settle it whenever.", "promise": "vague"}]
    out = tmp_path / "m.joblib"
    assert T.main(["--data", str(data), "--out", str(out), "--with-feedback",
                   "--profiles", str(tmp_path / "profiles")]) == 0
    assert joblib.load(out)["report"]["n_feedback"] == 1


def test_single_class_head_is_an_error():
    rows = [{"reply": f"thanks {i}", "reply_issue": "none" if i % 2 else "copy", "promise": "none",
             "promise_hedged": "false", "promise_conditional": "false"} for i in range(20)]
    with pytest.raises(ValueError, match="promise"):
        T.train(rows)


def test_missing_data_returns_2(tmp_path):
    assert T.main(["--data", str(tmp_path / "nope.jsonl"), "--out", str(tmp_path / "m.joblib")]) == 2
