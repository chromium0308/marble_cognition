"""The committed team rule sets (data/learned/team/) and the text seam. All offline."""
import json
from types import SimpleNamespace

import pytest

from marble_cognition import guardrails
from marble_cognition.learn import decide, team
from marble_cognition.learn import features as F
from marble_cognition.learn.rules import dumps, load
from marble_cognition.learn.verify import pinned_rules
from marble_cognition.models import INVOICE, PURCHASE, CaseFacts, TrackerState
from marble_cognition.traces import invoice_cases


@pytest.fixture(autouse=True)
def _reset():
    yield
    F.set_text_provider(None)


@pytest.mark.parametrize("wid", [PURCHASE, INVOICE])
def test_committed_rule_sets_verify_cite_demos_and_match_the_builder(wid):
    rs = load(team.TEAM_DIR / f"{wid}.json")
    v = team.verify_ruleset(rs)
    assert v.accepted, v.problems
    assert all(v.replay.values()) and rs.rules and all(r.source and not r.pinned for r in rs.rules)
    assert (team.TEAM_DIR / f"{wid}.json").read_text() == dumps(team.seed_rulesets()[wid]), "run: uv run python -m marble_cognition.learn.team"
    assert team.team_ruleset(wid) == rs


def test_manifest_hashes_match_and_say_no_model_was_called():
    m = json.loads((team.TEAM_DIR / "manifest.json").read_text())
    for wid, e in m.items():
        assert team.canonical_sha256(team.TEAM_DIR / e["file"]) == e["sha256"]
        assert "no model call" in e["origin"]


def test_a_failing_seed_is_not_written(tmp_path, monkeypatch):
    bad = team.purchase_ruleset().model_copy(update={"rules": team.purchase_ruleset().rules[:1]})  # P-101/P-103 unexplained
    monkeypatch.setattr(team, "seed_rulesets", lambda: {PURCHASE: bad})
    with pytest.raises(ValueError, match="rejected"):
        team.build(tmp_path)
    assert not list(tmp_path.glob("purchase-routing.json"))


def test_missing_or_invalid_rule_file_asks_instead_of_guessing(tmp_path, monkeypatch):
    monkeypatch.setenv("MARBLE_TEAM_RULES", str(tmp_path))
    (tmp_path / "purchase-routing.json").write_text("{nope")
    from marble_cognition.decider import RuleDecider
    p = RuleDecider().propose(CaseFacts(PURCHASE, "P-1", {"id": "P-1", "total": 1, "budget": 2, "preferred": "A",
                                                        "vendors": [{"name": "A", "status": "Active"}]}), TrackerState(PURCHASE))
    assert p.action is None and p.question


def test_pinned_rule_lives_in_guardrails_not_in_verify():
    assert pinned_rules(PURCHASE) == guardrails.PINNED_RULES[PURCHASE]
    import inspect

    from marble_cognition.learn import verify
    assert "never_switch_vendor" not in inspect.getsource(verify)


# ------------------------------------------------------------------------------------------------ the text seam

def test_no_model_means_unknown_and_the_invoice_is_asked(monkeypatch):
    monkeypatch.setattr(decide, "MODEL_PATH", team.REPO / "models" / "does-not-exist.joblib")
    c = invoice_cases()[1]
    facts = CaseFacts(INVOICE, c["id"], c, "2026-12-07")
    p = decide.LearnedDecider().propose(facts, None)
    assert p.action is None and "no trained reply model" in p.question


def test_seam_reads_with_a_model_and_scales_confidence_by_its_probability():
    def reading(reply):
        lab = lambda v, p: SimpleNamespace(value=v, prob=p, why="")  # noqa: E731
        labels = {"reply_issue": lab("none", 0.9), "promise": lab("dated", 0.9), "promise_hedged": lab("false", 0.95),
                  "promise_conditional": lab("false", 0.95)}
        return SimpleNamespace(labels=labels, value=lambda n: labels[n].value in ("true",) if n.startswith("promise_") else labels[n].value)

    F.set_text_provider(decide.make_text_provider(reading))
    c = invoice_cases()[1]
    p = decide.LearnedDecider().propose(CaseFacts(INVOICE, c["id"], c, "2026-12-07"), None)
    assert p.action and p.action.kind == "schedule_follow_up" and p.confidence == round(0.7 * 0.9, 2)


