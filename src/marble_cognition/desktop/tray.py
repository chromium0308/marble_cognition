"""Pause / Quit in the system tray, if pystray is installed (``--extra desktop``). The window's dock has both too."""
from __future__ import annotations

from typing import Any


def start_tray(sink, log=print, extra: list[tuple[str, str]] | None = None) -> Any:
    """An icon running on its own thread, or None. `extra`: more menu entries as (label, action kind)."""
    try:
        import pystray
        from PIL import Image, ImageDraw
    except Exception as e:  # not installed, or no tray on this system
        log(f"[tray] off: {type(e).__name__}")
        return None
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(image).ellipse((12, 12, 52, 52), fill=(0x3E, 0xE2, 0x7A, 255))  # the accent orb

    def pause(_icon, _item) -> None:
        sink.on_action({"kind": "resume" if sink.paused else "pause"})

    def quit_(icon, _item) -> None:
        sink.on_action({"kind": "quit"})
        icon.stop()

    def send(kind: str):
        return lambda _icon, _item: sink.on_action({"kind": kind})

    menu = pystray.Menu(pystray.MenuItem(lambda _i: "Resume" if sink.paused else "Pause", pause),
                        *[pystray.MenuItem(label, send(kind)) for label, kind in extra or []],
                        pystray.MenuItem("Quit Lychee", quit_))
    try:
        icon = pystray.Icon("marble", image, "Lychee", menu)
        icon.run_detached()
    except Exception as e:
        log(f"[tray] off: {type(e).__name__}: {e}")
        return None
    return icon
