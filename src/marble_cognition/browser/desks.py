"""The practice desks (Marble's two and our expense desk): where they live, and the facts a person can see on them."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from ..decider import parse_money
from ..models import INVOICE, PURCHASE, CaseFacts
from ..traces import EXPENSE, REPO, UPSTREAM, expense_cases, purchase_cases

Desk = Literal["invoice", "purchase", "expense"]
WORKFLOW = {"invoice": INVOICE, "purchase": PURCHASE, "expense": EXPENSE}
VIEWPORT = {"invoice": {"width": 1100, "height": 820}, "purchase": {"width": 1200, "height": 750},
            "expense": {"width": 1200, "height": 750}}
OUT = REPO / "out"


SYNTHETIC_PURCHASE = REPO / "data" / "cases" / "purchase.json"  # our own extra cases (P-105: over budget AND inactive vendor)


def all_purchase_cases() -> list[dict]:
    """Marble's four purchase cases, then our synthetic ones (same shape, fictional)."""
    extra = json.loads(SYNTHETIC_PURCHASE.read_text(encoding="utf-8")) if SYNTHETIC_PURCHASE.exists() else []
    return purchase_cases() + extra


def purchase_case_ids() -> list[str]:
    return [c["id"] for c in all_purchase_cases()]


REVERSIBLE_INVOICE = Path(__file__).with_name("practice") / "invoice_reversible.html"


def desk_url(desk: Desk, case_id: str | None = None, out: Path = OUT, reversible: bool = False) -> str:
    """file:// URL of the desk. Purchase and expense get their case injected the way Marble's starter does it.
    ``reversible``: our synthetic invoice-desk variant whose saves Ctrl+Z can fully take back (browser/practice/)."""
    if desk == "invoice" and reversible:
        return REVERSIBLE_INVOICE.as_uri()
    if desk == "invoice":
        return (UPSTREAM / "app" / "index.html").as_uri()
    cases, template = (
        (expense_cases(), REPO / "desks" / "expense" / "desk.html") if desk == "expense"
        else (all_purchase_cases(), UPSTREAM / "app" / "purchase" / "desk.html"))
    case = next((c for c in cases if c["id"] == case_id), None)
    if case is None:
        raise ValueError(f"unknown {desk} case {case_id!r}")
    html = template.read_text(encoding="utf-8")
    html = html.replace("/*CASE*/ null", json.dumps(case).replace("<", r"\u003c"))
    path = out / "desks" / f"{case['id']}.html"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html, encoding="utf-8")
    return path.as_uri()


# Raw visible text, read in one round trip. Hidden elements contribute nothing.
_READ_JS = """() => {
  const $ = id => document.getElementById(id);
  const seen = e => !!e && (e.checkVisibility ? e.checkVisibility() : !e.hidden);
  const text = id => seen($(id)) ? $(id).textContent : null;
  return {title: document.title, header: (document.querySelector('header p') || {}).textContent || null,
          heading: text('heading'), status: text('status'), reply: text('msg'), notice: text('notice'),
          item: text('item'), request: text('request'), facts: text('facts'), receipt: text('receipt'),
          employee: text('employee'), category: text('category'), amount: text('amount'), age: text('age'),
          note: text('note'), proof: text('proof'), limit: text('limit'),
          queue: [...document.querySelectorAll('#queue button')].filter(seen).map(b => b.textContent),
          routes_enabled: [...document.querySelectorAll('#routes button')].some(b => !b.disabled),
          fields: {body: ($('body') || {}).value ?? null, date: ($('date') || {}).value ?? null}};
}"""

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _clean(s: str | None) -> str:
    return " ".join((s or "").split())


def _num(s: str) -> int | float | str:
    """A money amount as a number, or the raw text when it isn't a clear amount ("€1.200", "€-50", "€undefined").

    Same rules as the decider's parser. The raw text is kept so the decider sees the fact *was* on screen and asks
    about it, instead of waiting for a panel that is already open.
    """
    f = parse_money(s)
    if f is None:
        return s
    return int(f) if f.is_integer() else f


def _today(header: str | None) -> str | None:
    m = re.search(r"(\d{1,2}) ([A-Za-z]{3})[a-z]* (\d{4})", header or "")
    if m and m.group(2).lower() in _MONTHS:
        return datetime(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1))).date().isoformat()
    return None


