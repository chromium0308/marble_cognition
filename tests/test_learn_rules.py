"""Rule language: validation, JSON round-trips, JSON Schema, lint (docs/LEARN_THE_RULE.md 5.2)."""
import json

import pytest
from hypothesis import given, settings
from pydantic import ValidationError

from learn_strategies import SPEC, rulesets
from marble_cognition.learn import features as F
from marble_cognition.learn import rules as R
from marble_cognition.learn.rules import Condition, Rule, RuleAction, RuleSet, dumps, lint, loads, ruleset_json_schema

BRIEF_EXAMPLE = """
{
  "workflow_id": "purchase-routing",
  "version": 3,
  "rules": [
    {
      "id": "preferred_inactive",
      "when": [{"feature": "preferred_status", "op": "eq", "value": "inactive"}],
      "action": {"kind": "route", "params": {"queue": "Vendor review"}},
      "say": "The preferred vendor is inactive, so it goes to vendor review. An active alternate is not approval to switch.",
      "source": ["P-102", "P-104"],
      "pinned": false
    },
    {
      "id": "over_budget",
      "when": [{"feature": "over_budget", "op": "is_true"}],
      "action": {"kind": "route", "params": {"queue": "Budget review"}},
      "say": "Over budget.",
      "source": ["P-103"]
    }
  ],
  "precedence": [["preferred_inactive", "over_budget", "Vendor review must settle the vendor before the total is reviewed (P-105)"]],
  "default": "ask"
}
"""


def rule(rid="r", when=None, kind="route", params=None, **kw):
    when = when if when is not None else [Condition(feature="over_budget", op="is_true")]
    return Rule(id=rid, when=when, action=RuleAction(kind=kind, params=params or {"queue": "Purchasing"}), say="s", **kw)


def test_brief_example_loads_and_round_trips():
    rs = loads(BRIEF_EXAMPLE)
    assert rs.version == 3 and rs.precedence[0].winner == "preferred_inactive"
    assert lint(rs, F.feature_spec("purchase-routing"), F.allowed_actions("purchase-routing")) == []
    assert loads(dumps(rs)) == rs
    assert json.loads(dumps(rs))["precedence"][0] == {
        "winner": "preferred_inactive", "loser": "over_budget",
        "why": "Vendor review must settle the vendor before the total is reviewed (P-105)"}


def test_dumps_is_canonical():
    rs = loads(BRIEF_EXAMPLE)
    assert dumps(rs) == dumps(loads(dumps(rs)))


@pytest.mark.parametrize("op,value", [
    ("eq", None), ("eq", [1]), ("ne", None), ("in", "x"), ("in", []), ("in", [[1]]),
    ("lt", "3"), ("lt", True), ("ge", None), ("is_true", 1), ("is_false", "no"),
])
def test_bad_condition_shapes_rejected(op, value):
    with pytest.raises(ValidationError):
        Condition(feature="x", op=op, value=value)


@pytest.mark.parametrize("op,value", [
    ("eq", "a"), ("eq", 3), ("eq", True), ("ne", "a"), ("in", ["a", "b"]), ("lt", 2.5), ("le", 1), ("gt", 0), ("ge", 0),
    ("is_true", None), ("is_false", None),
])
def test_good_condition_shapes_accepted(op, value):
    assert Condition(feature="x", op=op, value=value).op == op


def test_unknown_op_and_extra_keys_rejected():
    with pytest.raises(ValidationError):
        Condition(feature="x", op="contains", value="a")
    with pytest.raises(ValidationError):
        Rule.model_validate({"id": "r", "when": [{"feature": "x", "op": "is_true"}], "say": "s", "code": "1+1",
                             "action": {"kind": "route"}})


def test_action_kind_is_closed():
    with pytest.raises(ValidationError):
        RuleAction(kind="delete_everything")


def test_default_is_always_ask():
    with pytest.raises(ValidationError):
        RuleSet(workflow_id="w", default="act")


def test_rule_needs_a_condition_and_snake_case_id():
    with pytest.raises(ValidationError):
        rule(when=[])
    with pytest.raises(ValidationError):
        rule(rid="Not Snake")


