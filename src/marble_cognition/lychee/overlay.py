"""Load the Lychee overlay into a browser context (both desks) and talk to it."""
from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import Any, Callable

BINDING = "lycheeBridge"


@cache
def overlay_script() -> str:
    return Path(__file__).with_name("overlay.js").read_text(encoding="utf-8")


def install(context, on_message: Callable[[dict], None]) -> None:
    """Expose the bridge and add the overlay as a context-wide init script. Call before opening pages.

    The callback must only queue: Playwright's sync API must not be re-entered from inside a binding.
    """
    context.expose_binding(BINDING, lambda _source, payload: on_message(payload))
    context.add_init_script(script=overlay_script())


def render(page, view: dict[str, Any]) -> None:
    page.evaluate("v => window.__lychee && window.__lychee.render(v)", view)


def overlay_state(page) -> dict[str, Any] | None:
    return page.evaluate("() => window.__lychee ? window.__lychee.state() : null")


def set_exec(page, on: bool) -> None:
    """While on, the overlay ignores events: Lychee's own clicks are not a demonstration and not the person's input."""
    page.evaluate("on => window.__lychee && window.__lychee.exec(on)", bool(on))
