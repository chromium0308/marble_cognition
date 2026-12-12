"""Are the Glass window's corners see-through? Opens the real window for a few seconds (Windows, a visible desktop).

    uv run --extra desktop --with pillow python scripts/glass_corner_check.py [--crops DIR]

It shows the presence pill, the presence dot and a card, and for each grabs the screen with the window shown and hidden:
the pixel just inside each corner of the window rect must be the same both times. Exit 0 if all are.
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import time
from ctypes import wintypes
from pathlib import Path

ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # per-monitor: rects and grabs in real pixels

import webview  # noqa: E402
from PIL import ImageGrab  # noqa: E402

from marble_cognition.desktop import win_glass  # noqa: E402
from marble_cognition.desktop.host import WebviewWindow  # noqa: E402
from marble_cognition.desktop.samples import SAMPLES  # noqa: E402

SHAPES = ("pill", "dot", "offer")
TOLERANCE = 6  # per channel; what is behind the window can move a little between the two grabs
user32 = ctypes.windll.user32


def rect(hwnd: int) -> tuple[int, int, int, int]:
    r = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def grab(box):
    time.sleep(0.4)
    return ImageGrab.grab(bbox=box, all_screens=True).convert("RGB")


def corners(image) -> list[tuple[int, int, int]]:
    w, h = image.size
    return [image.getpixel(p) for p in ((1, 1), (w - 2, 1), (1, h - 2), (w - 2, h - 2))]


def check(host: WebviewWindow, name: str, crops: Path | None) -> bool:
    host.render(SAMPLES[name])
    time.sleep(1.0)
    box = rect(host.hwnd)
    shown = grab(box)
    user32.ShowWindow(wintypes.HWND(host.hwnd), 0)  # SW_HIDE
    behind = grab(box)
    user32.ShowWindow(wintypes.HWND(host.hwnd), 4)  # SW_SHOWNOACTIVATE
    if crops:
        shown.resize((shown.width * 2, shown.height * 2), 0).save(crops / f"corner-{name}.png")
    pairs = list(zip(corners(shown), corners(behind)))
    ok = all(abs(a - b) <= TOLERANCE for s, h in pairs for a, b in zip(s, h))
    middle = shown.getpixel((shown.width // 2, 6))  # inside the card: proves the window was really there
    drawn = middle != behind.getpixel((shown.width // 2, 6))
    print(f"{name:6} {shown.width}x{shown.height} corners shown/behind "
          f"{['=' if s == h else f'{s}/{h}' for s, h in pairs]} fill {middle} -> {'PASS' if ok and drawn else 'FAIL'}")
    return ok and drawn


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--crops", type=Path, default=None, help="also save 2x crops of each shape here")
    args = ap.parse_args()
    host = WebviewWindow(webview, os_=win_glass.system(), log=lambda _m: None)
    host.create()
    results: list[bool] = []

    def run() -> None:
        try:
            time.sleep(1.5)
            results.extend(check(host, name, args.crops) for name in SHAPES)
            host.window.native.on_system_theme_changed(None, None)  # a Windows theme change must not bring Mica back
            results.append(check(host, "offer", None))
        finally:
            host.close()

    webview.start(run)
    return 0 if len(results) == len(SHAPES) + 1 and all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
