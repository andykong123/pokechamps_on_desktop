"""Collapsible real-time CLI log console widget."""

from __future__ import annotations

from datetime import datetime
from typing import Callable

import customtkinter as ctk


class LogConsole(ctk.CTkFrame):
    """Expandable/collapsible console displaying exact adb/scrcpy commands & logs."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        expanded: bool = False,
        on_toggle: Callable[[bool], None] | None = None,
    ) -> None:
        super().__init__(
            master,
            fg_color="#111827",
            corner_radius=12,
            border_width=1,
            border_color="#273449",
        )
        self._expanded = expanded
        self._on_toggle = on_toggle

        # Header bar
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=12, pady=(8, 8))

        self._toggle_btn = ctk.CTkButton(
            header,
            text=self._toggle_label(),
            command=self.toggle,
            fg_color="transparent",
            hover_color="#1E293B",
            text_color="#CBD5E1",
            anchor="w",
            font=ctk.CTkFont(family="Malgun Gothic", size=12, weight="bold"),
            height=28,
        )
        self._toggle_btn.pack(side="left", fill="x", expand=True)

        self._copy_btn = ctk.CTkButton(
            header,
            text="복사",
            width=56,
            height=26,
            fg_color="#1E293B",
            hover_color="#334155",
            text_color="#CBD5E1",
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            command=self.copy_logs,
        )
        self._copy_btn.pack(side="right", padx=(6, 0))

        self._clear_btn = ctk.CTkButton(
            header,
            text="지우기",
            width=60,
            height=26,
            fg_color="#1E293B",
            hover_color="#334155",
            text_color="#CBD5E1",
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            command=self.clear,
        )
        self._clear_btn.pack(side="right")

        # Console body
        self._body = ctk.CTkFrame(self, fg_color="transparent")
        self._textbox = ctk.CTkTextbox(
            self._body,
            height=170,
            fg_color="#090D16",
            text_color="#E2E8F0",
            border_width=1,
            border_color="#1E293B",
            corner_radius=8,
            font=ctk.CTkFont(family="Consolas", size=11),
            wrap="word",
        )
        self._textbox.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self._textbox.configure(state="disabled")

        if self._expanded:
            self._body.pack(fill="both", expand=True)

    @property
    def expanded(self) -> bool:
        return self._expanded

    def _toggle_label(self) -> str:
        arrow = "▼" if self._expanded else "▶"
        return f"{arrow}  실행 로그 콘솔 (CLI 명령어 및 표준 출력/에러)"

    def toggle(self) -> None:
        self._expanded = not self._expanded
        self._toggle_btn.configure(text=self._toggle_label())
        if self._expanded:
            self._body.pack(fill="both", expand=True)
        else:
            self._body.pack_forget()
        if self._on_toggle:
            self._on_toggle(self._expanded)

    def append_line(self, message: str) -> None:
        """Append a timestamped log line (must be called on the Tk main thread)."""
        ts = datetime.now().strftime("%H:%M:%S")
        formatted = f"[{ts}] {message}\n"
        self._textbox.configure(state="normal")
        self._textbox.insert("end", formatted)
        self._textbox.see("end")
        self._textbox.configure(state="disabled")

    def clear(self) -> None:
        self._textbox.configure(state="normal")
        self._textbox.delete("1.0", "end")
        self._textbox.configure(state="disabled")

    def copy_logs(self) -> None:
        content = self._textbox.get("1.0", "end-1c")
        if content:
            self.clipboard_clear()
            self.clipboard_append(content)
            self.append_line("[알림] 로그를 클립보드에 복사했습니다.")