def test_duplicate_ids_and_dangling_precedence_rejected():
    with pytest.raises(ValidationError, match="duplicate"):
        RuleSet(workflow_id="w", rules=[rule("a"), rule("a")])
    with pytest.raises(ValidationError, match="unknown rule"):
        RuleSet(workflow_id="w", rules=[rule("a")], precedence=[["a", "b", "why"]])
    with pytest.raises(ValidationError, match="itself"):
        RuleSet(workflow_id="w", rules=[rule("a")], precedence=[["a", "a", "why"]])


def test_precedence_cycles_rejected():
    rs = [rule("a"), rule("b"), rule("c")]
    with pytest.raises(ValidationError, match="cycle"):
        RuleSet(workflow_id="w", rules=rs, precedence=[["a", "b", "x"], ["b", "a", "y"]])
    with pytest.raises(ValidationError, match="cycle"):
        RuleSet(workflow_id="w", rules=rs, precedence=[["a", "b", "x"], ["b", "c", "y"], ["c", "a", "z"]])
    RuleSet(workflow_id="w", rules=rs, precedence=[["a", "b", "x"], ["b", "c", "y"], ["a", "c", "z"]])


def test_precedence_triple_must_have_three_parts():
    with pytest.raises(ValidationError):
        RuleSet(workflow_id="w", rules=[rule("a"), rule("b")], precedence=[["a", "b"]])


def test_json_schema_is_closed_and_lists_the_ops():
    schema = ruleset_json_schema()
    blob = json.dumps(schema)
    for op in R.OPS:
        assert f'"{op}"' in blob
    assert schema["additionalProperties"] is False
    assert all(d.get("additionalProperties") is False for d in schema["$defs"].values())
    kinds = schema["$defs"]["RuleAction"]["properties"]["kind"]["enum"]
    assert set(kinds) == {"draft_reminder", "schedule_follow_up", "route", "open_case"}
    assert schema["properties"]["default"]["const"] == "ask"


def test_save_and_load_file(tmp_path):
    rs = loads(BRIEF_EXAMPLE)
    R.save(rs, tmp_path / "rs.json")
    assert R.load(tmp_path / "rs.json") == rs


def test_features_used():
    assert R.features_used(loads(BRIEF_EXAMPLE)) == {"preferred_status", "over_budget"}


# ---------------------------------------------------------------- lint

PSPEC = F.feature_spec("purchase-routing")
PACT = F.allowed_actions("purchase-routing")


def _lint(r):
    return lint(RuleSet(workflow_id="purchase-routing", rules=[r]), PSPEC, PACT)


def test_lint_clean():
    assert _lint(rule(when=[Condition(feature="preferred_status", op="in", value=["active", "inactive"])])) == []


@pytest.mark.parametrize("cond,needle", [
    (Condition(feature="nope", op="is_true"), "unknown feature"),
    (Condition(feature="preferred_status", op="eq", value="suspended"), "no value"),
    (Condition(feature="preferred_status", op="gt", value=3), "enum"),
    (Condition(feature="over_budget", op="eq", value="yes"), "bool"),
    (Condition(feature="over_budget", op="gt", value=1), "bool"),
    (Condition(feature="total", op="is_true"), "number"),
    (Condition(feature="total", op="eq", value="100"), "number"),
])
def test_lint_catches_type_errors(cond, needle):
    problems = _lint(rule(when=[cond]))
    assert problems and needle in problems[0]


@pytest.mark.parametrize("kind,params,needle", [
    ("draft_reminder", {}, "not allowed"),
    ("route", {"queue": "Pay it now"}, "not one of"),
    ("route", {"queue": "Purchasing", "extra": "x"}, "param 'extra'"),
])
def test_lint_catches_action_errors(kind, params, needle):
    problems = _lint(rule(kind=kind, params=params))
    assert problems and needle in problems[0]


@settings(max_examples=80, deadline=None)
@given(rulesets())
def test_generated_rulesets_round_trip_and_lint_clean(rs):
    again = loads(dumps(rs))
    assert again == rs and dumps(again) == dumps(rs)
    assert RuleSet.model_validate(rs.model_dump()) == rs
    assert lint(rs, SPEC) == []
