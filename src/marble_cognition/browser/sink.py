"""Where the runtime shows the agent's state. ``InPageOverlay`` (the default) is the card on the desk page;
``desktop.sink.DesktopOverlay`` is the Marble Glass window. The runtime decides; a sink only shows."""
from __future__ import annotations

from typing import Any, Protocol

from .overlay import install, render


class OverlaySink(Protocol):
    def install(self, rt: Any) -> None:
        """Before page.goto: hook the person's events into ``rt.inbox``."""

    def render(self, rt: Any, view: dict[str, Any]) -> None:
        """The runtime's view changed."""

    def sync(self, rt: Any) -> None:
        """After every tick, for state the view doesn't carry."""


class InPageOverlay:
    def install(self, rt: Any) -> None:
        install(rt.page, rt.inbox.append)

    def render(self, rt: Any, view: dict[str, Any]) -> None:
        render(rt.page, view)

    def sync(self, rt: Any) -> None:
        pass
