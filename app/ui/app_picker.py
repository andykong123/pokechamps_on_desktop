"""Searchable modal dialog for picking an installed Android app package."""

from __future__ import annotations

from typing import Callable

import customtkinter as ctk

from app.device_manager import InstalledApp


class AppPickerDialog(ctk.CTkToplevel):
    """Modal window listing installed Android apps with live search filtering."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        apps: list[InstalledApp],
        on_select: Callable[[InstalledApp], None],
    ) -> None:
        super().__init__(master)
        self._all_apps = apps
        self._on_select = on_select

        self.title("실행할 앱 선택 (포켓몬 챔피언스)")
        self.geometry("540x480")
        self.minsize(460, 380)
        self.configure(fg_color="#0B1120")
        self.transient(master)
        self.grab_set()

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=16, pady=(14, 8))

        ctk.CTkLabel(
            header,
            text="가상 디스플레이에서 바로 실행할 앱을 선택하세요",
            font=ctk.CTkFont(family="Malgun Gothic", size=13, weight="bold"),
            text_color="#F8FAFC",
            anchor="w",
        ).pack(fill="x")

        self._search_var = ctk.StringVar()
        self._search_var.trace_add("write", lambda *_: self._render_list())

        search_entry = ctk.CTkEntry(
            self,
            textvariable=self._search_var,
            placeholder_text="앱 이름 또는 패키지명 검색 (예: 포켓몬, pokemon, champions)",
            fg_color="#131C31",
            border_color="#24324B",
            text_color="#F8FAFC",
            font=ctk.CTkFont(family="Malgun Gothic", size=12),
            height=34,
        )
        search_entry.pack(fill="x", padx=16, pady=(0, 8))

        self._count_label = ctk.CTkLabel(
            self,
            text="",
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            text_color="#94A3B8",
            anchor="w",
        )
        self._count_label.pack(fill="x", padx=18, pady=(0, 6))

        self._list_frame = ctk.CTkScrollableFrame(
            self,
            fg_color="#111827",
            border_width=1,
            border_color="#24324B",
            corner_radius=10,
        )
        self._list_frame.pack(fill="both", expand=True, padx=16, pady=(0, 14))

        self._render_list()
        search_entry.focus_set()

    def _render_list(self) -> None:
        for widget in self._list_frame.winfo_children():
            widget.destroy()

        query = self._search_var.get().strip().lower()
        if query:
            filtered = [
                app
                for app in self._all_apps
                if query in app.name.lower() or query in app.package.lower()
            ]
        else:
            filtered = self._all_apps

        # Cap rendered buttons for smooth scrolling while keeping search instant
        max_render = 120
        shown = filtered[:max_render]
        extra_note = (
            f" (상위 {max_render}개 표시 — 검색어로 좁혀주세요)"
            if len(filtered) > max_render
            else ""
        )
        self._count_label.configure(text=f"총 {len(filtered)}개 앱{extra_note}")

        if not shown:
            ctk.CTkLabel(
                self._list_frame,
                text="일치하는 앱이 없습니다.",
                font=ctk.CTkFont(family="Malgun Gothic", size=12),
                text_color="#94A3B8",
            ).pack(pady=24)
            return

        for app in shown:
            btn = ctk.CTkButton(
                self._list_frame,
                text=app.display_label,
                anchor="w",
                height=34,
                fg_color="#1E293B",
                hover_color="#2563EB",
                text_color="#F8FAFC",
                font=ctk.CTkFont(family="Malgun Gothic", size=12),
                command=lambda selected=app: self._choose(selected),
            )
            btn.pack(fill="x", padx=6, pady=3)

    def _choose(self, app: InstalledApp) -> None:
        self._on_select(app)
        self.destroy()
