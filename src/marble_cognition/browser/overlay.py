"""Load the overlay script into a page and normalise what it sends back."""
from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any, Callable

from ..models import UIEvent

BINDING = "marbleBridge"
_TYPES = {"click", "type", "select", "focus", "blur", "observe"}


@cache
def overlay_script() -> str:
    return (Path(__file__).with_name("overlay.js")).read_text(encoding="utf-8")


def install(page, on_message: Callable[[dict], None]) -> None:
    """Expose the bridge and add the overlay as an init script. Call before page.goto.

    The callback only queues: Playwright's sync API must not be re-entered from inside a binding.
    The page's own CSP (purchase desk) is handled by the context option bypass_csp=True.
    """
    page.expose_binding(BINDING, lambda _source, payload: on_message(payload))
    page.add_init_script(script=overlay_script())


def render(page, view: dict[str, Any]) -> None:
    page.evaluate("v => window.__marble && window.__marble.render(v)", view)


def overlay_state(page) -> dict[str, Any]:
    return page.evaluate("() => window.__marble ? window.__marble.state() : null")


def normalise_event(raw: Any) -> UIEvent | None:
    """A raw event dict from overlay.js -> UIEvent, or None if it is malformed."""
    if not isinstance(raw, dict):
        return None
    typ = raw.get("type")
    target = " ".join(str(raw.get("target") or "").split())[:200]
    if typ not in _TYPES or not target:
        return None
    try:
        t_ms = int(raw["t_ms"])
    except (KeyError, TypeError, ValueError):
        return None
    value = raw.get("value")
    return UIEvent(t_ms=t_ms, type=typ, target=target, value=None if value is None else str(value))
