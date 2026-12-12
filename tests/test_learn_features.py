"""Feature extractors (perception): purchase and invoice vocabularies, unknowns, text-classifier plug-in."""
import pytest

from marble_cognition.learn import features as F
from marble_cognition.learn.features import Scored, Unknown, features
from marble_cognition.models import INVOICE, PURCHASE, CaseFacts
from marble_cognition.traces import invoice_cases, purchase_cases

TODAY = "2026-12-07"  # Monday


def pf(**over):
    f = {"id": "P-900", "item": "Widgets", "total": 100, "budget": 500, "preferred": "Acme",
         "vendors": [{"name": "Acme", "status": "Active"}, {"name": "Beta", "status": "active"}]}
    for k, v in over.items():
        if v is _DROP:
            f.pop(k)
        else:
            f[k] = v
    return features(CaseFacts(PURCHASE, "P-900", f, TODAY))


_DROP = object()


def test_registry_has_both_workflows_and_describes_them():
    assert {PURCHASE, INVOICE} <= set(F.workflows())
    names = [d["name"] for d in F.describe(PURCHASE)]
    assert names == ["over_budget", "budget_headroom", "preferred_status", "has_active_alternate", "total", "budget"]
    assert F.describe(INVOICE)[0]["values"][0] == "none"
    assert F.features(CaseFacts("no-such-workflow", "x", {}, TODAY)) == {}
    assert F.feature_spec("no-such-workflow") == {}


def test_purchase_features_values():
    v = pf()
    assert v == {"over_budget": False, "budget_headroom": 400.0, "preferred_status": "active",
                 "has_active_alternate": True, "total": 100.0, "budget": 500.0}


@pytest.mark.parametrize("total,budget,over,headroom", [(900, 500, True, -400.0), (500, 500, False, 0.0),
                                                        ("£1,200", "1000", True, -200.0), ("1,200.50", 1000, True, -200.5)])
def test_over_budget_and_headroom(total, budget, over, headroom):
    v = pf(total=total, budget=budget)
    assert v["over_budget"] is over and v["budget_headroom"] == headroom


@pytest.mark.parametrize("status,expected", [("Active", "active"), (" INACTIVE ", "inactive")])
def test_preferred_status(status, expected):
    assert pf(vendors=[{"name": "Acme", "status": status}])["preferred_status"] == expected


def test_preferred_missing_and_no_alternate():
    v = pf(vendors=[{"name": "Other", "status": "Inactive"}])
    assert v["preferred_status"] == "missing" and v["has_active_alternate"] is False


@pytest.mark.parametrize("over", [
    {"vendors": [{"name": "Acme", "status": "Pending"}]},
    {"vendors": [{"name": "Acme", "status": "Active - contract expired"}]},
    {"vendors": [{"name": "Acme", "status": "Active"}, {"name": "acme", "status": "Inactive"}]},
    {"preferred": None},
    {"vendors": []},
])
def test_unreadable_vendor_status_is_unknown_and_asks(over):
    st_ = pf(**over)["preferred_status"]
    assert isinstance(st_, Unknown) and not st_.waiting


@pytest.mark.parametrize("total", ["tbc", "1.200", "€1.200", "-50", float("nan"), "", None])
def test_unreadable_total_is_unknown(total):
    v = pf(total=total)
    for k in ("total", "over_budget", "budget_headroom"):
        assert isinstance(v[k], Unknown) and not v[k].waiting
    assert "total" in v["total"].why


def test_unrevealed_budget_and_vendors_are_waiting_unknowns():
    v = pf(budget=_DROP)
    assert all(isinstance(v[k], Unknown) and v[k].waiting and v[k].click == "Check budget"
               for k in ("budget", "over_budget", "budget_headroom"))
    assert v["preferred_status"] == "active"  # the vendor list is on screen
    w = pf(vendors=_DROP)
    assert w["preferred_status"].waiting and w["preferred_status"].click == "Inspect vendors"
    assert w["has_active_alternate"].waiting and w["over_budget"] is False


def test_blank_budget_is_unreadable_not_waiting():
    b = pf(budget="")["budget"]
    assert isinstance(b, Unknown) and not b.waiting and "blank" in b.why


