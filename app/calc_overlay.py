"""Embedded WebView2 floating overlay for https://damage-calc.com/."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from app.paths import get_app_dir
from app.win32_helper import (
    close_window,
    find_window_by_title,
    get_virtual_screen_bounds,
    get_window_rect,
    set_window_bounds_visible,
    set_window_opacity,
    set_window_visible,
)

CALC_URL = "https://damage-calc.com/"
CALC_WINDOW_TITLE = "Pokemon Champions Damage Calc"
DEFAULT_CALC_WIDTH = 520
MIN_CALC_WIDTH = 360
CALC_GAP_PX = 4
OPACITY_STEPS = (100, 88, 75)


def run_calc_overlay_process() -> None:
    """Entry point for the child WebView2 process (`--calc-overlay`)."""
    import webview

    storage_dir = get_app_dir() / ".calc_webview2"
    storage_dir.mkdir(parents=True, exist_ok=True)

    webview.create_window(
        CALC_WINDOW_TITLE,
        CALC_URL,
        width=DEFAULT_CALC_WIDTH,
        height=760,
        min_size=(MIN_CALC_WIDTH, 400),
        on_top=True,
        resizable=True,
        background_color="#0F172A",
    )
    webview.start(
        gui="edgechromium",
        private_mode=False,
        storage_path=str(storage_dir),
    )


def _build_overlay_launch_cmd() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--calc-overlay"]
    main_script = Path(__file__).resolve().parent.parent / "main.py"
    return [sys.executable, str(main_script), "--calc-overlay"]


class DamageCalcOverlay:
    """Manages an embedded WebView2 child window overlaid on/beside the game window."""

    def __init__(self, on_log: Callable[[str], None] | None = None) -> None:
        self._on_log = on_log
        self._proc: subprocess.Popen[bytes] | None = None
        self._hwnd: int = 0
        self._visible: bool = False
        self._launched_at: float = 0.0
        self._last_target_rect: tuple[int, int, int, int] | None = None
        self._preferred_width: int = DEFAULT_CALC_WIDTH
        self._opacity_index: int = 1  # Default 88% sleek translucent overlay

    @property
    def is_visible(self) -> bool:
        return self._visible

    @property
    def opacity_percent(self) -> int:
        return OPACITY_STEPS[self._opacity_index]

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def _is_process_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def toggle(self) -> bool:
        """Toggle overlay visibility. Spawns WebView2 on first open; hides/shows instantly after."""
        if self._visible:
            self._visible = False
            if self._hwnd:
                set_window_visible(self._hwnd, False)
            self._log("[계산기] 오버레이 숨김 (상태 유지됨)")
            return False

        if self._is_process_alive() and self._hwnd:
            self._visible = True
            self._last_target_rect = None
            set_window_visible(self._hwnd, True)
            set_window_opacity(self._hwnd, self.opacity_percent)
            self._log("[계산기] 오버레이 다시 표시")
            return True

        return self._spawn()

    def _spawn(self) -> bool:
        cmd = _build_overlay_launch_cmd()
        self._log("[계산기] 내장 WebView2 오버레이 실행 (https://damage-calc.com/)")
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError as exc:
            self._log(f"[오류] WebView2 오버레이 실행 실패: {exc}")
            return False

        self._hwnd = 0
        self._visible = True
        self._launched_at = time.monotonic()
        self._last_target_rect = None
        return True

    def cycle_opacity(self) -> int:
        """Cycle translucent opacity (100% -> 88% -> 75%)."""
        self._opacity_index = (self._opacity_index + 1) % len(OPACITY_STEPS)
        pct = self.opacity_percent
        if self._hwnd and self._visible:
            set_window_opacity(self._hwnd, pct)
        self._log(f"[계산기] 오버레이 투명도: {pct}%")
        return pct

    def set_temporarily_hidden(self, hidden: bool) -> None:
        """Temporarily hide/restore the calculator when the game window is minimized."""
        if not self._visible or not self._hwnd:
            return
        set_window_visible(self._hwnd, not hidden)
        if not hidden:
            self._last_target_rect = None

    def close(self) -> None:
        """Terminate the WebView2 overlay child process cleanly."""
        self._visible = False
        self._last_target_rect = None
        if self._hwnd:
            close_window(self._hwnd)
            self._hwnd = 0
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass
        self._proc = None

    def sync_to_target(self, target_rect: tuple[int, int, int, int]) -> bool:
        """Dock the WebView2 overlay beside (windowed) or inside-right (maximized) target_rect."""
        if not self._visible:
            return False

        if not self._is_process_alive():
            self._hwnd = 0
            self._visible = False
            self._last_target_rect = None
            return False

        if not self._hwnd:
            found = find_window_by_title(CALC_WINDOW_TITLE)
            if found:
                self._hwnd = found
                set_window_opacity(self._hwnd, self.opacity_percent)
            else:
                if time.monotonic() - self._launched_at > 15.0:
                    self._visible = False
                    return False
                return True

        current_calc_rect = get_window_rect(self._hwnd, visible_frame=True)
        if current_calc_rect is None:
            # User clicked X on the WebView2 window
            self._hwnd = 0
            self._visible = False
            self._last_target_rect = None
            return False

        # Preserve manual width adjustments made by the user
        if self._last_target_rect == target_rect:
            if current_calc_rect[2] >= MIN_CALC_WIDTH:
                self._preferred_width = current_calc_rect[2]
            return True

        left, top, width, height = target_rect
        min_x, max_x = get_virtual_screen_bounds()
        calc_w = max(MIN_CALC_WIDTH, min(self._preferred_width, max(MIN_CALC_WIDTH, width - 80)))

        right_x = left + width + CALC_GAP_PX
        if right_x + calc_w <= max_x:
            # Windowed mode with room on the right: dock flush outside right edge
            calc_x = right_x
            calc_y = top
            calc_h = max(400, height)
        elif left - calc_w - CALC_GAP_PX >= min_x:
            # Room on the left: dock flush outside left edge
            calc_x = left - calc_w - CALC_GAP_PX
            calc_y = top
            calc_h = max(400, height)
        else:
            # Maximized / full-width game window: float cleanly over the right side
            calc_x = left + width - calc_w - 14
            calc_y = max(top + 42, 42)
            calc_h = max(400, height - 64)

        set_window_bounds_visible(
            self._hwnd,
            calc_x,
            calc_y,
            calc_w,
            calc_h,
            topmost=True,
        )
        set_window_opacity(self._hwnd, self.opacity_percent)
        self._last_target_rect = target_rect
        return True