def _expense_fields(raw: dict[str, Any]) -> dict[str, Any]:
    """What the expense desk's opened panels say. An unopened panel is empty, so its keys stay absent."""
    def after(key: str, label: str) -> str | None:
        text = _clean(raw.get(key))
        return text.removeprefix(label).strip() if text.startswith(label) else None

    def money(text: str) -> int | float | str:
        return _num(re.sub(r"^[A-Z]{3} ", "", text))

    fields: dict[str, Any] = {}
    for key, raw_key, label in (("employee", "employee", "Employee:"), ("category", "category", "Category:"),
                                ("note", "note", "Note:")):
        if (value := after(raw_key, label)) is not None:
            fields[key] = value
    if (amount := after("amount", "Amount:")) is not None:
        fields["amount"] = money(amount)
        if m := re.match(r"([A-Z]{3}) ", amount):
            fields["currency"] = m.group(1)
    if (age := after("age", "Days since expense:")) is not None:
        fields["days_since_expense"] = int(age) if age.isdigit() else age
    if (proof := after("proof", "Receipt:")) is not None:
        fields["receipt_attached"] = proof.startswith("attached")
        if fields["receipt_attached"]:
            shown = proof.removeprefix("attached,").strip()
            fields["receipt_amount"] = "unreadable" if shown == "amount unreadable" else money(shown)
    if (limit := after("limit", "Policy limit:")) is not None:
        fields["policy_limit"] = money(limit)
    return fields


def read_page(page) -> dict[str, Any]:
    return page.evaluate(_READ_JS)


def facts_from_dom(desk: Desk, raw: dict[str, Any], revealed: frozenset[str] | set[str] = frozenset()) -> CaseFacts | None:
    """Parse what read_page saw into CaseFacts. None when no case is on screen. Keys are present only if visible.

    Purchase: a panel that is open but unreadable still gives its key (raw text, or ``[]`` for a vendor list with no
    readable entries), so the decider asks about it rather than waiting. A key is absent only while its panel is
    unopened. An empty vendor list renders no text, so ``revealed`` ({"budget", "vendors"}: the panels the person
    opened, from their clicks) and enabled route buttons (both panels open) tell "opened, empty" from "not opened".
    """
    fields: dict[str, Any] = {}
    if desk == "invoice":
        heading = _clean(raw.get("heading"))
        if " / " not in heading:
            return None
        fields["name"], case_id = (p.strip() for p in heading.rsplit(" / ", 1))
        if raw.get("status") is not None:
            fields["status"] = _clean(raw["status"]).removeprefix("Status: ")
        if raw.get("reply") is not None:
            fields["reply"] = _clean(raw["reply"])
        if _clean(raw.get("notice")):
            fields["notice"] = _clean(raw["notice"])
    elif desk == "expense":
        item = _clean(raw.get("item"))
        if " · " not in item:
            return None
        case_id = item.split(" · ", 1)[0]
        fields = _expense_fields(raw)
        if receipt := _clean(raw.get("receipt")):
            fields["receipt"] = receipt  # the saved route, as on the purchase desk (not the proof of purchase)
    else:
        item = _clean(raw.get("item"))
        if " · " not in item:
            return None
        case_id, fields["item"] = (p.strip() for p in item.split(" · ", 1))
        m = re.match(r"(\S+) requested from (.+)\.$", _clean(raw.get("request")))
        if m:
            fields["total"], fields["preferred"] = _num(m.group(1)), m.group(2)
        for part in (raw.get("facts") or "").split("  |  "):  # the desk joins its panels with "  |  "
            part = part.strip()
            if b := re.fullmatch(r"Budget\s*(.*)", part):
                fields["budget"] = _num(b.group(1))
            elif part:
                fields["vendors"] = [
                    {"name": n.strip(), "status": s.strip()}
                    for n, s in (v.rsplit(":", 1) for v in part.split(" / ") if ":" in v)
                ]
        both = bool(raw.get("routes_enabled"))
        if "budget" not in fields and ("budget" in revealed or both):
            fields["budget"] = ""  # opened, but showed nothing readable
        if "vendors" not in fields and ("vendors" in revealed or both):
            fields["vendors"] = []  # opened, empty list
        receipt = _clean(raw.get("receipt"))
        if receipt:
            fields["receipt"] = receipt
    today = _today(raw.get("header"))
    return CaseFacts(WORKFLOW[desk], case_id, fields, **({"today": today} if today else {}))


def extract_facts(page, desk: Desk) -> CaseFacts | None:
    return facts_from_dom(desk, read_page(page))


def saved_result(facts: CaseFacts | None) -> str | None:
    """The case's saved outcome as shown on screen (status or receipt), or None while it is still open."""
    if facts is None:
        return None
    if facts.workflow_id == INVOICE:
        status = facts.fields.get("status")
        return status if status and status != "Open" else None
    receipt = facts.fields.get("receipt")
    return receipt if receipt and receipt != "Not routed" else None
