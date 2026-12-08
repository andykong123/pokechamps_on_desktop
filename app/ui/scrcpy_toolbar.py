"""Floating mini toolbar that docks onto the running scrcpy game window."""

from __future__ import annotations

import threading
from typing import Callable

import customtkinter as ctk

from app.calc_overlay import DamageCalcOverlay
from app.win32_helper import (
    find_window_by_title,
    get_foreground_hwnd,
    get_window_rect,
    move_window_physical,
    send_scrcpy_screen_toggle,
)

TOOLBAR_WIDTH = 330
TOOLBAR_HEIGHT = 32
SYNC_INTERVAL_MS = 80


class ScrcpyToolbar(ctk.CTkToplevel):
    """Compact Screen Off / Screen On / Damage Calc pill docked to the scrcpy window."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        window_title: str,
        always_on_top: bool = False,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(master)
        self._window_title = window_title
        self._always_on_top = always_on_top
        self._on_log = on_log
        self._target_hwnd: int = 0
        self._closed = False
        self._visible = False
        self._last_pos: tuple[int, int] | None = None
        self._calc_overlay = DamageCalcOverlay(on_log=on_log)

        self.overrideredirect(True)
        self.configure(fg_color="#0F172A")
        self.geometry(f"{TOOLBAR_WIDTH}x{TOOLBAR_HEIGHT}+0+0")
        self.withdraw()

        container = ctk.CTkFrame(
            self,
            fg_color="#0F172A",
            border_width=1,
            border_color="#334155",
            corner_radius=8,
        )
        container.pack(fill="both", expand=True)

        btn_font = ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold")

        self._off_btn = ctk.CTkButton(
            container,
            text="폰 화면 끄기",
            width=96,
            height=24,
            corner_radius=6,
            fg_color="#1E293B",
            hover_color="#334155",
            text_color="#F8FAFC",
            font=btn_font,
            command=lambda: self._trigger_screen_toggle(turn_on=False),
        )
        self._off_btn.pack(side="left", padx=(4, 3), pady=3)

        self._on_btn = ctk.CTkButton(
            container,
            text="폰 화면 켜기",
            width=96,
            height=24,
            corner_radius=6,
            fg_color="#1D4ED8",
            hover_color="#1E40AF",
            text_color="#FFFFFF",
            font=btn_font,
            command=lambda: self._trigger_screen_toggle(turn_on=True),
        )
        self._on_btn.pack(side="left", padx=(0, 3), pady=3)

        self._calc_btn = ctk.CTkButton(
            container,
            text="데미지 계산기",
            width=114,
            height=24,
            corner_radius=6,
            fg_color="#0F766E",
            hover_color="#115E59",
            text_color="#FFFFFF",
            font=btn_font,
            command=self._toggle_calculator,
        )
        self._calc_btn.pack(side="right", padx=(0, 4), pady=3)

        self.after(200, self._sync_loop)

    def _update_calc_button_style(self) -> None:
        if self._calc_overlay.is_active:
            self._calc_btn.configure(
                text="계산기 닫기",
                fg_color="#7C3AED",
                hover_color="#6D28D9",
            )
        else:
            self._calc_btn.configure(
                text="데미지 계산기",
                fg_color="#0F766E",
                hover_color="#115E59",
            )

    def _toggle_calculator(self) -> None:
        if self._calc_overlay.is_active:
            self._calc_overlay.close()
        else:
            exclude = {self.winfo_id()}
            if self._target_hwnd:
                exclude.add(self._target_hwnd)
            self._calc_overlay.open(exclude_hwnds=exclude)
        self._update_calc_button_style()

    def _sync_loop(self) -> None:
        if self._closed:
            return

        hwnd = find_window_by_title(self._window_title)
        self._target_hwnd = hwnd
        rect = get_window_rect(hwnd) if hwnd else None

        if rect is None:
            if self._visible:
                self.withdraw()
                self._visible = False
        else:
            if not self._visible:
                self.deiconify()
                self.update_idletasks()
                self._visible = True

            self_hwnd = self.winfo_id()
            tb_rect = get_window_rect(self_hwnd, visible_frame=False)
            tb_w = tb_rect[2] if tb_rect else self.winfo_width()
            tb_h = tb_rect[3] if tb_rect else self.winfo_height()

            left, top, width, _height = rect
            if top >= tb_h + 6:
                x = left + max(0, width - tb_w)
                y = top - tb_h - 4
            else:
                controls_margin = max(140, int(tb_h * 4.5))
                x = left + max(8, width - tb_w - controls_margin)
                y = max(0, top + 2)

            if self._last_pos != (x, y):
                move_window_physical(self_hwnd, x, y)
                self._last_pos = (x, y)

            fg = get_foreground_hwnd()
            should_topmost = self._always_on_top or fg in (hwnd, self_hwnd)
            self.attributes("-topmost", should_topmost)

            if self._calc_overlay.is_active:
                still_open = self._calc_overlay.sync_to_target(
                    rect,
                    exclude_hwnds={hwnd, self_hwnd},
                    topmost=True if self._always_on_top else None,
                )
                if not still_open:
                    self._update_calc_button_style()

        self.after(SYNC_INTERVAL_MS, self._sync_loop)

    def _trigger_screen_toggle(self, *, turn_on: bool) -> None:
        hwnd = self._target_hwnd or find_window_by_title(self._window_title)
        if not hwnd:
            if self._on_log:
                self._on_log("[안내] 포켓몬 챔피언스(scrcpy) 창을 찾을 수 없습니다.")
            return

        action_label = "폰 화면 켜기 (Alt+Shift+O)" if turn_on else "폰 화면 끄기 (Alt+O)"

        def _worker() -> None:
            ok = send_scrcpy_screen_toggle(hwnd, turn_on=turn_on)
            if self._on_log:
                if ok:
                    self._on_log(f"[툴바] {action_label} 전송됨")
                else:
                    self._on_log(f"[오류] {action_label} 전송 실패")

        threading.Thread(target=_worker, daemon=True).start()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._calc_overlay.close()
        try:
            self.destroy()
        except Exception:
            pass
