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
SW_HIDE = 0
SW_SHOWNA = 8
SW_RESTORE = 9
GA_ROOT = 2
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_CLIPSIBLINGS = 0x04000000
WS_CLIPCHILDREN = 0x02000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
SWP_NOMOVE = 0x0002
SWP_FRAMECHANGED = 0x0020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x00000002
DWMWA_EXTENDED_FRAME_BOUNDS = 9
VK_CONTROL = 0x11
VK_V = 0x56
VK_RETURN = 0x0D
VK_ESCAPE = 0x1B
VK_DOWN = 0x28
INPUT_MOUSE = 0
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
WM_CLOSE = 0x0010
SM_CXVIRTUALSCREEN = 78
SM_XVIRTUALSCREEN = 76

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


def get_root_hwnd(hwnd: int) -> int:
    """Return the true top-level Win32 window HWND for a Tk/Toplevel widget handle."""
    if sys.platform != "win32" or not hwnd:
        return 0
    try:
        root = int(ctypes.windll.user32.GetAncestor(int(hwnd), GA_ROOT))
        return root or int(hwnd)
    except OSError:
        return int(hwnd)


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


def set_window_bounds_visible(
    hwnd: int,
    x: int,
    y: int,
    width: int,
    height: int,
    *,
    topmost: bool | None = None,
) -> None:
    """Position & resize a window so its visible DWM frame matches (x, y, width, height)."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            return
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)

        # Compensate for Windows 10/11 invisible DWM resize borders
        raw_rect = get_window_rect(hwnd, visible_frame=False)
        vis_rect = get_window_rect(hwnd, visible_frame=True)
        if raw_rect and vis_rect:
            pad_left = vis_rect[0] - raw_rect[0]
            pad_top = vis_rect[1] - raw_rect[1]
            pad_w = raw_rect[2] - vis_rect[2]
            pad_h = raw_rect[3] - vis_rect[3]
            adj_x = x - pad_left
            adj_y = y - pad_top
            adj_w = width + pad_w
            adj_h = height + pad_h
        else:
            adj_x, adj_y, adj_w, adj_h = x, y, width, height

        flags = SWP_NOACTIVATE
        if topmost is None:
            flags |= SWP_NOZORDER
            insert_after = 0
        else:
            insert_after = HWND_TOPMOST if topmost else HWND_NOTOPMOST

        user32.SetWindowPos(
            hwnd,
            insert_after,
            int(adj_x),
            int(adj_y),
            int(adj_w),
            int(adj_h),
            flags,
        )
    except OSError:
        pass


def get_virtual_screen_bounds() -> tuple[int, int]:
    """Return (min_x, max_x) of the Windows virtual desktop in physical pixels."""
    if sys.platform != "win32":
        return (0, 1920)
    try:
        user32 = ctypes.windll.user32
        min_x = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        width = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        return (min_x, min_x + max(width, 800))
    except OSError:
        return (0, 1920)


def list_visible_window_hwnds() -> set[int]:
    """Return the set of all currently visible top-level window HWNDs."""
    if sys.platform != "win32":
        return set()
    hwnds: set[int] = set()
    enum_proc_type = ctypes.WINFUNCTYPE(
        ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM
    )
    user32 = ctypes.windll.user32

    def _cb(hwnd: int, _lparam: int) -> bool:
        if user32.IsWindowVisible(hwnd):
            hwnds.add(int(hwnd))
        return True

    try:
        user32.EnumWindows(enum_proc_type(_cb), 0)
    except OSError:
        return set()
    return hwnds


def find_visible_window_by_title_keywords(
    keywords: tuple[str, ...], *, exclude_hwnds: set[int] | None = None
) -> int:
    """Find a visible top-level window whose title contains any of keywords (case-insensitive)."""
    if sys.platform != "win32" or not keywords:
        return 0
    excluded = exclude_hwnds or set()
    lowered_keys = tuple(k.lower() for k in keywords)
    found: list[int] = []

    enum_proc_type = ctypes.WINFUNCTYPE(
        ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM
    )
    user32 = ctypes.windll.user32

    def _cb(hwnd: int, _lparam: int) -> bool:
        if hwnd in excluded or not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title_lower = buf.value.lower()
        if any(k in title_lower for k in lowered_keys):
            found.append(int(hwnd))
            return False
        return True

    try:
        user32.EnumWindows(enum_proc_type(_cb), 0)
    except OSError:
        return 0
    return found[0] if found else 0


def set_window_visible(hwnd: int, visible: bool) -> None:
    """Show (without stealing focus) or hide a top-level window."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        if user32.IsWindow(hwnd):
            user32.ShowWindow(hwnd, SW_SHOWNA if visible else SW_HIDE)
    except OSError:
        pass


