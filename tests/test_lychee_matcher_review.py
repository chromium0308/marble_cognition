"""Regression tests for the independent review of the matcher (PR #28). One test per review item."""
import json
from pathlib import Path

import pytest

from marble_cognition.lychee.matcher import is_task, learn, match

ROOT = Path(__file__).parents[1]
FIX = Path(__file__).parent / "fixtures" / "lychee_recipes"
CHECKOUT = {
    "text": "Checkout button greyed out on Firefox since the 2.4 release. "
    "Steps: 1) open cart 2) click Checkout 3) button stays grey",
}
SINCE = "Checkout broken since the 2.3 release"


@pytest.fixture(scope="module")
def recipes():
    return [json.loads(p.read_text()) for p in sorted(FIX.glob("*.json"))]


def mk(rid, text, comp, prio, labels=()):
    return {"recipe_id": rid, "source": {"text": text}, "fields": {"component": comp, "priority": prio, "labels": list(labels)},
            "steps": [1] * 6, "duration_ms": 60000}


def ask_of(m, name):
    return next(a for a in m.asks if a.field == name)


# 1 -------------------------------------------------------------------------------------------------------------------
def test_1_label_seen_in_one_run_is_an_ask_not_a_fill():
    msg = {"text": "Checkout broken since yesterday"}
    m = match(msg, [mk("a", SINCE, "Checkout", "P1", ["regression", "hotfix"]), mk("b", "Checkout page error", "Checkout", "P1", [])])
    assert "labels" not in m.fields  # the single run's labels do not ride along
    ask = ask_of(m, "labels")
    assert ask.options == ["regression, hotfix", "(none)"] and ask.counts == {"regression, hotfix": 1}
    assert ask.question == "Add labels 'regression, hotfix'? Only one past run had this wording."
    one = match(msg, [mk("a", SINCE, "Checkout", "P1", ["regression", "urgent"])])
    assert "labels" not in one.fields and ask_of(one, "labels").options == ["regression, urgent", "(none)"]


def test_1_two_runs_tie_a_label_and_literal_labels_still_fill(recipes):
    both = [mk("a", SINCE, "Checkout", "P1", ["regression"]), mk("b", "Checkout broken since yesterday", "Checkout", "P1", ["regression"])]
    f = match({"text": "Checkout broken since the 2.5 release"}, both).fields["labels"]
    assert (f.value, f.how, f.evidence) == (["regression"], "learned_keyword", ["a", "b"])
    # a label spelled out in the message is a from_message fill even if only one run has it
    only = match({"text": "Checkout broken on Firefox"}, [mk("a", "Checkout broken on Firefox", "Checkout", "P1", ["firefox"])])
    assert only.fields["labels"].value == ["firefox"] and only.fields["labels"].how == "from_message"
    assert [a.field for a in only.asks] == ["priority"]
    assert match(CHECKOUT, recipes).fields["labels"].value == ["firefox", "regression"]  # seeds: two "since" runs


# 2 -------------------------------------------------------------------------------------------------------------------
def test_2_disagreeing_labels_ask():
    runs = [mk("a", SINCE, "Checkout", "P1", ["regression"]), mk("b", "Checkout broken since yesterday", "Checkout", "P1", [])]
    m = match({"text": "Checkout broken on Chrome since the 2.5 release"}, runs)
    assert "labels" not in m.fields
    ask = ask_of(m, "labels")
    assert ask.options == ["regression", "(none)"] and ask.counts == {"none": 1, "regression": 1}
    # options are complete label strings, so labels named in the message are kept
    runs[0] = mk("a", SINCE + " on Chrome", "Checkout", "P1", ["chrome", "regression"])
    runs[1] = mk("b", "Checkout broken on Chrome since yesterday", "Checkout", "P1", ["chrome"])
    ask = ask_of(match({"text": "Checkout broken on Chrome since the 2.5 release"}, runs), "labels")
    # the proposed option (the labels some past runs added) comes first; the question says how many runs had it
    assert ask.options == ["chrome, regression", "chrome", "(none)"]
    assert ask.question == "Add label 'regression'? 1 of your 2 past runs with this wording had it."
    # runs that disagree about what to add (not one extra set) give a plain question; the options carry the sets
    runs[1] = mk("b", "Checkout broken on Chrome since yesterday", "Checkout", "P1", ["chrome", "urgent"])
    ask = ask_of(match({"text": "Checkout broken on Chrome since the 2.5 release"}, runs), "labels")
    assert ask.question == "Which labels? Your 2 past runs with this wording disagree."
    assert set(ask.options) == {"chrome, regression", "chrome, urgent", "chrome", "(none)"}