def test_sample_cases_extract_cleanly():
    for c in purchase_cases():
        v = features(CaseFacts(PURCHASE, c["id"], c, TODAY))
        assert not any(isinstance(x, Unknown) for x in v.values()), c["id"]


def test_extraction_is_pure():
    c = purchase_cases()[1]
    facts = CaseFacts(PURCHASE, c["id"], c, TODAY)
    assert features(facts) == features(facts)


# ---------------------------------------------------------------- invoice

def inv(reply, today=TODAY, **extra):
    f = {"id": "INV-900", "name": "Test Co", **({"reply": reply} if reply is not None else {}), **extra}
    return features(CaseFacts(INVOICE, "INV-900", f, today))


@pytest.fixture
def no_provider():
    F.set_text_provider(None)
    yield
    F.set_text_provider(None)


def test_invoice_without_a_classifier_has_unknown_text_features(no_provider):
    v = inv("We will pay on Friday 11 December.")
    assert all(isinstance(v[k], Unknown) for k in F.TEXT_FEATURES)
    assert v["days_until_promise"] == 4 and v["promise_in_past"] is False  # perception works without it


def test_classifier_plugs_in_and_may_score(no_provider):
    F.set_text_provider(lambda reply: {"reply_issue": "none", "promise": Scored("dated", 0.93),
                                       "promise_hedged": False, "promise_conditional": False})
    v = inv("We will pay on Friday 11 December.")
    assert v["reply_issue"] == "none" and v["promise"] == Scored("dated", 0.93)
    assert F.feature_spec(INVOICE)["promise"].values == F.PROMISES


def test_partial_classifier_output_leaves_the_rest_unknown(no_provider):
    F.set_text_provider(lambda reply: {"reply_issue": "dispute"})
    v = inv("We dispute this.")
    assert v["reply_issue"] == "dispute" and isinstance(v["promise"], Unknown)


@pytest.mark.parametrize("reply,days,past", [
    ("We will pay on 3 December.", -4, True),
    ("We'll pay tomorrow.", 1, False),
    ("We will pay on 5 January.", 29, False),
    ("Paying 8 Dec and again on 11 Dec.", 4, False),  # several dates: the latest is the promise
])
def test_invoice_date_features(no_provider, reply, days, past):
    v = inv(reply)
    assert v["days_until_promise"] == days and v["promise_in_past"] is past


def test_no_date_is_unknown_not_false(no_provider):
    v = inv("We will pay soon.")
    assert isinstance(v["days_until_promise"], Unknown) and isinstance(v["promise_in_past"], Unknown)


def test_no_reply_on_screen_asks_to_read_it(no_provider):
    v = inv(None)
    assert set(v) == set(F.feature_spec(INVOICE))
    assert v.pop("case_status") == "open"  # what the status line says needs no reply
    assert all(isinstance(x, Unknown) and x.question == "Read the latest reply first?" for x in v.values())


def test_bad_desk_date_is_unknown(no_provider):
    v = inv("We will pay on 11 December.", today="not-a-date")
    assert isinstance(v["days_until_promise"], Unknown)


def test_invoice_sample_cases(no_provider):
    for c in invoice_cases():
        v = features(CaseFacts(INVOICE, c["id"], c, TODAY))
        assert set(v) == set(F.feature_spec(INVOICE))


@pytest.mark.parametrize("status,expected", [
    (None, "open"), ("Open", "open"), ("Status: Open", "open"), ("Follow-up on 2026-12-14", "handled"),
    ("Reminder drafted", "handled"), ("Follow-up scheduled", "handled"), ("Paid", "closed"), ("Disputed", "closed"),
    ("Written off", "closed"), ("Unpaid", "open"),
])
def test_case_status_reads_the_status_line(status, expected):
    assert F.case_status(status) == expected


def test_date_issue_and_future_dates(no_provider):
    assert inv("We will pay on Thursday 11 December.")["date_issue"] is True  # 11 Dec 2026 is a Friday
    assert inv("We will pay on 11 December.")["date_issue"] is False
    assert inv("Paying 8 Dec and again on 11 Dec.")["future_dates"] == 2
    assert inv("We will pay on 3 December.")["future_dates"] == 0
