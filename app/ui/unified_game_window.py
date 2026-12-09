"""Single unified host window embedding BOTH scrcpy (left) and WebView2 calc (right)."""

from __future__ import annotations

import difflib
import threading
import tkinter as tk
from typing import Callable

import customtkinter as ctk

from app.calc_overlay import (
    CALC_WINDOW_TITLE,
    DEFAULT_CALC_WIDTH,
    DamageCalcOverlay,
)
from app.icon_matcher import PokemonIconMatcher, detect_active_video_rect
from app.move_scanner import scan_active_moves
from app.paths import get_icon_path
from app.win32_helper import (
    attach_window_input,
    click_and_paste_in_window,
    embed_child_window,
    find_window_by_title,
    get_client_size,
    get_window_rect,
    is_child_of,
    resize_child_to_parent,
    send_scrcpy_screen_toggle,
    set_window_icon_hires,
)

TOP_BAR_HEIGHT = 38
EMBED_POLL_MS = 120


class UnifiedGameWindow(ctk.CTkToplevel):
    """One unified OS window holding scrcpy on the left and damage-calc.com on the right."""

    def __init__(
        self,
        master: ctk.CTkBaseClass,
        *,
        scrcpy_title: str,
        config_mgr: object | None = None,
        always_on_top: bool = False,
        auto_open_calc: bool = True,
        on_log: Callable[[str], None] | None = None,
        on_request_stop: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(master)
        self._scrcpy_title = scrcpy_title
        self._config_mgr = config_mgr
        self._always_on_top = always_on_top
        self._auto_open_calc = auto_open_calc
        self._on_log = on_log
        self._on_request_stop = on_request_stop

        self._scrcpy_hwnd: int = 0
        self._scrcpy_embedded = False
        self._calc_hwnd: int = 0
        self._calc_embedded = False
        self._last_game_size: tuple[int, int] | None = None
        self._last_calc_size: tuple[int, int] | None = None
        self._calc_visible = auto_open_calc
        self._scan_in_flight = False
        self._closed = False

        self._calc_overlay = DamageCalcOverlay(
            on_log=on_log,
            on_save_result=self._on_save_pokemon_result,
        )
        self._icon_matcher = PokemonIconMatcher()
        self._species_names: list[str] = []

        self.title("Pokémon Champions PC")
        self.configure(fg_color="#0B1120")
        self.minsize(900, 560)
        icon_path = get_icon_path()
        if icon_path.exists():
            icon_str = str(icon_path)

            def _apply_icon() -> None:
                try:
                    self.iconbitmap(icon_str)
                    set_window_icon_hires(self.winfo_id(), icon_str)
                except Exception:
                    pass

            _apply_icon()
            self.after(200, _apply_icon)
        opts = config_mgr.get_launch_options() if config_mgr else None
        if (
            opts
            and opts.window_width
            and opts.window_height
            and opts.window_width >= 900
            and opts.window_height >= 560
        ):
            pos = (
                f"+{opts.window_x}+{opts.window_y}"
                if opts.window_x is not None and opts.window_y is not None
                else ""
            )
            self.geometry(f"{opts.window_width}x{opts.window_height}{pos}")
        else:
            initial_w = 1120 + (DEFAULT_CALC_WIDTH if auto_open_calc else 0)
            self.geometry(f"{initial_w}x720")
        if always_on_top:
            self.attributes("-topmost", True)
        self.protocol("WM_DELETE_WINDOW", self._on_user_close)

        self._build_ui()
        if auto_open_calc:
            self._calc_overlay.toggle()
        self.after(200, self._embed_poll_loop)

    def _build_ui(self) -> None:
        # Unified top bar
        top_bar = ctk.CTkFrame(
            self,
            height=TOP_BAR_HEIGHT,
            fg_color="#0F172A",
            corner_radius=0,
        )
        top_bar.pack(fill="x", side="top")
        top_bar.pack_propagate(False)

        btn_font = ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold")

        self._status_label = ctk.CTkLabel(
            top_bar,
            text="포켓몬 챔피언스 연결 중...",
            font=ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold"),
            text_color="#93C5FD",
            anchor="w",
        )
        self._status_label.pack(side="left", padx=(12, 8))

        # Quick candidate bar (for one-click correction when icon matcher returns Top-3)
        self._cand_frame = ctk.CTkFrame(top_bar, fg_color="transparent")
        self._cand_frame.pack(side="left", fill="y", padx=4)

        self._calc_btn = ctk.CTkButton(
            top_bar,
            text="계산기 숨김" if self._calc_visible else "데미지 계산기",
            width=96,
            height=26,
            corner_radius=6,
            fg_color="#7C3AED" if self._calc_visible else "#0F766E",
            hover_color="#6D28D9" if self._calc_visible else "#115E59",
            font=btn_font,
            command=self._toggle_calc_pane,
        )
        self._calc_btn.pack(side="right", padx=(4, 10), pady=6)

        self._save_btn = ctk.CTkButton(
            top_bar,
            text="포켓몬 저장",
            width=84,
            height=26,
            corner_radius=6,
            fg_color="#059669",
            hover_color="#047857",
            font=btn_font,
            command=self._trigger_save_pokemon,
        )
        self._save_btn.pack(side="right", padx=4, pady=6)

        self._scan_btn = ctk.CTkButton(
            top_bar,
            text="포켓몬 스캔",
            width=88,
            height=26,
            corner_radius=6,
            fg_color="#D97706",
            hover_color="#B45309",
            font=btn_font,
            command=self._trigger_scan,
        )
        self._scan_btn.pack(side="right", padx=4, pady=6)

        ctk.CTkButton(
            top_bar,
            text="화면 켜기",
            width=74,
            height=26,
            corner_radius=6,
            fg_color="#1D4ED8",
            hover_color="#1E40AF",
            font=btn_font,
            command=lambda: self._trigger_screen_toggle(turn_on=True),
        ).pack(side="right", padx=4, pady=6)

        ctk.CTkButton(
            top_bar,
            text="화면 끄기",
            width=74,
            height=26,
            corner_radius=6,
            fg_color="#1E293B",
            hover_color="#334155",
            font=btn_font,
            command=lambda: self._trigger_screen_toggle(turn_on=False),
        ).pack(side="right", padx=4, pady=6)

        # Seamless 0px-gap split body
        self._body = tk.Frame(self, bg="#000000", bd=0, highlightthickness=0)
        self._body.pack(fill="both", expand=True)

        self._calc_host = tk.Frame(
            self._body,
            width=DEFAULT_CALC_WIDTH,
            bg="#0F172A",
            bd=0,
            highlightthickness=0,
        )
        self._calc_host.pack_propagate(False)
        if self._calc_visible:
            self._calc_host.pack(side="right", fill="y")

        self._game_host = tk.Frame(self._body, bg="#000000", bd=0, highlightthickness=0)
        self._game_host.pack(side="left", fill="both", expand=True)

        self._game_host.bind("<Configure>", self._on_game_host_resize)
        self._calc_host.bind("<Configure>", self._on_calc_host_resize)

    # ------------------------------------------------------------ Child Embedding

    def _embed_poll_loop(self) -> None:
        if self._closed:
            return

        game_parent = self._game_host.winfo_id()
        calc_parent = self._calc_host.winfo_id()

        if not self._scrcpy_hwnd or not is_child_of(self._scrcpy_hwnd, game_parent):
            hwnd = find_window_by_title(self._scrcpy_title)
            if hwnd:
                is_new_hwnd = hwnd != self._scrcpy_hwnd
                self._scrcpy_hwnd = hwnd
                if embed_child_window(hwnd, game_parent):
                    if not self._scrcpy_embedded or is_new_hwnd:
                        self._scrcpy_embedded = True
                        self._last_game_size = None
                        self._status_label.configure(
                            text="연결됨 · 일체형 창 모드", text_color="#34D399"
                        )
                        if self._on_log:
                            self._on_log("[통합창] scrcpy 게임 화면을 단일 창에 통합했습니다.")

        if self._calc_visible and (
            not self._calc_hwnd or not is_child_of(self._calc_hwnd, calc_parent)
        ):
            c_hwnd = self._calc_hwnd or find_window_by_title(CALC_WINDOW_TITLE)
            if c_hwnd:
                self._calc_hwnd = c_hwnd
                if embed_child_window(c_hwnd, calc_parent):
                    if not self._calc_embedded:
                        self._calc_embedded = True
                        if self._on_log:
                            self._on_log("[통합창] 데미지 계산기를 우측 패널에 완전 밀착 통합했습니다.")

        if self._scrcpy_hwnd and is_child_of(self._scrcpy_hwnd, game_parent):
            cur_game = get_client_size(game_parent)
            child_game = get_client_size(self._scrcpy_hwnd)
            if cur_game and (cur_game != self._last_game_size or child_game != cur_game):
                resize_child_to_parent(self._scrcpy_hwnd, game_parent)
                self._last_game_size = cur_game
        if self._calc_visible and self._calc_hwnd and is_child_of(self._calc_hwnd, calc_parent):
            cur_calc = get_client_size(calc_parent)
            child_calc = get_client_size(self._calc_hwnd)
            if cur_calc and (cur_calc != self._last_calc_size or child_calc != cur_calc):
                resize_child_to_parent(self._calc_hwnd, calc_parent)
                self._last_calc_size = cur_calc

        self.after(EMBED_POLL_MS, self._embed_poll_loop)

    def _on_game_host_resize(self, _event: tk.Event) -> None:
        if self._scrcpy_embedded and self._scrcpy_hwnd:
            game_parent = self._game_host.winfo_id()
            resize_child_to_parent(self._scrcpy_hwnd, game_parent)
            self._last_game_size = get_client_size(game_parent)

    def _on_calc_host_resize(self, _event: tk.Event) -> None:
        if self._calc_embedded and self._calc_visible and self._calc_hwnd:
            calc_parent = self._calc_host.winfo_id()
            resize_child_to_parent(self._calc_hwnd, calc_parent)
            self._last_calc_size = get_client_size(calc_parent)

    # -------------------------------------------------------------- Panel Toggle

    def _toggle_calc_pane(self) -> None:
        if self._calc_visible:
            self._calc_visible = False
            self._calc_host.pack_forget()
            self._calc_btn.configure(
                text="데미지 계산기", fg_color="#0F766E", hover_color="#115E59"
            )
            if self._on_log:
                self._on_log("[계산기] 우측 패널 숨김")
        else:
            self._calc_visible = True
            self._calc_host.pack(side="right", fill="y", before=self._game_host)
            if not self._calc_embedded and not self._calc_overlay.is_visible:
                self._calc_overlay.toggle()
            self._calc_btn.configure(
                text="계산기 숨김", fg_color="#7C3AED", hover_color="#6D28D9"
            )
            self.after(50, self._on_calc_host_resize, None)
            if self._on_log:
                self._on_log("[계산기] 우측 패널 표시")

    # ------------------------------------------------------------ Screen & Scan

    def _trigger_screen_toggle(self, *, turn_on: bool) -> None:
        if not self._scrcpy_hwnd:
            return
        label = "폰 화면 켜기 (Alt+Shift+O)" if turn_on else "폰 화면 끄기 (Alt+O)"

        def _worker() -> None:
            ok = send_scrcpy_screen_toggle(self._scrcpy_hwnd, turn_on=turn_on)
            if self._on_log:
                self._on_log(f"[화면] {label} {'전송됨' if ok else '실패'}")

        threading.Thread(target=_worker, daemon=True).start()

    def _match_species_from_ocr(self, raw_name: str) -> str:
        """Return canonical Korean species name if raw_name matches a real Pokémon, else ''."""
        if not raw_name:
            return ""
        if not self._species_names and self._icon_matcher.ensure_loaded():
            self._species_names = [e[1] for e in self._icon_matcher._entries]
        if raw_name in self._species_names:
            return raw_name
        close = difflib.get_close_matches(raw_name, self._species_names, n=1, cutoff=0.78)
        return close[0] if close else ""

    def _trigger_save_pokemon(self) -> None:
        if self._closed:
            return
        if not self._calc_visible:
            if self._on_log:
                self._on_log("[포켓몬 저장] 데미지 계산기가 열려 있어야 저장할 수 있습니다.")
            return
        self._save_btn.configure(state="disabled", text="저장 중...")
        ok = self._calc_overlay.send_save_attacker_command()
        if not ok:
            self._save_btn.configure(state="normal", text="포켓몬 저장")
            if self._on_log:
                self._on_log("[포켓몬 저장] 계산기 패널이 아직 준비되지 않았습니다.")

    def _on_save_pokemon_result(self, ok: bool, pokemon_name: str) -> None:
        def _ui() -> None:
            if self._closed:
                return
            if ok:
                label = pokemon_name or "포켓몬"
                self._save_btn.configure(
                    state="normal", text="저장됨 ✓", fg_color="#10B981"
                )
                if self._on_log:
                    self._on_log(
                        f"[포켓몬 저장] '{label}' 빌드 저장 완료 (다음 스캔 시 자동 불러오기)"
                    )
                self.after(
                    2000,
                    lambda: (
                        self._save_btn.configure(text="포켓몬 저장", fg_color="#059669")
                        if not self._closed
                        else None
                    ),
                )
            else:
                self._save_btn.configure(state="normal", text="포켓몬 저장")
                if self._on_log:
                    self._on_log("[포켓몬 저장] 저장에 실패했습니다. 계산기 상태를 확인해 주세요.")

        try:
            self.after(0, _ui)
        except Exception:
            pass

    def _trigger_scan(self) -> None:
        if self._scan_in_flight:
            return
        game_rect = get_window_rect(self._game_host.winfo_id(), visible_frame=False)
        if game_rect is None:
            return

        self._scan_in_flight = True
        self._scan_btn.configure(state="disabled", text="스캔 중...")

        def _worker() -> None:
            try:
                # 0) Auto-strip black/dark-gray letterbox bars around the phone video
                _active_rect, active_img = detect_active_video_rect(game_rect)

                # 1) 100% pure HP-bar icon matching (normal + Shiny templates, immune to nicknames!)
                opp_icon_matches, plr_icon_matches = self._icon_matcher.scan_active_video(
                    active_img, top_k=3
                )

                opp_final = opp_icon_matches[0].korean_name if opp_icon_matches else ""
                plr_final = plr_icon_matches[0].korean_name if plr_icon_matches else ""

                # 2) If the 4-move selection menu is open on screen, OCR the player's moves too
                detected_moves = scan_active_moves(active_img)

                if self._on_log:
                    moves_suffix = (
                        f" | 기술: {', '.join(detected_moves)}" if detected_moves else ""
                    )
                    self._on_log(
                        f"[아이콘 스캔] 상대: {opp_final or '-'} | 나: {plr_final or '-'}{moves_suffix}"
                    )

                if not self._closed:
                    self.after(
                        0,
                        lambda: self._show_scan_result(
                            opp_final, plr_final, opp_icon_matches, plr_icon_matches
                        ),
                    )

                # Auto-fill directly inside WebView2 via CDP (zero OS mouse movement, zero clipboard touch!)
                if self._calc_visible and (opp_final or plr_final or detected_moves):
                    sent = self._calc_overlay.send_fill_command(
                        attacker=plr_final,
                        defender=opp_final,
                        moves=detected_moves,
                        go_to_damage_tab=True,
                    )
                    if self._on_log:
                        self._on_log(
                            f"[계산기 반영] WebView2 내부 직접 주입 {'완료' if sent else '실패'}"
                        )
            finally:
                self._scan_in_flight = False
                if not self._closed:
                    self.after(
                        0,
                        lambda: self._scan_btn.configure(
                            state="normal", text="포켓몬 스캔"
                        ),
                    )

        threading.Thread(target=_worker, daemon=True).start()

    def _show_scan_result(
        self,
        opp_name: str,
        plr_name: str,
        opp_cands: list,
        plr_cands: list,
    ) -> None:
        self._status_label.configure(
            text=f"상대: {opp_name or '-'}  |  나: {plr_name or '-'}",
            text_color="#FDE68A",
        )
        for child in self._cand_frame.winfo_children():
            child.destroy()

        # Show quick one-click alternate chips from icon matcher (for instant override)
        opp_alts = [m.korean_name for m in opp_cands[:3] if m.korean_name != opp_name][:2]
        plr_alts = [m.korean_name for m in plr_cands[:3] if m.korean_name != plr_name][:2]
        for alt in opp_alts:
            ctk.CTkButton(
                self._cand_frame,
                text=f"상대:{alt}",
                width=74,
                height=22,
                corner_radius=5,
                fg_color="#1E293B",
                hover_color="#334155",
                text_color="#FCA5A5",
                font=ctk.CTkFont(family="Malgun Gothic", size=10),
                command=lambda name=alt: self._quick_fill("defender", name),
            ).pack(side="left", padx=2, pady=7)
        for alt in plr_alts:
            ctk.CTkButton(
                self._cand_frame,
                text=f"나:{alt}",
                width=68,
                height=22,
                corner_radius=5,
                fg_color="#1E293B",
                hover_color="#334155",
                text_color="#93C5FD",
                font=ctk.CTkFont(family="Malgun Gothic", size=10),
                command=lambda name=alt: self._quick_fill("attacker", name),
            ).pack(side="left", padx=2, pady=7)

    def _quick_fill(self, side: str, species_name: str) -> None:
        if not self._calc_visible:
            return

        sent = self._calc_overlay.send_fill_command(
            attacker=species_name if side == "attacker" else "",
            defender=species_name if side == "defender" else "",
            go_to_damage_tab=True,
        )
        if self._on_log:
            self._on_log(
                f"[계산기] {side} → {species_name} 내부 주입 {'전송' if sent else '실패'}"
            )

    # --------------------------------------------------------------- Lifecycle

    def _on_user_close(self) -> None:
        self.close()
        if self._on_request_stop:
            self._on_request_stop()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._config_mgr is not None:
            try:
                scaling = self._get_window_scaling()
                w = int(round(self.winfo_width() / max(scaling, 0.5)))
                h = int(round(self.winfo_height() / max(scaling, 0.5)))
                x = int(self.winfo_x())
                y = int(self.winfo_y())
                if w >= 900 and h >= 560:
                    self._config_mgr.save_window_geometry(x, y, w, h)
            except Exception:
                pass
        if self._scrcpy_hwnd:
            try:
                attach_window_input(self._game_host.winfo_id(), self._scrcpy_hwnd, False)
            except Exception:
                pass
        if self._calc_hwnd:
            try:
                attach_window_input(self._calc_host.winfo_id(), self._calc_hwnd, False)
            except Exception:
                pass
        self._calc_overlay.close()
        try:
            self.destroy()
        except Exception:
            pass
