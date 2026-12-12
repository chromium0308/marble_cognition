"""The Windows side of the glass: see-through corners, the 28px region, docked bottom-right.

No blur: acrylic and the DWM system backdrops fill the whole window rectangle and ignore both the window region and the
page's transparency, so they show square corners behind the rounded glass. The window is pywebview's transparent one
with the backdrop switched off, painted with the kit's ``glass-strong`` fill. pywebview itself asks for Mica on a
dark-themed Windows, so the backdrop is switched off again every time the window is placed.

The maths is pure; ``system()`` is the thin ctypes layer and is None anywhere but Windows.
"""
from __future__ import annotations

import ctypes
import math
import sys

INSET = 16  # --space-4, in CSS px


def dock(work: tuple[int, int, int, int], w: int, h: int, scale: float = 1.0) -> tuple[int, int, int, int]:
    """(x, y, width, height) in physical pixels for a ``w`` x ``h`` CSS shape, bottom-right of the work area."""
    left, top, right, bottom = work
    inset = round(INSET * scale)
    pw = min(math.ceil(w * scale), right - left - 2 * inset)
    ph = min(math.ceil(h * scale), bottom - top - 2 * inset)
    return right - inset - pw, bottom - inset - ph, pw, ph


def region_box(pw: int, ph: int, radius: float, scale: float) -> tuple[int, int, int, int, int, int]:
    """Arguments of ``CreateRoundRectRgn``: the corner ellipse is twice the radius, never more than the shape."""
    d = min(round(2 * radius * scale), pw, ph)
    return 0, 0, pw + 1, ph + 1, d, d


def anchor(box, actual: tuple[int, int], region):
    """Where to put a window that came out ``actual`` instead of the asked-for size, and where to clip it: the page is
    anchored to its bottom-right corner, so both follow that corner. -> ((x, y), region)"""
    x, y, w, h = box
    dx, dy = actual[0] - w, actual[1] - h
    left, top, right, bottom, ew, eh = region
    return (x - dx, y - dy), (left + dx, top + dy, right + dx, bottom + dy, ew, eh)


def apply_glass(os_, hwnd: int) -> None:
    """Nothing behind the page, so what is outside the glass shape is the desktop."""
    if os_ is not None:
        os_.no_backdrop(hwnd)


class _Rect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class Win32:
    """The ctypes calls, each a few lines. Only constructed on Windows."""

    def __init__(self) -> None:
        from ctypes import wintypes

        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self.dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
        self.gdi32.CreateRoundRectRgn.restype = wintypes.HRGN
        self.user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HRGN, wintypes.BOOL]
        self.user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                             ctypes.c_int, ctypes.c_uint]
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]

    def no_backdrop(self, hwnd: int) -> bool:
        none = ctypes.c_int(1)  # DWMSBT_NONE; 38 = DWMWA_SYSTEMBACKDROP_TYPE (Windows 11 22H2+)
        return self.dwm.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(none), ctypes.sizeof(none)) == 0

    def scale(self, hwnd: int) -> float:
        try:
            return (self.user32.GetDpiForWindow(ctypes.c_void_p(hwnd)) or 96) / 96
        except AttributeError:
            return 1.0

    def work_area(self) -> tuple[int, int, int, int]:
        r = _Rect()
        self.user32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
        return r.left, r.top, r.right, r.bottom

    def place(self, hwnd: int, box: tuple[int, int, int, int], region: tuple[int, ...]) -> None:
        """Move, size and re-round in one go, without taking focus from the person."""
        x, y, w, h = box
        self.no_backdrop(hwnd)
        self.user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), x, y, w, h, 0x0010)  # HWND_TOPMOST, SWP_NOACTIVATE
        r = _Rect()
        self.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
        (ax, ay), region = anchor(box, (r.right - r.left, r.bottom - r.top), region)
        if (ax, ay) != (x, y):  # Windows kept it bigger than asked
            self.user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), ax, ay, 0, 0, 0x0011)  # ... | SWP_NOSIZE
        self.user32.SetWindowRgn(hwnd, self.gdi32.CreateRoundRectRgn(*region), True)  # Windows owns the region now

    def foreground(self) -> int:
        return self.user32.GetForegroundWindow() or 0


def system() -> Win32 | None:
    return Win32() if sys.platform == "win32" else None