def set_window_opacity(hwnd: int, percent: int) -> None:
    """Apply translucent opacity (30-100%) to a top-level Win32 window."""
    if sys.platform != "win32" or not hwnd:
        return
    clamped = max(30, min(100, int(percent)))
    alpha = int(round(255 * clamped / 100.0))
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            return
        ex_style = int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE))
        if not (ex_style & WS_EX_LAYERED):
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style | WS_EX_LAYERED)
        user32.SetLayeredWindowAttributes(hwnd, 0, alpha, LWA_ALPHA)
    except OSError:
        pass


def make_tool_window(hwnd: int) -> None:
    """Hide a docked overlay window from the Windows taskbar using WS_EX_TOOLWINDOW."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            return
        ex_style = int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE))
        new_style = (ex_style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
        if new_style != ex_style:
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
    except OSError:
        pass


def _configure_user32_win_api() -> object:
    user32 = ctypes.windll.user32
    hwnd_t = ctypes.wintypes.HWND
    user32.IsWindow.argtypes = [hwnd_t]
    user32.IsWindow.restype = ctypes.wintypes.BOOL
    user32.GetParent.argtypes = [hwnd_t]
    user32.GetParent.restype = hwnd_t
    user32.SetParent.argtypes = [hwnd_t, hwnd_t]
    user32.SetParent.restype = hwnd_t
    user32.GetWindowLongW.argtypes = [hwnd_t, ctypes.c_int]
    user32.GetWindowLongW.restype = ctypes.c_long
    user32.SetWindowLongW.argtypes = [hwnd_t, ctypes.c_int, ctypes.c_long]
    user32.SetWindowLongW.restype = ctypes.c_long
    user32.GetClientRect.argtypes = [hwnd_t, ctypes.POINTER(ctypes.wintypes.RECT)]
    user32.GetClientRect.restype = ctypes.wintypes.BOOL
    user32.MoveWindow.argtypes = [
        hwnd_t,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.wintypes.BOOL,
    ]
    user32.MoveWindow.restype = ctypes.wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        hwnd_t,
        hwnd_t,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.wintypes.UINT,
    ]
    user32.SetWindowPos.restype = ctypes.wintypes.BOOL
    user32.EnableWindow.argtypes = [hwnd_t, ctypes.wintypes.BOOL]
    user32.EnableWindow.restype = ctypes.wintypes.BOOL
    user32.GetWindowThreadProcessId.argtypes = [hwnd_t, ctypes.POINTER(ctypes.wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = ctypes.wintypes.DWORD
    user32.AttachThreadInput.argtypes = [
        ctypes.wintypes.DWORD,
        ctypes.wintypes.DWORD,
        ctypes.wintypes.BOOL,
    ]
    user32.AttachThreadInput.restype = ctypes.wintypes.BOOL
    return user32


def attach_window_input(parent_hwnd: int, child_hwnd: int, attach: bool = True) -> None:
    """Share Win32 mouse/keyboard focus queue between host and cross-process child."""
    if sys.platform != "win32" or not parent_hwnd or not child_hwnd:
        return
    try:
        user32 = _configure_user32_win_api()
        pid1 = ctypes.wintypes.DWORD(0)
        pid2 = ctypes.wintypes.DWORD(0)
        tid1 = int(user32.GetWindowThreadProcessId(parent_hwnd, ctypes.byref(pid1)))
        tid2 = int(user32.GetWindowThreadProcessId(child_hwnd, ctypes.byref(pid2)))
        if tid1 and tid2 and tid1 != tid2:
            user32.AttachThreadInput(tid1, tid2, attach)
    except OSError:
        pass


def get_client_size(hwnd: int) -> tuple[int, int] | None:
    """Return physical (width, height) of hwnd's client area."""
    if sys.platform != "win32" or not hwnd:
        return None
    try:
        user32 = _configure_user32_win_api()
        if not user32.IsWindow(hwnd):
            return None
        rect = ctypes.wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        return (max(1, int(rect.right - rect.left)), max(1, int(rect.bottom - rect.top)))
    except OSError:
        return None


def is_child_of(child_hwnd: int, parent_hwnd: int) -> bool:
    """Return True if child_hwnd is currently parented directly inside parent_hwnd."""
    if sys.platform != "win32" or not child_hwnd or not parent_hwnd:
        return False
    try:
        user32 = _configure_user32_win_api()
        return int(user32.GetParent(child_hwnd) or 0) == int(parent_hwnd)
    except OSError:
        return False


