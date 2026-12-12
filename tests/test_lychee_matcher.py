import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from marble_cognition.lychee.matcher import Match, is_task, learn, match
from marble_cognition.models import Proposal

FIX = Path(__file__).parent / "fixtures" / "lychee_recipes"
CHECKOUT = {
    "text": "Checkout button greyed out on Firefox since the 2.4 release. "
    "Steps: 1) open cart 2) click Checkout 3) button stays grey",
    "permalink": "https://northwind.slack.test/archives/bugs/p9",
}


@pytest.fixture(scope="module")
def recipes():
    return [json.loads(p.read_text()) for p in sorted(FIX.glob("*.json"))]


def test_is_task():
    assert is_task(CHECKOUT["text"])[0]
    assert is_task("Search doesn't work on Safari")[0]
    assert is_task("Dark mode toggle missing")[0]
    for chatter in ("lunch at 1?", "thanks!", "", "Can someone review my PR?"):
        ok, reason = is_task(chatter)
        assert not ok and reason


def test_checkout_match(recipes):
    m = match(CHECKOUT, recipes)
    assert isinstance(m, Match)
    assert m.n_runs == 6 and m.recipe_ids[0] == "seed-01"
    f = m.fields
    assert f["summary"].value == "Checkout button greyed out on Firefox"
    assert f["summary"].how == "from_message"
    assert f["steps"].value == "1. open cart\n2. click Checkout\n3. button stays grey"
    assert f["component"].value == "Checkout" and f["component"].how == "learned_keyword"
    assert set(f["component"].evidence) == {"seed-01", "seed-02", "seed-03", "seed-04"}
    assert f["labels"].value == ["firefox", "regression"]
    assert f["link"].value == CHECKOUT["permalink"] and f["link"].how == "link"
    assert "priority" not in f
    (ask,) = m.asks
    assert ask.field == "priority" and ask.options == ["P1", "P2"] and ask.counts == {"P1": 2, "P2": 2}
    assert ask.question == "P1 or P2? Your 4 past checkout bugs split 2–2."
    assert m.headline == "Matched to 6 past runs · 6 steps · about 1 min by hand"
    assert 0.9 <= m.confidence <= 1.0


def test_chatter_and_empty_store(recipes):
    assert match({"text": "lunch at 1?"}, recipes) is None
    assert match({"text": "thanks!"}, recipes) is None
    assert match(CHECKOUT, []) is None


def test_single_recipe_priority_is_ask(recipes):
    m = match(CHECKOUT, recipes[:1])
    assert m.headline.startswith("Matched to 1 past run ·")
    assert m.confidence == pytest.approx(0.82)
    assert m.fields["component"].value == "Checkout"
    (ask,) = m.asks
    assert ask.field == "priority" and ask.counts == {"P1": 1}
    assert set(ask.options) >= {"P1", "P2"}
    assert "priority" not in m.fields


def test_agreeing_priority_is_learned_constant(recipes):
    p1_checkout = [r for r in recipes if r["recipe_id"] in ("seed-01", "seed-03")]
    m = match(CHECKOUT, p1_checkout)
    assert m.fields["priority"].value == "P1" and m.fields["priority"].how == "learned_constant"
    assert m.fields["priority"].evidence == ["seed-01", "seed-03"] and m.asks == []


def test_unknown_area_asks_component(recipes):
    m = match({"text": "Dark mode toggle missing in settings", "permalink": "https://x.test/p1"}, recipes)
    assert "component" not in m.fields
    comp = next(a for a in m.asks if a.field == "component")
    assert comp.options == ["Checkout", "Login", "Search", "Accounts", "Payments", "Notifications"]  # review nit 8
    assert comp.counts == {"Checkout": 4, "Login": 1, "Search": 1}
    full = match(CHECKOUT, recipes)
    assert m.confidence < full.confidence
    # priority is asked over all runs, which disagree
    assert next(a for a in m.asks if a.field == "priority").counts == {"P1": 3, "P2": 3}


def test_other_component_matches(recipes):
    m = match({"text": "Search crashes on Firefox. Steps:\n1. open store\n2. type boots"}, recipes)
    assert m.fields["component"].value == "Search"
    assert m.fields["steps"].value == "1. open store\n2. type boots"
    assert m.fields["labels"].value == ["firefox"]


def test_accepts_objects_and_dicts(recipes):
    objs = [
        SimpleNamespace(
            recipe_id=r["recipe_id"], source=SimpleNamespace(**r["source"]), fields=r["fields"],
            steps=r["steps"], duration_ms=r["duration_ms"],
        )
        for r in recipes
    ]
    a, b = match(CHECKOUT, objs), match(CHECKOUT, recipes)
    assert a.fields.keys() == b.fields.keys() and a.asks == b.asks and a.headline == b.headline


def test_summary_trim_and_cap(recipes):
    long = "Checkout total is wrong when " + "many items " * 12 + "are in the cart. Steps: 1) a 2) b"
    s = match({"text": long}, recipes).fields["summary"].value
    assert len(s) <= 80 and s.startswith("Checkout total")


def test_learn_is_deterministic(recipes):
    a, b = learn(recipes), learn(recipes)
    assert a.summary_template == b.summary_template == "first_clause_trimmed"
    assert a.steps_format == "lines"
    assert match(CHECKOUT, recipes) == match(CHECKOUT, recipes)


def test_to_proposal(recipes):
    m = match(CHECKOUT, recipes)
    p = m.to_proposal()
    assert isinstance(p, Proposal)
    assert p.action.kind == "file_ticket" and p.action.label == "File as SHOP bug"
    assert p.action.params["labels"] == "firefox, regression"
    assert p.action.params["component"] == "Checkout" and "priority" not in p.action.params
    assert p.rationale == m.headline and p.evidence == tuple(m.recipe_ids)
    assert p.question == m.asks[0].question
    done = match(CHECKOUT, recipes[:1] + recipes[2:3])
    assert done.to_proposal().question is None and done.to_proposal().action.params["priority"] == "P1"