# 3 -------------------------------------------------------------------------------------------------------------------
def test_3_to_proposal_with_open_asks_is_not_executable(recipes):
    m = match(CHECKOUT, recipes)
    assert m.missing() == ["priority"] and m.missing({"priority": ""}) == ["priority"]
    p = m.to_proposal()
    assert p.question and "priority" not in p.action.params
    answered = m.to_proposal({"priority": "P1", "bogus": "x"})
    assert answered.action.params["priority"] == "P1" and "bogus" not in answered.action.params
    assert answered.question is None and m.missing({"priority": "P1"}) == []
    assert answered.action.params["labels"] == "firefox, regression"
    done = match(CHECKOUT, recipes[:1] + recipes[2:3])
    assert done.missing() == [] and done.to_proposal().question is None


# 4 -------------------------------------------------------------------------------------------------------------------
CHATTER = [
    "lunch? no bug here lol", "error budget meeting at 3", "We had 404 visitors today!",
    "Steps for the offsite: 1. book train", "The checkout redesign is missing a reviewer",
    "I can't make standup, on chrome today",
]


@pytest.mark.parametrize("text", CHATTER)
def test_4_is_task_rejects_chatter(text, recipes):
    assert not is_task(text)[0]
    assert not is_task(text, learn(recipes))[0]
    assert match({"text": text}, recipes) is None


def test_4_non_string_text_and_desk_messages(recipes):
    assert not is_task(500)[0] and not is_task(None)[0]
    assert match({"text": 500}, recipes) is None
    desk = json.loads((ROOT / "src/marble_cognition/lychee/desks/messages.json").read_text())
    msgs = {m["id"]: m["text"] for m in desk["seed"] + desk["queue"]}
    for mid in ("M-2", "M-4", "M-6"):  # the bugs
        assert is_task(msgs[mid])[0] and match({"text": msgs[mid]}, recipes) is not None, mid
    for mid in ("M-1", "M-3", "M-5"):  # chatter
        assert not is_task(msgs[mid])[0], mid
    # one generic word needs a learned area word: "checkout" is learned, "offsite" is not
    assert match({"text": "Checkout total is wrong when many items are in the cart. Steps: 1) a 2) b"}, recipes)
    assert not is_task("Dark mode toggle was fine. Steps: 1) x")[0]
    assert is_task("Dark mode toggle missing in settings")[0]


# 5 -------------------------------------------------------------------------------------------------------------------
def test_5_unusable_recipes_are_skipped_and_deduped(recipes):
    for junk in ([{}], [None], [{"recipe_id": "x", "source": {"text": "t"}, "fields": None}],
                 [{"recipe_id": "x", "source": {"text": ""}, "fields": {"component": "Checkout"}}],
                 [{"recipe_id": "x", "source": {}, "fields": {"component": "Checkout"}}]):
        assert match(CHECKOUT, junk) is None
    m = match(CHECKOUT, [recipes[0]] * 3)
    assert m.n_runs == 1 and m.recipe_ids == ["seed-01"] and m.confidence == pytest.approx(0.82)
    mixed = match(CHECKOUT, [{}, None] + recipes + [recipes[0]])
    assert mixed.n_runs == 6 and mixed.recipe_ids == match(CHECKOUT, recipes).recipe_ids


# 6 -------------------------------------------------------------------------------------------------------------------
def test_6_no_priority_in_any_run_asks_p1_to_p4():
    m = match({"text": "Checkout broken on Firefox"},
              [mk("a", "Checkout broken on Chrome", "Checkout", None), mk("b", "Checkout broken on Safari", "Checkout", "")])
    assert "priority" not in m.fields
    ask = ask_of(m, "priority")
    assert ask.options == ["P1", "P2", "P3", "P4"] and ask.counts == {}


# 7 -------------------------------------------------------------------------------------------------------------------
def test_7_explicit_priority_in_message_is_a_fill(recipes):
    m = match({"text": "P1: checkout down, button does nothing. Steps: 1) open cart"}, recipes)
    f = m.fields["priority"]
    assert f.value == "P1" and f.how == "from_message" and all(a.field != "priority" for a in m.asks)
    both = match({"text": "P1 or P2? checkout button does nothing"}, recipes)  # two named: not settled
    assert "priority" not in both.fields and any(a.field == "priority" for a in both.asks)


# 8 (component options) lives in test_lychee_matcher.py::test_unknown_area_asks_component ---------------------------------
# 9 -------------------------------------------------------------------------------------------------------------------
def test_9_non_dict_message_returns_none(recipes):
    for bad in ("some string", None, 5, ["x"]):
        assert match(bad, recipes) is None
