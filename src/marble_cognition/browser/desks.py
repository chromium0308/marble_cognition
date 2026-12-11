"""Marble's two practice desks: where they live, and the facts a person can see on them."""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from ..models import INVOICE, PURCHASE, CaseFacts
from ..traces import REPO, UPSTREAM, purchase_cases

Desk = Literal["invoice", "purchase"]
WORKFLOW = {"invoice": INVOICE, "purchase": PURCHASE}
VIEWPORT = {"invoice": {"width": 1100, "height": 820}, "purchase": {"width": 1200, "height": 750}}
OUT = REPO / "out"


def desk_url(desk: Desk, case_id: str | None = None, out: Path = OUT) -> str:
    """file:// URL of the desk. The purchase desk gets its case injected the way Marble's starter does it."""
    if desk == "invoice":
        return (UPSTREAM / "app" / "index.html").as_uri()
    case = next((c for c in purchase_cases() if c["id"] == case_id), None)
    if case is None:
        raise ValueError(f"unknown purchase case {case_id!r}")
    html = (UPSTREAM / "app" / "purchase" / "desk.html").read_text(encoding="utf-8")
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
          queue: [...document.querySelectorAll('#queue button')].filter(seen).map(b => b.textContent)};
}"""

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _clean(s: str | None) -> str:
    return " ".join((s or "").split())


def _num(s: str) -> int | float:
    f = float(s.replace(",", ""))
    return int(f) if f.is_integer() else f


def _today(header: str | None) -> str | None:
    m = re.search(r"(\d{1,2}) ([A-Za-z]{3})[a-z]* (\d{4})", header or "")
    if m and m.group(2).lower() in _MONTHS:
        return datetime(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1))).date().isoformat()
    return None


def read_page(page) -> dict[str, Any]:
    return page.evaluate(_READ_JS)


def facts_from_dom(desk: Desk, raw: dict[str, Any]) -> CaseFacts | None:
    """Parse what read_page saw into CaseFacts. None when no case is on screen. Keys are present only if visible."""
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
    else:
        item = _clean(raw.get("item"))
        if " · " not in item:
            return None
        case_id, fields["item"] = (p.strip() for p in item.split(" · ", 1))
        m = re.match(r"€([\d.,]+) requested from (.+)\.$", _clean(raw.get("request")))
        if m:
            fields["total"], fields["preferred"] = _num(m.group(1)), m.group(2)
        for part in (raw.get("facts") or "").split("  |  "):  # the desk joins its panels with "  |  "
            part = part.strip()
            if b := re.fullmatch(r"Budget €([\d.,]+)", part):
                fields["budget"] = _num(b.group(1))
            elif part:
                fields["vendors"] = [
                    {"name": n.strip(), "status": s.strip()}
                    for n, s in (v.rsplit(":", 1) for v in part.split(" / ") if ":" in v)
                ]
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