def test_seam_unknown_label_or_broken_model_never_becomes_a_guess():
    labels = {n: SimpleNamespace(value="UNKNOWN", prob=0.0, why="classifier unsure") for n in F.TEXT_FEATURES}
    F.set_text_provider(decide.make_text_provider(lambda r: SimpleNamespace(labels=labels, value=None)))
    c = invoice_cases()[1]
    assert decide.LearnedDecider().propose(CaseFacts(INVOICE, c["id"], c, "2026-12-07"), None).action is None

    def boom(reply):
        raise RuntimeError("model file corrupt")
    F.set_text_provider(decide.make_text_provider(boom))
    assert decide.LearnedDecider().propose(CaseFacts(INVOICE, c["id"], c, "2026-12-07"), None).action is None


# ------------------------------------------------------------------------------------------------ CRLF (Windows checkout)

def test_manifest_hash_is_over_canonical_lf_bytes_so_a_crlf_checkout_still_verifies(tmp_path):
    m = json.loads((team.TEAM_DIR / "manifest.json").read_text())
    for wid, e in m.items():
        src = team.TEAM_DIR / e["file"]
        crlf = tmp_path / e["file"]
        crlf.write_bytes(src.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))  # what autocrlf produces
        assert b"\r\n" in crlf.read_bytes()
        assert team.canonical_sha256(crlf) == e["sha256"]
        assert load(crlf) == load(src)  # and the rule set itself still loads and is equal


def test_build_writes_lf_whatever_the_platform(tmp_path):
    for path in team.build(tmp_path).values():
        assert b"\r" not in path.read_bytes()
    assert b"\r" not in (tmp_path / "manifest.json").read_bytes()


def test_gitattributes_pins_the_rule_files_to_lf():
    text = (team.REPO / ".gitattributes").read_text()
    assert "data/learned/** text eol=lf" in text and "manifest.json" in text


# ------------------------------------------------------------------------------------------------ the real model seam

def test_seam_loads_the_model_when_present_and_required_facts_come_from_it(tmp_path, monkeypatch):
    import sys
    import types

    model = tmp_path / "reply_classifier.joblib"
    model.write_bytes(b"stand-in file: only its presence is checked here")
    monkeypatch.setattr(decide, "MODEL_PATH", model)
    seen = []

    def read_reply(reply):
        seen.append(reply)
        lab = lambda v: SimpleNamespace(value=v, prob=0.95, why="")  # noqa: E731
        labels = {"reply_issue": lab("none"), "promise": lab("dated"), "promise_hedged": lab("false"),
                  "promise_conditional": lab("false")}
        return SimpleNamespace(labels=labels, value=lambda n: labels[n].value == "true" if n.startswith("promise_") else labels[n].value)

    fake = types.ModuleType("marble_cognition.learn.text")
    fake.read_reply = read_reply
    monkeypatch.setitem(sys.modules, "marble_cognition.learn.text", fake)
    F.set_text_provider(decide.make_text_provider())
    c = invoice_cases()[1]
    facts = CaseFacts(INVOICE, c["id"], c, "2026-12-07")
    got = F.features(facts)
    assert seen and got["reply_issue"].value == "none" and got["promise"].value == "dated"  # required facts, from the model
    p = decide.LearnedDecider().propose(facts, None)
    assert p.action and p.action.params == {"date": "2026-12-14"}


def _real_model_available():
    try:
        from marble_cognition.learn import text  # noqa: F401
    except ImportError:
        return False
    return decide.MODEL_PATH.exists()


@pytest.mark.skipif(not _real_model_available(), reason="no trained reply model yet (L11): models/reply_classifier.joblib")
def test_with_the_real_model_inv_118_and_inv_204_replay_end_to_end():
    F.set_text_provider(decide.make_text_provider())
    expected = {"INV-118": "draft_reminder", "INV-204": "schedule_follow_up"}
    for c in invoice_cases():
        facts = CaseFacts(INVOICE, c["id"], c, "2026-12-07")
        feats = F.features(facts)
        assert not isinstance(feats["reply_issue"], F.Unknown) and not isinstance(feats["promise"], F.Unknown), c["id"]
        p = decide.LearnedDecider().propose(facts, None)
        assert p.action is not None and p.action.kind == expected[c["id"]], (c["id"], p)
        if c["id"] == "INV-204":
            assert p.action.params == {"date": "2026-12-14"}
