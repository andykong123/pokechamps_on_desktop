"""Translucent drag-to-select ROI editor overlaid on the scrcpy game window."""

from __future__ import annotations

import tkinter as tk
from typing import Callable

import customtkinter as ctk

from app.ocr_scanner import DEFAULT_OPPONENT_ROI, DEFAULT_PLAYER_ROI
from app.win32_helper import get_root_hwnd, move_window_physical


class RoiSelectorOverlay(ctk.CTkToplevel):
    """Lets the user visually drag opponent/player OCR boxes over the live game window."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        target_rect: tuple[int, int, int, int],
        opponent_roi: list[float],
        player_roi: list[float],
        on_save: Callable[[list[float], list[float]], None],
    ) -> None:
        super().__init__(master)
        self._target_rect = target_rect
        self._opp_roi = list(opponent_roi)
        self._plr_roi = list(player_roi)
        self._on_save = on_save
        self._active_target = "opponent"  # "opponent" or "player"
        self._drag_start: tuple[int, int] | None = None

        left, top, width, height = target_rect
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.attributes("-alpha", 0.55)
        self.configure(fg_color="#000000")
        self.geometry(f"{width}x{height}+{left}+{top}")
        self.update_idletasks()
        move_window_physical(get_root_hwnd(self.winfo_id()), left, top)

        # Control bar at top
        bar = ctk.CTkFrame(self, fg_color="#0F172A", corner_radius=0, height=40)
        bar.pack(fill="x", side="top")

        font = ctk.CTkFont(family="Malgun Gothic", size=12, weight="bold")

        self._opp_mode_btn = ctk.CTkButton(
            bar,
            text="상대 포켓몬 구역 (빨강)",
            width=165,
            height=28,
            fg_color="#DC2626",
            hover_color="#B91C1C",
            font=font,
            command=lambda: self._set_mode("opponent"),
        )
        self._opp_mode_btn.pack(side="left", padx=(10, 6), pady=6)

        self._plr_mode_btn = ctk.CTkButton(
            bar,
            text="내 포켓몬 구역 (파랑)",
            width=155,
            height=28,
            fg_color="#1E293B",
            hover_color="#2563EB",
            font=font,
            command=lambda: self._set_mode("player"),
        )
        self._plr_mode_btn.pack(side="left", padx=(0, 10), pady=6)

        ctk.CTkLabel(
            bar,
            text="게임 화면 위에서 마우스로 드래그해 이름 구역을 지정하세요",
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            text_color="#E2E8F0",
        ).pack(side="left", padx=6)

        ctk.CTkButton(
            bar,
            text="취소",
            width=60,
            height=28,
            fg_color="#334155",
            hover_color="#475569",
            font=font,
            command=self.destroy,
        ).pack(side="right", padx=(4, 10), pady=6)

        ctk.CTkButton(
            bar,
            text="기본값",
            width=68,
            height=28,
            fg_color="#334155",
            hover_color="#475569",
            font=font,
            command=self._reset_defaults,
        ).pack(side="right", padx=4, pady=6)

        ctk.CTkButton(
            bar,
            text="저장 & 닫기",
            width=96,
            height=28,
            fg_color="#059669",
            hover_color="#047857",
            font=font,
            command=self._save_and_close,
        ).pack(side="right", padx=4, pady=6)

        self._canvas = tk.Canvas(
            self,
            bg="#000000",
            highlightthickness=0,
            cursor="crosshair",
        )
        self._canvas.pack(fill="both", expand=True)
        self._canvas.bind("<ButtonPress-1>", self._on_press)
        self._canvas.bind("<B1-Motion>", self._on_drag)
        self._canvas.bind("<ButtonRelease-1>", self._on_release)
        self._canvas.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(60, self._redraw)

    def _set_mode(self, mode: str) -> None:
        self._active_target = mode
        if mode == "opponent":
            self._opp_mode_btn.configure(fg_color="#DC2626")
            self._plr_mode_btn.configure(fg_color="#1E293B")
        else:
            self._opp_mode_btn.configure(fg_color="#1E293B")
            self._plr_mode_btn.configure(fg_color="#2563EB")

    def _reset_defaults(self) -> None:
        self._opp_roi = list(DEFAULT_OPPONENT_ROI)
        self._plr_roi = list(DEFAULT_PLAYER_ROI)
        self._redraw()

    def _canvas_to_window_ratio(self, cx: int, cy: int) -> tuple[float, float]:
        cw = max(1, self._canvas.winfo_width())
        ch = max(1, self._canvas.winfo_height())
        # Offset y by top bar height (40px) relative to full window height
        total_h = ch + 40
        rx = max(0.0, min(1.0, cx / cw))
        ry = max(0.0, min(1.0, (cy + 40) / total_h))
        return (rx, ry)

    def _window_ratio_to_canvas(self, rx: float, ry: float) -> tuple[int, int]:
        cw = max(1, self._canvas.winfo_width())
        ch = max(1, self._canvas.winfo_height())
        total_h = ch + 40
        cx = int(round(rx * cw))
        cy = int(round(ry * total_h)) - 40
        return (cx, cy)

    def _on_press(self, event: tk.Event) -> None:
        self._drag_start = (event.x, event.y)

    def _on_drag(self, event: tk.Event) -> None:
        if self._drag_start is None:
            return
        x0, y0 = self._drag_start
        rx1, ry1 = self._canvas_to_window_ratio(min(x0, event.x), min(y0, event.y))
        rx2, ry2 = self._canvas_to_window_ratio(max(x0, event.x), max(y0, event.y))
        if self._active_target == "opponent":
            self._opp_roi = [rx1, ry1, rx2, ry2]
        else:
            self._plr_roi = [rx1, ry1, rx2, ry2]
        self._redraw()

    def _on_release(self, event: tk.Event) -> None:
        self._on_drag(event)
        self._drag_start = None

    def _redraw(self) -> None:
        self._canvas.delete("all")
        self._draw_box(self._opp_roi, "#EF4444", "상대 포켓몬 (방어측)")
        self._draw_box(self._plr_roi, "#38BDF8", "내 포켓몬 (공격측)")

    def _draw_box(self, roi: list[float], color: str, label: str) -> None:
        x1, y1 = self._window_ratio_to_canvas(roi[0], roi[1])
        x2, y2 = self._window_ratio_to_canvas(roi[2], roi[3])
        self._canvas.create_rectangle(x1, y1, x2, y2, outline=color, width=3)
        self._canvas.create_text(
            x1 + 4,
            max(12, y1 - 12),
            text=label,
            fill=color,
            anchor="w",
            font=("Malgun Gothic", 11, "bold"),
        )

    def _save_and_close(self) -> None:
        self._on_save(list(self._opp_roi), list(self._plr_roi))
        self.destroy()
