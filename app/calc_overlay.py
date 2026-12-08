"""Docked side-overlay controller for https://damage-calc.com/ via Edge/Chrome app mode."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from app.paths import get_app_dir
from app.win32_helper import (
    close_window,
    find_visible_window_by_title_keywords,
    get_virtual_screen_bounds,
    get_window_rect,
    list_visible_window_hwnds,
    set_window_bounds_visible,
)

CALC_URL = "https://damage-calc.com/"
DEFAULT_CALC_WIDTH = 520
MIN_CALC_WIDTH = 360
CALC_GAP_PX = 4
_CALC_TITLE_KEYWORDS = ("damage-calc", "damage calc", "damage calculator", "calc", "edge", "chrome")


def find_app_mode_browser() -> Path | None:
    """Locate Microsoft Edge or Google Chrome on Windows for frameless --app mode."""
    candidates = [
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if path.exists():
            return path
    for name in ("msedge", "chrome"):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


class DamageCalcOverlay:
    """Manages an Edge/Chrome --app window docked next to the scrcpy game window."""

    def __init__(self, on_log: Callable[[str], None] | None = None) -> None:
        self._on_log = on_log
        self._proc: subprocess.Popen[bytes] | None = None
        self._hwnd: int = 0
        self._active = False
        self._launched_at: float = 0.0
        self._last_target_rect: tuple[int, int, int, int] | None = None
        self._preferred_width: int = DEFAULT_CALC_WIDTH
        self._excluded_hwnds: set[int] = set()

    @property
    def is_active(self) -> bool:
        return self._active

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def open(self, *, exclude_hwnds: set[int] | None = None) -> bool:
        """Launch https://damage-calc.com/ in a dedicated app-mode browser window."""
        if self._active:
            return True

        browser = find_app_mode_browser()
        if browser is None:
            self._log("[오류] Microsoft Edge 또는 Chrome을 찾을 수 없습니다.")
            return False

        profile_dir = get_app_dir() / ".calc_profile"
        profile_dir.mkdir(parents=True, exist_ok=True)

        cmd = [
            str(browser),
            f"--app={CALC_URL}",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            f"--window-size={self._preferred_width},760",
        ]
        self._log(f"[계산기] 데미지 계산기 오버레이 실행 ({browser.name})")

        # Snapshot every currently visible window so we only ever attach to the newly spawned one
        self._excluded_hwnds = list_visible_window_hwnds()
        if exclude_hwnds:
            self._excluded_hwnds.update(exclude_hwnds)

        try:
            creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError as exc:
            self._log(f"[오류] 계산기 창 실행 실패: {exc}")
            return False

        self._hwnd = 0
        self._active = True
        self._launched_at = time.monotonic()
        self._last_target_rect = None
        return True

    def close(self) -> None:
        """Close the docked calculator window cleanly."""
        self._active = False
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

    def sync_to_target(
        self,
        target_rect: tuple[int, int, int, int],
        *,
        exclude_hwnds: set[int] | None = None,
        topmost: bool | None = None,
    ) -> bool:
        """Keep the calculator docked flush beside target_rect. Returns False if user closed it."""
        if not self._active:
            return False

        if exclude_hwnds:
            self._excluded_hwnds.update(exclude_hwnds)

        if not self._hwnd:
            found = find_visible_window_by_title_keywords(
                _CALC_TITLE_KEYWORDS,
                exclude_hwnds=self._excluded_hwnds,
            )
            if found:
                self._hwnd = found
            else:
                # Give browser up to 12 seconds to finish creating its window
                if time.monotonic() - self._launched_at > 12.0:
                    self._active = False
                    return False
                return True

        current_calc_rect = get_window_rect(self._hwnd, visible_frame=True)
        if current_calc_rect is None:
            # Window was closed by the user
            self._hwnd = 0
            self._active = False
            self._last_target_rect = None
            self._log("[계산기] 데미지 계산기 창이 닫혔습니다.")
            return False

        # Preserve manual width adjustments made by the user
        if self._last_target_rect == target_rect:
            if current_calc_rect[2] >= MIN_CALC_WIDTH:
                self._preferred_width = current_calc_rect[2]
            return True

        left, top, width, height = target_rect
        min_x, max_x = get_virtual_screen_bounds()
        calc_w = max(MIN_CALC_WIDTH, self._preferred_width)
        calc_h = max(360, height)

        right_x = left + width + CALC_GAP_PX
        if right_x + calc_w <= max_x:
            calc_x = right_x
        else:
            left_x = left - calc_w - CALC_GAP_PX
            calc_x = left_x if left_x >= min_x else max(min_x, max_x - calc_w)

        set_window_bounds_visible(
            self._hwnd,
            calc_x,
            top,
            calc_w,
            calc_h,
            topmost=topmost,
        )
        self._last_target_rect = target_rect
        return True