def resize_child_to_parent(child_hwnd: int, parent_hwnd: int) -> None:
    """Resize an embedded child HWND to fill its parent's exact physical client rect."""
    if sys.platform != "win32" or not child_hwnd or not parent_hwnd:
        return
    try:
        user32 = _configure_user32_win_api()
        if not user32.IsWindow(child_hwnd) or not user32.IsWindow(parent_hwnd):
            return
        rect = ctypes.wintypes.RECT()
        if not user32.GetClientRect(parent_hwnd, ctypes.byref(rect)):
            return
        width = max(1, rect.right - rect.left)
        height = max(1, rect.bottom - rect.top)
        user32.MoveWindow(child_hwnd, 0, 0, width, height, True)
    except OSError:
        pass


def embed_child_window(child_hwnd: int, parent_hwnd: int) -> bool:
    """Reparent an external top-level HWND inside parent_hwnd as a seamless WS_CHILD."""
    if sys.platform != "win32" or not child_hwnd or not parent_hwnd:
        return False
    try:
        user32 = _configure_user32_win_api()
        if not user32.IsWindow(child_hwnd) or not user32.IsWindow(parent_hwnd):
            return False
        parent_style = int(user32.GetWindowLongW(parent_hwnd, GWL_STYLE))
        if not (parent_style & WS_CLIPCHILDREN):
            user32.SetWindowLongW(parent_hwnd, GWL_STYLE, parent_style | WS_CLIPCHILDREN)

        style = int(user32.GetWindowLongW(child_hwnd, GWL_STYLE))
        strip_mask = (
            WS_POPUP
            | WS_CAPTION
            | WS_THICKFRAME
            | WS_MINIMIZEBOX
            | WS_MAXIMIZEBOX
            | WS_SYSMENU
        )
        new_style = (style & ~strip_mask) | WS_CHILD | WS_VISIBLE | WS_CLIPSIBLINGS
        user32.SetWindowLongW(child_hwnd, GWL_STYLE, new_style)
        user32.SetParent(child_hwnd, parent_hwnd)
        user32.EnableWindow(child_hwnd, True)
        attach_window_input(parent_hwnd, child_hwnd, True)

        rect = ctypes.wintypes.RECT()
        user32.GetClientRect(parent_hwnd, ctypes.byref(rect))
        width = max(1, rect.right - rect.left)
        height = max(1, rect.bottom - rect.top)

        user32.SetWindowPos(
            child_hwnd,
            0,
            0,
            0,
            width,
            height,
            SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        return int(user32.GetParent(child_hwnd) or 0) == int(parent_hwnd)
    except OSError:
        return False


def set_clipboard_text(text: str) -> bool:
    """Write Unicode text to the Windows clipboard via Win32 API."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    kernel32.GlobalAlloc.argtypes = [ctypes.wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [ctypes.wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.wintypes.HGLOBAL]
    user32.SetClipboardData.argtypes = [ctypes.wintypes.UINT, ctypes.wintypes.HANDLE]

    if not user32.OpenClipboard(0):
        return False
    try:
        user32.EmptyClipboard()
        encoded = (text + "\0").encode("utf-16-le")
        hglobal = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hglobal:
            return False
        ptr = kernel32.GlobalLock(hglobal)
        if not ptr:
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(hglobal)
        user32.SetClipboardData(CF_UNICODETEXT, hglobal)
        return True
    except OSError:
        return False
    finally:
        user32.CloseClipboard()


def click_relative_in_window(hwnd: int, rel_x: float, rel_y: float) -> bool:
    """Left-click a relative (x, y) point inside a top-level or WS_CHILD window."""
    if sys.platform != "win32" or not hwnd:
        return False
    rect = get_window_rect(hwnd, visible_frame=False)
    if rect is None:
        return False
    left, top, width, height = rect
    target_x = int(left + width * rel_x)
    target_y = int(top + height * rel_y)
    try:
        user32 = ctypes.windll.user32
        root = get_root_hwnd(hwnd)
        if root:
            user32.SetForegroundWindow(root)
        time.sleep(0.04)
        user32.SetCursorPos(target_x, target_y)
        time.sleep(0.03)
        _send_inputs(
            [
                INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTDOWN)),
                INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTUP)),
            ]
        )
        time.sleep(0.14)
        return True
    except OSError:
        return False


def click_and_paste_in_window(
    hwnd: int, rel_x: float, rel_y: float, text: str
) -> bool:
    """Click a relative (x, y) position in a top-level or WS_CHILD window, paste text, and confirm."""
    if sys.platform != "win32" or not hwnd or not text.strip():
        return False
    # visible_frame=False uses GetWindowRect which works on both top-level and WS_CHILD HWNDs
    rect = get_window_rect(hwnd, visible_frame=False)
    if rect is None:
        return False
    left, top, width, height = rect
    target_x = int(left + width * rel_x)
    target_y = int(top + height * rel_y)

    try:
        user32 = ctypes.windll.user32
        root = get_root_hwnd(hwnd)
        if root:
            user32.SetForegroundWindow(root)
        time.sleep(0.06)

        user32.SetCursorPos(target_x, target_y)
        time.sleep(0.04)
        _send_inputs(
            [
                INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTDOWN)),
                INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTUP)),
            ]
        )
        time.sleep(0.30)

        if not set_clipboard_text(text.strip()):
            return False

        # Paste (Ctrl+V) into the opened search input
        _send_inputs(
            [
                _make_key_input(VK_CONTROL, key_up=False),
                _make_key_input(VK_V, key_up=False),
                _make_key_input(VK_V, key_up=True),
                _make_key_input(VK_CONTROL, key_up=True),
            ]
        )
        time.sleep(0.35)

        # Click the first search result row in Flutter damage-calc.com (Enter alone does not select)
        first_res_x = int(left + width * 0.35)
        first_res_y = int(top + height * 0.205)
        user32.SetCursorPos(first_res_x, first_res_y)
        time.sleep(0.04)
        _send_inputs(
            [
                INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTDOWN)),
                INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(dwFlags=MOUSEEVENTF_LEFTUP)),
            ]
        )
        time.sleep(0.22)

        # Safety Escape: if no match existed, cleanly dismiss the search modal so it never stays stuck
        _send_inputs(
            [
                _make_key_input(VK_ESCAPE, key_up=False),
                _make_key_input(VK_ESCAPE, key_up=True),
            ]
        )
        time.sleep(0.15)
        return True
    except OSError:
        return False


def close_window(hwnd: int) -> None:
    """Politely ask a window to close via WM_CLOSE."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        user32 = ctypes.windll.user32
        if user32.IsWindow(hwnd):
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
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


_HICON_CACHE: list[int] = []


def set_window_icon_hires(hwnd: int, ico_path: str) -> bool:
    """Apply crisp HiDPI ICON_BIG (Taskbar/Alt+Tab) and ICON_SMALL (Titlebar) via Win32 LoadImageW."""
    if sys.platform != "win32" or not hwnd or not ico_path:
        return False
    try:
        user32 = ctypes.windll.user32
        root_hwnd = get_root_hwnd(hwnd)
        if not root_hwnd or not user32.IsWindow(root_hwnd):
            return False

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        SM_CXICON = 11
        SM_CYICON = 12
        SM_CXSMICON = 49
        SM_CYSMICON = 50

        user32.LoadImageW.argtypes = [
            ctypes.wintypes.HINSTANCE,
            ctypes.wintypes.LPCWSTR,
            ctypes.wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.wintypes.UINT,
        ]
        user32.LoadImageW.restype = ctypes.wintypes.HANDLE
        user32.SendMessageW.argtypes = [
            ctypes.wintypes.HWND,
            ctypes.wintypes.UINT,
            ctypes.wintypes.WPARAM,
            ctypes.wintypes.LPARAM,
        ]
        user32.SendMessageW.restype = ctypes.c_ssize_t

        big_w = max(48, int(user32.GetSystemMetrics(SM_CXICON)))
        big_h = max(48, int(user32.GetSystemMetrics(SM_CYICON)))
        small_w = max(24, int(user32.GetSystemMetrics(SM_CXSMICON)))
        small_h = max(24, int(user32.GetSystemMetrics(SM_CYSMICON)))

        hicon_big = int(
            user32.LoadImageW(None, str(ico_path), IMAGE_ICON, big_w, big_h, LR_LOADFROMFILE)
            or 0
        )
        hicon_small = int(
            user32.LoadImageW(None, str(ico_path), IMAGE_ICON, small_w, small_h, LR_LOADFROMFILE)
            or 0
        )
        if hicon_big:
            user32.SendMessageW(root_hwnd, WM_SETICON, ICON_BIG, hicon_big)
            _HICON_CACHE.append(hicon_big)
        if hicon_small:
            user32.SendMessageW(root_hwnd, WM_SETICON, ICON_SMALL, hicon_small)
            _HICON_CACHE.append(hicon_small)
        return bool(hicon_big or hicon_small)
    except OSError:
        return False
