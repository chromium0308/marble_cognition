"""The Windows side of the glass: real acrylic blur behind the window, 28px corners, docked bottom-right.

Acrylic first through ``SetWindowCompositionAttribute`` (ACCENT_ENABLE_ACRYLICBLURBEHIND), because it stays blurred
while the window is unfocused and Marble almost never has focus; ``DWMWA_SYSTEMBACKDROP_TYPE`` only if that fails (it
goes flat when inactive); else the kit's ``glass-strong`` fill, also when Windows "Transparency effects" is off.

The maths and the choice are pure; ``system()`` is the thin ctypes layer and is None anywhere but Windows.
"""
from __future__ import annotations

import ctypes
import math
import sys
from typing import Callable

INSET = 16  # --space-4, in CSS px
_PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def gradient(r: int, g: int, b: int, a: int) -> int:
    """A tint as the accent policy wants it: 0xAABBGGRR."""
    return (a << 24) | (b << 16) | (g << 8) | r


TINT = gradient(0x2A, 0x25, 0x22, 0x40)  # a light warm tint; the kit's glass paints on top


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


def _registry_value() -> int:
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE) as key:
        return winreg.QueryValueEx(key, "EnableTransparency")[0]


def transparency_enabled(read: Callable[[], int] | None = None) -> bool:
    """Windows' "Transparency effects" switch. On by default; always off where there is no Windows."""
    if read is None:
        if sys.platform != "win32":
            return False
        read = _registry_value
    try:
        return bool(read())
    except OSError:
        return True


def apply_glass(os_, hwnd: int, transparency: bool) -> str:
    """Blur behind the window. -> "acrylic", or "solid" for the kit's glass-strong."""
    if os_ is None or not transparency:
        return "solid"
    return "acrylic" if os_.acrylic(hwnd, TINT) or os_.backdrop(hwnd) else "solid"


class _AccentPolicy(ctypes.Structure):
    _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int), ("gradient", ctypes.c_uint32),
                ("animation", ctypes.c_int)]


class _CompositionData(ctypes.Structure):
    _fields_ = [("attribute", ctypes.c_int), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]


class _Margins(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int), ("top", ctypes.c_int), ("bottom", ctypes.c_int)]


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

    def acrylic(self, hwnd: int, tint: int) -> bool:
        try:
            set_attribute = self.user32.SetWindowCompositionAttribute
        except AttributeError:
            return False
        set_attribute.argtypes = [ctypes.c_void_p, ctypes.POINTER(_CompositionData)]
        policy = _AccentPolicy(4, 2, tint, 0)  # ACCENT_ENABLE_ACRYLICBLURBEHIND, all borders
        data = _CompositionData(19, ctypes.cast(ctypes.pointer(policy), ctypes.c_void_p), ctypes.sizeof(policy))
        return bool(set_attribute(hwnd, ctypes.byref(data)))  # 19 = WCA_ACCENT_POLICY

    def backdrop(self, hwnd: int) -> bool:
        margins = _Margins(-1, -1, -1, -1)
        self.dwm.DwmExtendFrameIntoClientArea(ctypes.c_void_p(hwnd), ctypes.byref(margins))
        for attribute, value in ((20, 1), (38, 3)):  # dark mode; DWMWA_SYSTEMBACKDROP_TYPE = transient (acrylic)
            v = ctypes.c_int(value)
            result = self.dwm.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(v), ctypes.sizeof(v))
        return result == 0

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
