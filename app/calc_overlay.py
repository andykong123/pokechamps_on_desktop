"""Embedded frameless WebView2 side panel for https://damage-calc.com/."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import ImageGrab

from app.paths import get_app_dir
from app.win32_helper import (
    click_and_paste_in_window,
    click_relative_in_window,
    close_window,
    find_window_by_title,
    get_virtual_screen_bounds,
    get_window_rect,
    make_tool_window,
    set_window_bounds_visible,
    set_window_opacity,
    set_window_visible,
)

CALC_URL = "https://damage-calc.com/"
CALC_WINDOW_TITLE = "Pokemon Champions Damage Calc"
DEFAULT_CALC_WIDTH = 470
MIN_CALC_WIDTH = 360
CALC_GAP_PX = 0
OPACITY_STEPS = (100, 90, 78)

# Compact mode (간단 모드) relative (x, y) click targets
ATTACKER_SLOT_REL = (0.28, 0.145)
DEFENDER_SLOT_REL = (0.28, 0.450)

# Expanded mode (확장 모드) relative (x, y) tab & slot targets
EXPANDED_ATTACKER_TAB_REL = (0.13, 0.095)
EXPANDED_DEFENDER_TAB_REL = (0.38, 0.095)
EXPANDED_DAMAGE_TAB_REL = (0.63, 0.095)
EXPANDED_POKEMON_SLOT_REL = (0.45, 0.196)


def is_calc_expanded_mode(calc_hwnd: int) -> bool:
    """Auto-detect whether damage-calc.com is in Expanded (4-tab) vs Compact mode."""
    rect = get_window_rect(calc_hwnd, visible_frame=False)
    if rect is None:
        return False
    left, top, width, height = rect
    # In Compact mode, the crimson '공격측' header sits at y=0.078..0.118 on the left side.
    # In Expanded mode, that band is the neutral gray/black 4-tab bar ('공격측 | 방어측 | 대미지 | 스피드').
    x1 = left + int(width * 0.02)
    y1 = top + int(height * 0.078)
    x2 = left + int(width * 0.28)
    y2 = top + int(height * 0.118)
    if x2 <= x1 + 4 or y2 <= y1 + 4:
        return False
    try:
        strip = np.array(
            ImageGrab.grab(bbox=(x1, y1, x2, y2), all_screens=True).convert("RGB")
        )
        red_pixels = (strip[:, :, 0] > 165) & (strip[:, :, 1] < 105) & (strip[:, :, 2] < 105)
        is_compact = int(red_pixels.sum()) >= 6
        return not is_compact
    except Exception:
        return False


def fill_calc_pokemon(
    calc_hwnd: int,
    *,
    attacker: str = "",
    defender: str = "",
    go_to_damage_tab: bool = True,
) -> str:
    """Enter attacker/defender into damage-calc.com in either Compact or Expanded mode."""
    if not calc_hwnd:
        return "none"
    expanded = is_calc_expanded_mode(calc_hwnd)
    if expanded:
        if attacker:
            click_relative_in_window(calc_hwnd, *EXPANDED_ATTACKER_TAB_REL)
            time.sleep(0.22)
            click_and_paste_in_window(calc_hwnd, *EXPANDED_POKEMON_SLOT_REL, attacker)
        if defender:
            click_relative_in_window(calc_hwnd, *EXPANDED_DEFENDER_TAB_REL)
            time.sleep(0.22)
            click_and_paste_in_window(calc_hwnd, *EXPANDED_POKEMON_SLOT_REL, defender)
        if go_to_damage_tab and (attacker or defender):
            click_relative_in_window(calc_hwnd, *EXPANDED_DAMAGE_TAB_REL)
        return "expanded"

    if defender:
        click_and_paste_in_window(calc_hwnd, *DEFENDER_SLOT_REL, defender)
    if attacker:
        click_and_paste_in_window(calc_hwnd, *ATTACKER_SLOT_REL, attacker)
    return "compact"


def run_calc_overlay_process() -> None:
    """Entry point for the child frameless WebView2 process (`--calc-overlay`)."""
    import webview

    storage_dir = get_app_dir() / ".calc_webview2"
    storage_dir.mkdir(parents=True, exist_ok=True)

    webview.create_window(
        CALC_WINDOW_TITLE,
        CALC_URL,
        width=DEFAULT_CALC_WIDTH,
        height=760,
        min_size=(MIN_CALC_WIDTH, 400),
        on_top=False,
        frameless=True,
        easy_drag=False,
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
    """Manages a frameless WebView2 panel flush-docked to the scrcpy game window."""

    def __init__(self, on_log: Callable[[str], None] | None = None) -> None:
        self._on_log = on_log
        self._proc: subprocess.Popen[bytes] | None = None
        self._hwnd: int = 0
        self._visible: bool = False
        self._launched_at: float = 0.0
        self._last_target_rect: tuple[int, int, int, int] | None = None
        self._last_topmost: bool | None = None
        self._preferred_width: int = DEFAULT_CALC_WIDTH
        self._opacity_index: int = 0  # Default 100% solid seamless side panel

    @property
    def is_visible(self) -> bool:
        return self._visible

    @property
    def hwnd(self) -> int:
        return self._hwnd

    @property
    def opacity_percent(self) -> int:
        return OPACITY_STEPS[self._opacity_index]

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def _is_process_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def toggle(self) -> bool:
        """Toggle panel visibility. Spawns WebView2 on first open; hides/shows instantly after."""
        if self._visible:
            self._visible = False
            if self._hwnd:
                set_window_visible(self._hwnd, False)
            self._log("[계산기] 패널 숨김 (상태 유지됨)")
            return False

        if self._is_process_alive() and self._hwnd:
            self._visible = True
            self._last_target_rect = None
            set_window_visible(self._hwnd, True)
            set_window_opacity(self._hwnd, self.opacity_percent)
            self._log("[계산기] 패널 다시 표시")
            return True

        return self._spawn()

    def _spawn(self) -> bool:
        cmd = _build_overlay_launch_cmd()
        self._log("[계산기] 일체형 WebView2 계산기 패널 실행 (https://damage-calc.com/)")
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
        except OSError as exc:
            self._log(f"[오류] WebView2 패널 실행 실패: {exc}")
            return False

        self._hwnd = 0
        self._visible = True
        self._launched_at = time.monotonic()
        self._last_target_rect = None
        self._last_topmost = None
        return True

    def cycle_opacity(self) -> int:
        """Cycle opacity (100% -> 90% -> 78%)."""
        self._opacity_index = (self._opacity_index + 1) % len(OPACITY_STEPS)
        pct = self.opacity_percent
        if self._hwnd and self._visible:
            set_window_opacity(self._hwnd, pct)
        self._log(f"[계산기] 패널 투명도: {pct}%")
        return pct

    def apply_scanned_pokemon(
        self, *, attacker: str = "", defender: str = ""
    ) -> None:
        """Automate entering OCR-recognized Korean Pokémon names into damage-calc.com."""
        if not self._hwnd or not self._visible:
            self._log("[OCR] 계산기 패널이 열려 있지 않아 자동 반영을 건너뜁니다.")
            return

        if attacker:
            ok = click_and_paste_in_window(
                self._hwnd, ATTACKER_SLOT_REL[0], ATTACKER_SLOT_REL[1], attacker
            )
            self._log(
                f"[OCR→계산기] 공격측({attacker}) 반영 {'성공' if ok else '실패'}"
            )
        if defender:
            ok = click_and_paste_in_window(
                self._hwnd, DEFENDER_SLOT_REL[0], DEFENDER_SLOT_REL[1], defender
            )
            self._log(
                f"[OCR→계산기] 방어측({defender}) 반영 {'성공' if ok else '실패'}"
            )

    def set_temporarily_hidden(self, hidden: bool) -> None:
        """Temporarily hide/restore the calculator when the game window is minimized."""
        if not self._visible or not self._hwnd:
            return
        set_window_visible(self._hwnd, not hidden)
        if not hidden:
            self._last_target_rect = None

    def close(self) -> None:
        """Terminate the WebView2 panel child process cleanly."""
        self._visible = False
        self._last_target_rect = None
        self._last_topmost = None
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
        topmost: bool = False,
    ) -> bool:
        """Dock flush (0px gap) beside target_rect or float inside-right when maximized."""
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
                make_tool_window(self._hwnd)
                set_window_opacity(self._hwnd, self.opacity_percent)
            else:
                if time.monotonic() - self._launched_at > 15.0:
                    self._visible = False
                    return False
                return True

        current_calc_rect = get_window_rect(self._hwnd, visible_frame=True)
        if current_calc_rect is None:
            self._hwnd = 0
            self._visible = False
            self._last_target_rect = None
            return False

        # Preserve manual width adjustments made by the user
        if self._last_target_rect == target_rect and self._last_topmost == topmost:
            if current_calc_rect[2] >= MIN_CALC_WIDTH:
                self._preferred_width = current_calc_rect[2]
            return True

        left, top, width, height = target_rect
        min_x, max_x = get_virtual_screen_bounds()
        calc_w = max(
            MIN_CALC_WIDTH, min(self._preferred_width, max(MIN_CALC_WIDTH, width - 80))
        )

        right_x = left + width + CALC_GAP_PX
        if right_x + calc_w <= max_x:
            # Flush with exact right edge of game window (0px gap, same top & height)
            calc_x = right_x
            calc_y = top
            calc_h = max(400, height)
        elif left - calc_w - CALC_GAP_PX >= min_x:
            # Flush with exact left edge of game window
            calc_x = left - calc_w - CALC_GAP_PX
            calc_y = top
            calc_h = max(400, height)
        else:
            # Maximized / full-width game window: dock flush inside right edge below title bar
            calc_x = left + width - calc_w
            calc_y = max(top + 36, 36)
            calc_h = max(400, height - 40)

        set_window_bounds_visible(
            self._hwnd,
            calc_x,
            calc_y,
            calc_w,
            calc_h,
            topmost=topmost,
        )
        set_window_opacity(self._hwnd, self.opacity_percent)
        self._last_target_rect = target_rect
        self._last_topmost = topmost
        return True
