"""Windows Win32 helpers for tracking the scrcpy window and sending shortcuts."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import sys
import time

VK_LMENU = 0xA4
VK_LSHIFT = 0xA0
VK_O = 0x4F

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
MAPVK_VK_TO_VSC = 0
SW_RESTORE = 9
DWMWA_EXTENDED_FRAME_BOUNDS = 9
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", ctypes.wintypes.DWORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.wintypes.WORD),
        ("wScan", ctypes.wintypes.WORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.wintypes.DWORD),
        ("wParamL", ctypes.wintypes.WORD),
        ("wParamH", ctypes.wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("_u",)
    _fields_ = [
        ("type", ctypes.wintypes.DWORD),
        ("_u", _INPUT_UNION),
    ]


def find_window_by_title(window_title: str) -> int:
    """Return the HWND of a top-level window matching window_title, or 0."""
    if sys.platform != "win32" or not window_title:
        return 0
    try:
        return int(ctypes.windll.user32.FindWindowW(None, window_title))
    except OSError:
        return 0


def get_window_rect(hwnd: int, *, visible_frame: bool = True) -> tuple[int, int, int, int] | None:
    """Return (x, y, width, height) in physical pixels for a visible, non-minimized window."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
            return None
        if user32.IsIconic(hwnd):
            return None
        rect = ctypes.wintypes.RECT()
        got_rect = False
        if visible_frame:
            try:
                hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
                    ctypes.wintypes.HWND(hwnd),
                    ctypes.wintypes.DWORD(DWMWA_EXTENDED_FRAME_BOUNDS),
                    ctypes.byref(rect),
                    ctypes.sizeof(rect),
                )
                got_rect = hr == 0
            except OSError:
                got_rect = False
        if not got_rect:
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return None
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if rect.left <= -30000 or rect.top <= -30000 or width < 40 or height < 16:
            return None
        return (int(rect.left), int(rect.top), int(width), int(height))
    except OSError:
        return None


def move_window_physical(hwnd: int, x: int, y: int) -> None:
    """Move a window using exact physical screen pixel coordinates (DPI-safe)."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        ctypes.windll.user32.SetWindowPos(
            hwnd,
            0,
            int(x),
            int(y),
            0,
            0,
            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE,
        )
    except OSError:
        pass


def get_foreground_hwnd() -> int:
    if sys.platform != "win32":
        return 0
    try:
        return int(ctypes.windll.user32.GetForegroundWindow())
    except OSError:
        return 0


def _make_key_input(vk: int, *, key_up: bool = False) -> INPUT:
    scan = int(ctypes.windll.user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC))
    flags = KEYEVENTF_KEYUP if key_up else 0
    return INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(
            wVk=vk,
            wScan=scan,
            dwFlags=flags,
            time=0,
            dwExtraInfo=0,
        ),
    )


def _send_inputs(inputs: list[INPUT]) -> bool:
    arr = (INPUT * len(inputs))(*inputs)
    sent = ctypes.windll.user32.SendInput(len(inputs), arr, ctypes.sizeof(INPUT))
    return sent == len(inputs)


def send_scrcpy_screen_toggle(hwnd: int, *, turn_on: bool) -> bool:
    """Focus scrcpy window and send Alt+O (off) or Alt+Shift+O (on)."""
    if sys.platform != "win32" or not hwnd:
        return False
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            return False
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.05)

        press_mods = [_make_key_input(VK_LMENU, key_up=False)]
        if turn_on:
            press_mods.append(_make_key_input(VK_LSHIFT, key_up=False))

        _send_inputs(press_mods)
        time.sleep(0.025)
        _send_inputs(
            [
                _make_key_input(VK_O, key_up=False),
                _make_key_input(VK_O, key_up=True),
            ]
        )
        time.sleep(0.025)

        release_mods: list[INPUT] = []
        if turn_on:
            release_mods.append(_make_key_input(VK_LSHIFT, key_up=True))
        release_mods.append(_make_key_input(VK_LMENU, key_up=True))
        return _send_inputs(release_mods)
    except OSError:
        return False
