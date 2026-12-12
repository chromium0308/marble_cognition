"""The background loop: the runtime runs until the desk closes or Quit, and stands still while paused."""
from __future__ import annotations

import threading
import time

from .sink import PASSIVE, DesktopOverlay

_SLICE_S = 0.5


def drive(rt, sink: DesktopOverlay, stop: threading.Event, timeout_s: float | None = None) -> None:
    deadline = None if timeout_s is None else time.monotonic() + timeout_s
    while not (stop.is_set() or sink.quit or rt.page.is_closed()):
        if deadline is not None and time.monotonic() >= deadline:
            return
        try:
            if sink.paused:
                rt.page.wait_for_timeout(100)
                while rt.inbox:
                    msg = rt.inbox.pop(0)
                    if isinstance(msg, dict) and msg.get("kind") in PASSIVE:
                        rt.handle(msg)  # keeps track of the desk; no tick, so nothing is decided or done
                sink.sync(rt)
            else:
                rt.run(
                    until=lambda: sink.paused or sink.quit or stop.is_set(),
                    timeout_s=_SLICE_S,
                    suspend=lambda: sink.paused or sink.quit or sink.stop_pending() or stop.is_set(),
                )
                sink.sync(rt)
        except Exception:
            if rt.page.is_closed():  # the person closed the desk
                return
            raise
