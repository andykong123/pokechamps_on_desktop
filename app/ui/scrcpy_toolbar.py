"""Floating mini toolbar that docks onto the running scrcpy game window."""

from __future__ import annotations

import threading
from typing import Callable

import customtkinter as ctk

from app.calc_overlay import DamageCalcOverlay
from app.config_manager import ConfigManager
from app.ocr_scanner import scan_battle_pokemon_names
from app.ui.roi_selector import RoiSelectorOverlay
from app.win32_helper import (
    find_window_by_title,
    get_foreground_hwnd,
    get_root_hwnd,
    get_window_rect,
    move_window_physical,
    send_scrcpy_screen_toggle,
)

TOOLBAR_WIDTH = 556
TOOLBAR_HEIGHT = 32
SYNC_INTERVAL_MS = 80


class ScrcpyToolbar(ctk.CTkToplevel):
    """Compact toolbar docked to scrcpy with Screen Off/On, OCR Scan, ROI, Calc & Opacity."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        window_title: str,
        config_mgr: ConfigManager,
        always_on_top: bool = False,
        auto_open_calc: bool = True,
        on_log: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(master)
        self._window_title = window_title
        self._config_mgr = config_mgr
        self._always_on_top = always_on_top
        self._auto_open_calc = auto_open_calc
        self._auto_calc_triggered = False
        self._on_log = on_log
        self._target_hwnd: int = 0
        self._last_target_rect: tuple[int, int, int, int] | None = None
        self._closed = False
        self._visible = False
        self._scan_in_flight = False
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
            text="화면 끄기",
            width=74,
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
            text="화면 켜기",
            width=74,
            height=24,
            corner_radius=6,
            fg_color="#1D4ED8",
            hover_color="#1E40AF",
            text_color="#FFFFFF",
            font=btn_font,
            command=lambda: self._trigger_screen_toggle(turn_on=True),
        )
        self._on_btn.pack(side="left", padx=(0, 3), pady=3)

        self._ocr_btn = ctk.CTkButton(
            container,
            text="OCR 스캔",
            width=78,
            height=24,
            corner_radius=6,
            fg_color="#D97706",
            hover_color="#B45309",
            text_color="#FFFFFF",
            font=btn_font,
            command=self._trigger_ocr_scan,
        )
        self._ocr_btn.pack(side="left", padx=(0, 3), pady=3)

        self._roi_btn = ctk.CTkButton(
            container,
            text="구역 지정",
            width=74,
            height=24,
            corner_radius=6,
            fg_color="#334155",
            hover_color="#475569",
            text_color="#E2E8F0",
            font=btn_font,
            command=self._open_roi_selector,
        )
        self._roi_btn.pack(side="left", padx=(0, 3), pady=3)

        self._calc_btn = ctk.CTkButton(
            container,
            text="데미지 계산기",
            width=96,
            height=24,
            corner_radius=6,
            fg_color="#0F766E",
            hover_color="#115E59",
            text_color="#FFFFFF",
            font=btn_font,
            command=self._toggle_calculator,
        )
        self._calc_btn.pack(side="left", padx=(0, 3), pady=3)

        self._opacity_btn = ctk.CTkButton(
            container,
            text=f"투명 {self._calc_overlay.opacity_percent}%",
            width=76,
            height=24,
            corner_radius=6,
            fg_color="#1E293B",
            hover_color="#334155",
            text_color="#CBD5E1",
            font=btn_font,
            command=self._cycle_calc_opacity,
        )
        self._opacity_btn.pack(side="right", padx=(0, 4), pady=3)

        self.after(200, self._sync_loop)

    def _update_calc_button_style(self) -> None:
        if self._calc_overlay.is_visible:
            self._calc_btn.configure(
                text="계산기 숨김",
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
        self._calc_overlay.toggle()
        self._update_calc_button_style()

    def _cycle_calc_opacity(self) -> None:
        pct = self._calc_overlay.cycle_opacity()
        self._opacity_btn.configure(text=f"투명 {pct}%")

    def _open_roi_selector(self) -> None:
        rect = self._last_target_rect
        if rect is None:
            if self._on_log:
                self._on_log("[안내] 포켓몬 챔피언스 창이 표시된 상태에서 구역을 지정하세요.")
            return
        opp_roi, plr_roi = self._config_mgr.get_ocr_rois()

        def _on_saved(new_opp: list[float], new_plr: list[float]) -> None:
            self._config_mgr.save_ocr_rois(new_opp, new_plr)
            if self._on_log:
                self._on_log("[설정] OCR 스캔 구역을 config.json에 저장했습니다.")

        RoiSelectorOverlay(
            self,
            target_rect=rect,
            opponent_roi=opp_roi,
            player_roi=plr_roi,
            on_save=_on_saved,
        )

    def _trigger_ocr_scan(self) -> None:
        if self._scan_in_flight:
            return
        rect = self._last_target_rect
        if rect is None:
            if self._on_log:
                self._on_log("[안내] 스캔할 포켓몬 챔피언스 창을 찾을 수 없습니다.")
            return

        self._scan_in_flight = True
        self._ocr_btn.configure(state="disabled", text="스캔 중...")
        opp_roi, plr_roi = self._config_mgr.get_ocr_rois()

        def _worker() -> None:
            try:
                opp_name, plr_name = scan_battle_pokemon_names(
                    rect, opponent_roi=opp_roi, player_roi=plr_roi
                )
                if self._on_log:
                    self._on_log(
                        f"[OCR 인식] 상대(방어측): '{opp_name or '-'}' / 내 포켓몬(공격측): '{plr_name or '-'}'"
                    )
                if opp_name or plr_name:
                    self._calc_overlay.apply_scanned_pokemon(
                        attacker=plr_name, defender=opp_name
                    )
                elif self._on_log:
                    self._on_log(
                        "[OCR] 텍스트를 찾지 못했습니다. [구역 지정]으로 이름 위치를 맞춰보세요."
                    )
            finally:
                self._scan_in_flight = False
                if not self._closed:
                    self.after(
                        0,
                        lambda: self._ocr_btn.configure(
                            state="normal", text="OCR 스캔"
                        ),
                    )

        threading.Thread(target=_worker, daemon=True).start()

    def _sync_loop(self) -> None:
        if self._closed:
            return

        hwnd = find_window_by_title(self._window_title)
        self._target_hwnd = hwnd
        rect = get_window_rect(hwnd) if hwnd else None
        self._last_target_rect = rect

        if rect is None:
            if self._visible:
                self.withdraw()
                self._visible = False
                self._calc_overlay.set_temporarily_hidden(True)
        else:
            if not self._visible:
                self.deiconify()
                self.update_idletasks()
                self._visible = True
                self._calc_overlay.set_temporarily_hidden(False)

            if self._auto_open_calc and not self._auto_calc_triggered:
                self._auto_calc_triggered = True
                self._toggle_calculator()

            self_hwnd = get_root_hwnd(self.winfo_id())
            tb_rect = get_window_rect(self_hwnd, visible_frame=False)
            tb_w = tb_rect[2] if tb_rect else self.winfo_width()
            tb_h = tb_rect[3] if tb_rect else self.winfo_height()

            left, top, width, _height = rect
            if top >= tb_h + 6:
                x = left + max(0, width - tb_w)
                y = top - tb_h - 4
            else:
                controls_margin = max(145, int(tb_h * 4.5))
                x = left + max(8, width - tb_w - controls_margin)
                y = max(0, top + 2)

            if self._last_pos != (x, y):
                move_window_physical(self_hwnd, x, y)
                self._last_pos = (x, y)

            fg = get_foreground_hwnd()
            calc_hwnd = self._calc_overlay.hwnd
            group_active = fg in (hwnd, self_hwnd, calc_hwnd)
            should_topmost = self._always_on_top or group_active
            self.attributes("-topmost", should_topmost)

            if self._calc_overlay.is_visible:
                still_open = self._calc_overlay.sync_to_target(
                    rect, topmost=should_topmost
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
