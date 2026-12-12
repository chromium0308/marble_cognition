from marble_cognition.lychee.matcher import match

SINCE = "Checkout broken since the 2.3 release"


def test_labels_ask_has_explicit_none_option():
    run = {"recipe_id": "a", "source": {"text": SINCE}, "fields": {"component": "Checkout", "priority": "P1", "labels": ["regression"]},
           "steps": [1] * 6, "duration_ms": 60000}
    m = match({"text": "Checkout broken since yesterday"}, [run])
    ask = next(a for a in m.asks if a.field == "labels")
    assert ask.options == ["regression", "(none)"]
    assert ask.question == "Add label 'regression'? Only one past run had this wording."
    assert m.missing({"labels": "(none)", "priority": "P1"}) == []  # "(none)" is an answer
    p = m.to_proposal({"labels": "(none)", "priority": "P1"})
    assert p.action.params["labels"] == "" and p.question is None
    assert m.to_proposal({"labels": "regression", "priority": "P1"}).action.params["labels"] == "regression"
