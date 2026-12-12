"""Hypothesis strategies shared by the rule-language tests: a tiny synthetic workflow with one feature of each kind."""
from hypothesis import strategies as st

from marble_cognition.learn.features import Feature
from marble_cognition.learn.rules import Condition, Precedence, Rule, RuleAction, RuleSet

ENUM = ("a", "b", "c")
SPEC = {
    "f_bool": Feature("f_bool", "bool", "a flag"),
    "f_num": Feature("f_num", "number", "a number"),
    "f_enum": Feature("f_enum", "enum", "one of a/b/c", ENUM),
}
NUMS = (-1, 0, 0.5, 1, 1.5, 2, 2.5, 3, 4)
QUEUES = ("Q1", "Q2", "Q3")


def conditions():
    num = st.integers(0, 3)
    return st.one_of(
        st.sampled_from(["is_true", "is_false"]).map(lambda op: Condition(feature="f_bool", op=op)),
        st.tuples(st.sampled_from(["eq", "ne"]), st.booleans()).map(
            lambda t: Condition(feature="f_bool", op=t[0], value=t[1])),
        st.tuples(st.sampled_from(["lt", "le", "gt", "ge", "eq", "ne"]), num).map(
            lambda t: Condition(feature="f_num", op=t[0], value=t[1])),
        st.lists(num, min_size=1, max_size=3).map(lambda v: Condition(feature="f_num", op="in", value=v)),
        st.tuples(st.sampled_from(["eq", "ne"]), st.sampled_from(ENUM)).map(
            lambda t: Condition(feature="f_enum", op=t[0], value=t[1])),
        st.lists(st.sampled_from(ENUM), min_size=1, max_size=3, unique=True).map(
            lambda v: Condition(feature="f_enum", op="in", value=v)),
    )


@st.composite
def rulesets(draw, max_rules=5):
    n = draw(st.integers(0, max_rules))
    rules = []
    for i in range(n):
        rules.append(Rule(
            id=f"r{i}",
            when=draw(st.lists(conditions(), min_size=1, max_size=3)),
            action=RuleAction(kind="route", params={"queue": draw(st.sampled_from(QUEUES))}),
            say=f"rule {i} says f_num is {{f_num}}",
            source=draw(st.lists(st.sampled_from(["D1", "D2", "D3", "D4"]), max_size=4, unique=True)),
        ))
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    chosen = draw(st.lists(st.sampled_from(pairs), unique=True, max_size=4)) if pairs else []
    prec = [Precedence(winner=f"r{i}", loser=f"r{j}", why="settle r%d first" % i) for i, j in chosen]  # acyclic by index
    return RuleSet(workflow_id="synthetic", version=draw(st.integers(1, 5)), rules=rules, precedence=prec)


def feature_values():
    return st.fixed_dictionaries({
        "f_bool": st.booleans(),
        "f_num": st.sampled_from(NUMS),
        "f_enum": st.sampled_from(ENUM),
    })
