from marble_cognition.traces import invoice_cases, load_all, purchase_cases


def test_loads_both_workflows():
    data = load_all()
    assert set(data) == {"invoice-follow-up", "purchase-routing"}
    inv, inv_r = data["invoice-follow-up"]
    pur, pur_r = data["purchase-routing"]
    assert len(inv_r) == 2 and len(pur_r) == 4
    assert inv.decision_nodes() == {"b"}
    assert pur.decision_nodes() == {"vendor"}
    assert inv.entry() == "a" and pur.entry() == "budget"


def test_branch_ground_truth():
    inv, rollouts = load_all()["invoice-follow-up"]
    taken = {r.id: r.branch_taken(inv) for r in rollouts}
    assert taken == {"demo-01": "c", "demo-02": "d"}


def test_cases():
    assert [c["id"] for c in invoice_cases()] == ["INV-118", "INV-204"]
    assert [c["id"] for c in purchase_cases()] == ["P-101", "P-102", "P-103", "P-104"]
