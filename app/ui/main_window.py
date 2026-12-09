"""Main CustomTkinter window for Pokémon Champions PC Launcher."""

from __future__ import annotations

import os
import sys
import threading

import customtkinter as ctk

from app.config_manager import ConfigManager
from app.device_manager import AndroidDevice, DeviceManager, InstalledApp
from app.paths import check_required_binaries, get_bin_dir, get_icon_path
from app.presets import (
    DEFAULT_APP_PACKAGE,
    DEFAULT_PRESET_KEY,
    DEFAULT_VIRTUAL_DISPLAY_KEY,
    DEFAULT_WINDOW_TITLE,
    DISPLAY_MODE_VIRTUAL,
    PRESETS,
    VIRTUAL_DISPLAY_PRESETS,
    LaunchOptions,
)
from app.ui.app_picker import AppPickerDialog
from app.ui.connection_guide import ConnectionGuideDialog
from app.ui.log_console import LogConsole
from app.ui.unified_game_window import UnifiedGameWindow
from app.updater import (
    APP_VERSION,
    UpdateInfo,
    apply_update_and_restart,
    check_for_update,
    download_and_prepare_update,
)
from app.win32_helper import set_window_icon_hires

BG_COLOR = "#0B1120"
CARD_COLOR = "#131C31"
BORDER_COLOR = "#24324B"
TEXT_PRIMARY = "#F8FAFC"
TEXT_MUTED = "#94A3B8"
ACCENT_BLUE = "#2563EB"
ACCENT_BLUE_HOVER = "#1D4ED8"
ACCENT_GREEN = "#059669"
ACCENT_GREEN_HOVER = "#047857"
ACCENT_RED = "#DC2626"
ACCENT_RED_HOVER = "#B91C1C"
ACCENT_AMBER = "#D97706"

BASE_WINDOW_WIDTH = 720
COMPACT_WINDOW_HEIGHT = 700
EXPANDED_WINDOW_HEIGHT = 790
POLL_INTERVAL_MS = 3000


class LauncherApp(ctk.CTk):
    """Lightweight local desktop launcher for playing Pokémon Champions via scrcpy."""

    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.config_mgr = ConfigManager()
        self.device_mgr = DeviceManager(
            on_log=self._schedule_log,
            on_scrcpy_state_change=self._schedule_scrcpy_state,
            on_window_geometry=self._schedule_save_geometry,
        )

        self._devices: list[AndroidDevice] = []
        self._device_map: dict[str, AndroidDevice] = {}
        self._game_window: UnifiedGameWindow | None = None
        self._poll_in_flight = False
        self._update_in_flight = False
        self._pending_update: UpdateInfo | None = None
        self._closing = False

        self.title("Pokémon Champions PC Launcher")
        self.configure(fg_color=BG_COLOR)
        self.minsize(BASE_WINDOW_WIDTH, 680)
        self._apply_window_icon()

        initial_height = (
            EXPANDED_WINDOW_HEIGHT
            if self.config_mgr.console_expanded
            else COMPACT_WINDOW_HEIGHT
        )
        self.geometry(f"{BASE_WINDOW_WIDTH}x{initial_height}")
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._build_ui()
        self._load_saved_state()
        self._refresh_binary_status()
        self._fit_window_height()
        self._schedule_log(f"[시작] Pokémon Champions PC Launcher v{APP_VERSION}")
        self._trigger_device_poll(manual=True)
        self.after(POLL_INTERVAL_MS, self._poll_loop)
        self.after(1500, lambda: self._trigger_update_check(manual=False))

    # ------------------------------------------------------------------ UI Build

    def _build_ui(self) -> None:
        self._root_container = ctk.CTkFrame(self, fg_color="transparent")
        self._root_container.pack(fill="both", expand=True, padx=18, pady=14)

        self._build_header()
        self._build_update_banner()
        self._build_binary_warning_banner()
        self._build_device_section()
        self._build_wireless_section()
        self._build_options_section()
        self._build_action_bar()
        self._build_console_section()

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self._root_container, fg_color="transparent")
        header.pack(fill="x", pady=(0, 8))

        title_col = ctk.CTkFrame(header, fg_color="transparent")
        title_col.pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            title_col,
            text="Pokémon Champions PC",
            font=ctk.CTkFont(family="Malgun Gothic", size=20, weight="bold"),
            text_color=TEXT_PRIMARY,
            anchor="w",
        ).pack(anchor="w")

        ctk.CTkLabel(
            title_col,
            text=f"로컬 adb / scrcpy 경량 런처 v{APP_VERSION} · 가상 디스플레이 독립 실행",
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            text_color=TEXT_MUTED,
            anchor="w",
        ).pack(anchor="w")

        right_col = ctk.CTkFrame(header, fg_color="transparent")
        right_col.pack(side="right", anchor="center")

        self._check_update_btn = ctk.CTkButton(
            right_col,
            text="업데이트 확인",
            width=90,
            height=28,
            corner_radius=8,
            fg_color="#1E293B",
            hover_color="#334155",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold"),
            command=lambda: self._trigger_update_check(manual=True),
        )
        self._check_update_btn.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            right_col,
            text="? 연결 안내",
            width=86,
            height=28,
            corner_radius=8,
            fg_color="#1D4ED8",
            hover_color="#1E40AF",
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold"),
            command=self._open_connection_guide,
        ).pack(side="left", padx=(0, 6))

        self._bin_badge = ctk.CTkLabel(
            right_col,
            text="bin/ 확인 중...",
            font=ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold"),
            fg_color="#1E293B",
            text_color=TEXT_MUTED,
            corner_radius=8,
            padx=10,
            pady=4,
        )
        self._bin_badge.pack(side="left")

    def _build_update_banner(self) -> None:
        self._update_banner = ctk.CTkFrame(
            self._root_container,
            fg_color="#0E2A47",
            border_width=1,
            border_color="#38BDF8",
            corner_radius=10,
        )
        # Pack the right-side button FIRST so long release notes never crush it
        self._apply_update_btn = ctk.CTkButton(
            self._update_banner,
            text="지금 업데이트",
            width=104,
            height=28,
            fg_color="#0284C7",
            hover_color="#0369A1",
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold"),
            command=self._on_apply_update_clicked,
        )
        self._apply_update_btn.pack(side="right", padx=10, pady=8)

        self._update_banner_label = ctk.CTkLabel(
            self._update_banner,
            text="",
            font=ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold"),
            text_color="#E0F2FE",
            justify="left",
            anchor="w",
            wraplength=540,
        )
        self._update_banner_label.pack(side="left", fill="x", expand=True, padx=(12, 4), pady=8)

    def _build_binary_warning_banner(self) -> None:
        self._bin_warning = ctk.CTkFrame(
            self._root_container,
            fg_color="#2A1C0A",
            border_width=1,
            border_color=ACCENT_AMBER,
            corner_radius=10,
        )
        self._bin_warning_label = ctk.CTkLabel(
            self._bin_warning,
            text="",
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            text_color="#FDE68A",
            justify="left",
            anchor="w",
        )
        self._bin_warning_label.pack(side="left", fill="x", expand=True, padx=12, pady=8)

        ctk.CTkButton(
            self._bin_warning,
            text="bin 폴더 열기",
            width=96,
            height=28,
            fg_color=ACCENT_AMBER,
            hover_color="#B45309",
            text_color="#FFFFFF",
            font=ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold"),
            command=self._open_bin_folder,
        ).pack(side="right", padx=10, pady=8)

    def _build_device_section(self) -> None:
        card = self._make_card("1. 연결된 안드로이드 기기")

        top_row = ctk.CTkFrame(card, fg_color="transparent")
        top_row.pack(fill="x", padx=14, pady=(0, 6))

        self._status_dot = ctk.CTkLabel(
            top_row,
            text="● 대기 중",
            font=ctk.CTkFont(family="Malgun Gothic", size=12, weight="bold"),
            text_color=TEXT_MUTED,
        )
        self._status_dot.pack(side="left")

        self._refresh_btn = ctk.CTkButton(
            top_row,
            text="새로고침",
            width=76,
            height=26,
            fg_color="#1E293B",
            hover_color="#334155",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            command=lambda: self._trigger_device_poll(manual=True),
        )
        self._refresh_btn.pack(side="right")

        self._device_var = ctk.StringVar(value="연결된 기기 없음")
        self._device_menu = ctk.CTkOptionMenu(
            card,
            variable=self._device_var,
            values=["연결된 기기 없음"],
            fg_color="#1E293B",
            button_color="#334155",
            button_hover_color="#475569",
            dropdown_fg_color="#1E293B",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Malgun Gothic", size=12),
            height=32,
            command=self._on_device_selected,
        )
        self._device_menu.pack(fill="x", padx=14, pady=(0, 10))

    def _build_wireless_section(self) -> None:
        card = self._make_card("2. Android 11+ 무선 디버깅")

        # Row 1: Pairing (one-time)
        pair_row = ctk.CTkFrame(card, fg_color="transparent")
        pair_row.pack(fill="x", padx=14, pady=(0, 6))

        self._pair_ip_entry = ctk.CTkEntry(
            pair_row,
            placeholder_text="페어링 IP:포트 (예: 192.168.0.10:37123)",
            fg_color="#0F172A",
            border_color=BORDER_COLOR,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Malgun Gothic", size=12),
            height=30,
        )
        self._pair_ip_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self._pair_code_entry = ctk.CTkEntry(
            pair_row,
            placeholder_text="6자리 코드",
            width=110,
            fg_color="#0F172A",
            border_color=BORDER_COLOR,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Consolas", size=12),
            height=30,
        )
        self._pair_code_entry.pack(side="left", padx=(0, 6))

        self._pair_btn = ctk.CTkButton(
            pair_row,
            text="페어링",
            width=84,
            height=30,
            fg_color="#334155",
            hover_color="#475569",
            font=ctk.CTkFont(family="Malgun Gothic", size=12, weight="bold"),
            command=self._on_pair_clicked,
        )
        self._pair_btn.pack(side="right")

        # Row 2: Connect + One-click tcpip
        conn_row = ctk.CTkFrame(card, fg_color="transparent")
        conn_row.pack(fill="x", padx=14, pady=(0, 10))

        self._connect_ip_entry = ctk.CTkEntry(
            conn_row,
            placeholder_text="연결 IP:포트 (예: 192.168.0.10:5555)",
            fg_color="#0F172A",
            border_color=BORDER_COLOR,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Malgun Gothic", size=12),
            height=30,
        )
        self._connect_ip_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))

        self._connect_btn = ctk.CTkButton(
            conn_row,
            text="무선 연결",
            width=88,
            height=30,
            fg_color=ACCENT_BLUE,
            hover_color=ACCENT_BLUE_HOVER,
            font=ctk.CTkFont(family="Malgun Gothic", size=12, weight="bold"),
            command=self._on_connect_clicked,
        )
        self._connect_btn.pack(side="left", padx=(0, 6))

        self._tcpip_btn = ctk.CTkButton(
            conn_row,
            text="USB→무선 전환",
            width=116,
            height=30,
            fg_color="#0F766E",
            hover_color="#115E59",
            font=ctk.CTkFont(family="Malgun Gothic", size=12, weight="bold"),
            command=self._on_tcpip_clicked,
        )
        self._tcpip_btn.pack(side="right")

    def _build_options_section(self) -> None:
        card = self._make_card("3. 포켓몬 챔피언스 최적화 실행 옵션 (독립 실행 모드)")

        # Virtual display sub-panel (always independent app execution)
        self._vd_panel = ctk.CTkFrame(
            card,
            fg_color="#0F172A",
            border_width=1,
            border_color="#1E3A5F",
            corner_radius=10,
        )
        self._vd_panel.pack(fill="x", padx=14, pady=(0, 8))

        vd_res_row = ctk.CTkFrame(self._vd_panel, fg_color="transparent")
        vd_res_row.pack(fill="x", padx=10, pady=(8, 6))

        ctk.CTkLabel(
            vd_res_row,
            text="가상 화면 해상도",
            font=ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold"),
            text_color="#93C5FD",
        ).pack(side="left", padx=(0, 10))

        self._vd_label_to_key = {p.label: p.key for p in VIRTUAL_DISPLAY_PRESETS.values()}
        self._vd_key_to_label = {p.key: p.label for p in VIRTUAL_DISPLAY_PRESETS.values()}

        self._vd_size_var = ctk.StringVar(
            value=VIRTUAL_DISPLAY_PRESETS[DEFAULT_VIRTUAL_DISPLAY_KEY].label
        )
        self._vd_size_menu = ctk.CTkOptionMenu(
            vd_res_row,
            variable=self._vd_size_var,
            values=list(self._vd_label_to_key.keys()),
            fg_color="#1E293B",
            button_color="#334155",
            button_hover_color="#475569",
            dropdown_fg_color="#1E293B",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            height=28,
            command=self._on_option_changed,
        )
        self._vd_size_menu.pack(side="left", fill="x", expand=True)

        app_row = ctk.CTkFrame(self._vd_panel, fg_color="transparent")
        app_row.pack(fill="x", padx=10, pady=(0, 8))

        self._app_pkg_entry = ctk.CTkEntry(
            app_row,
            placeholder_text="실행할 앱 패키지명 (우측 버튼으로 포챔스 선택 가능)",
            fg_color="#131C31",
            border_color=BORDER_COLOR,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Consolas", size=11),
            height=28,
        )
        self._app_pkg_entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self._app_pkg_entry.bind("<FocusOut>", lambda _e: self._on_option_changed())

        self._load_apps_btn = ctk.CTkButton(
            app_row,
            text="앱 목록 불러오기",
            width=116,
            height=28,
            fg_color="#1D4ED8",
            hover_color="#1E40AF",
            font=ctk.CTkFont(family="Malgun Gothic", size=11, weight="bold"),
            command=self._on_load_apps_clicked,
        )
        self._load_apps_btn.pack(side="right")

        # Quality / FPS Preset row
        preset_row = ctk.CTkFrame(card, fg_color="transparent")
        preset_row.pack(fill="x", padx=14, pady=(0, 8))

        ctk.CTkLabel(
            preset_row,
            text="화질 / 프레임 프리셋",
            font=ctk.CTkFont(family="Malgun Gothic", size=12, weight="bold"),
            text_color=TEXT_PRIMARY,
        ).pack(side="left", padx=(0, 12))

        self._preset_label_to_key = {p.label: p.key for p in PRESETS.values()}
        self._preset_key_to_label = {p.key: p.label for p in PRESETS.values()}

        self._preset_var = ctk.StringVar(value=PRESETS[DEFAULT_PRESET_KEY].label)
        self._preset_menu = ctk.CTkOptionMenu(
            preset_row,
            variable=self._preset_var,
            values=list(self._preset_label_to_key.keys()),
            fg_color="#1E293B",
            button_color="#334155",
            button_hover_color="#475569",
            dropdown_fg_color="#1E293B",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family="Malgun Gothic", size=12),
            height=30,
            command=self._on_option_changed,
        )
        self._preset_menu.pack(side="left", fill="x", expand=True)

        # Checkboxes grid
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="x", padx=14, pady=(0, 6))
        grid.grid_columnconfigure(0, weight=1)
        grid.grid_columnconfigure(1, weight=1)

        self._screen_off_var = ctk.BooleanVar(value=True)
        self._stay_awake_var = ctk.BooleanVar(value=True)
        self._audio_var = ctk.BooleanVar(value=True)
        self._always_on_top_var = ctk.BooleanVar(value=False)
        self._close_app_on_exit_var = ctk.BooleanVar(value=True)
        self._korean_uhid_var = ctk.BooleanVar(value=True)
        self._auto_open_calc_var = ctk.BooleanVar(value=True)
        self._block_mouse_var = ctk.BooleanVar(value=True)
        self._hwdec_var = ctk.BooleanVar(value=True)

        cb_font = ctk.CTkFont(family="Malgun Gothic", size=12)

        self._screen_off_cb = ctk.CTkCheckBox(
            grid,
            text="스마트폰 화면 끄기 (-S · 잠금 없이)",
            variable=self._screen_off_var,
            font=cb_font,
            text_color=TEXT_PRIMARY,
            command=self._on_option_changed,
        )
        self._screen_off_cb.grid(row=0, column=0, sticky="w", pady=3)

        ctk.CTkCheckBox(
            grid,
            text="자동 잠금 방지 (실행 중 6시간)",
            variable=self._stay_awake_var,
            font=cb_font,
            text_color=TEXT_PRIMARY,
            command=self._on_option_changed,
        ).grid(row=0, column=1, sticky="w", pady=3)

        ctk.CTkCheckBox(
            grid,
            text="오디오 PC 전송 활성화",
            variable=self._audio_var,
            font=cb_font,
            text_color=TEXT_PRIMARY,
            command=self._on_option_changed,
        ).grid(row=1, column=0, sticky="w", pady=3)

        ctk.CTkCheckBox(
            grid,
            text="창 항상 위에 고정 (--always-on-top)",
            variable=self._always_on_top_var,
            font=cb_font,
            text_color=TEXT_PRIMARY,
            command=self._on_option_changed,
        ).grid(row=1, column=1, sticky="w", pady=3)

        self._close_app_on_exit_cb = ctk.CTkCheckBox(
            grid,
            text="종료 시 폰에서도 앱 함께 끄기 (am force-stop)",
            variable=self._close_app_on_exit_var,
            font=cb_font,
            text_color=TEXT_PRIMARY,
            command=self._on_option_changed,
        )
        self._close_app_on_exit_cb.grid(row=2, column=0, sticky="w", pady=3)

        ctk.CTkCheckBox(
            grid,
            text="한글 키보드 지원 (--keyboard=uhid)",
            variable=self._korean_uhid_var,
            font=cb_font,
            text_color=TEXT_PRIMARY,
            command=self._on_option_changed,
        ).grid(row=2, column=1, sticky="w", pady=3)

        ctk.CTkCheckBox(
            grid,
            text="실행 시 데미지 계산기 자동 열기",
            variable=self._auto_open_calc_var,
            font=cb_font,
            text_color=TEXT_PRIMARY,
            command=self._on_option_changed,
        ).grid(row=3, column=0, sticky="w", pady=3)

        ctk.CTkCheckBox(
            grid,
            text="우클릭/휠클릭 튕김 방지 (Shift+클릭 허용)",
            variable=self._block_mouse_var,
            font=cb_font,
            text_color=TEXT_PRIMARY,
            command=self._on_option_changed,
        ).grid(row=3, column=1, sticky="w", pady=3)

        ctk.CTkCheckBox(
            grid,
            text="하드웨어 디코딩 (자동 · 실행 직후 튕기면 해제)",
            variable=self._hwdec_var,
            font=cb_font,
            text_color=TEXT_PRIMARY,
            command=self._on_option_changed,
        ).grid(row=4, column=0, columnspan=2, sticky="w", pady=3)

        # Shortcut tip row
        ctk.CTkLabel(
            card,
            text="팁: 한글 안 쳐지면 실행 중 Alt+K → 물리 키보드에 한국어 추가 (한/영 또는 Shift+Space 전환)",
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            text_color="#93C5FD",
            anchor="w",
        ).pack(fill="x", padx=14, pady=(0, 4))

        # Window geometry info row
        geom_row = ctk.CTkFrame(card, fg_color="transparent")
        geom_row.pack(fill="x", padx=14, pady=(2, 10))

        self._geom_label = ctk.CTkLabel(
            geom_row,
            text="",
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            text_color=TEXT_MUTED,
            anchor="w",
        )
        self._geom_label.pack(side="left", fill="x", expand=True)

        ctk.CTkButton(
            geom_row,
            text="창 위치 초기화",
            width=92,
            height=24,
            fg_color="#1E293B",
            hover_color="#334155",
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(family="Malgun Gothic", size=11),
            command=self._reset_window_geometry,
        ).pack(side="right")

    def _build_action_bar(self) -> None:
        self._launch_btn = ctk.CTkButton(
            self._root_container,
            text="▶  포켓몬 챔피언스 실행 (scrcpy)",
            height=44,
            corner_radius=12,
            fg_color=ACCENT_GREEN,
            hover_color=ACCENT_GREEN_HOVER,
            font=ctk.CTkFont(family="Malgun Gothic", size=15, weight="bold"),
            command=self._on_launch_clicked,
        )
        self._launch_btn.pack(fill="x", pady=(2, 10))

    def _build_console_section(self) -> None:
        self._console = LogConsole(
            self._root_container,
            expanded=self.config_mgr.console_expanded,
            on_toggle=self._on_console_toggled,
        )
        self._console.pack(fill="both", expand=True)

    def _make_card(self, title: str) -> ctk.CTkFrame:
        card = ctk.CTkFrame(
            self._root_container,
            fg_color=CARD_COLOR,
            border_width=1,
            border_color=BORDER_COLOR,
            corner_radius=12,
        )
        card.pack(fill="x", pady=(0, 8))

        ctk.CTkLabel(
            card,
            text=title,
            font=ctk.CTkFont(family="Malgun Gothic", size=13, weight="bold"),
            text_color="#CBD5E1",
            anchor="w",
        ).pack(fill="x", padx=14, pady=(8, 6))
        return card

    # --------------------------------------------------------------- State Sync

    def _load_saved_state(self) -> None:
        if self.config_mgr.last_pair_ip_port:
            self._pair_ip_entry.insert(0, self.config_mgr.last_pair_ip_port)
        if self.config_mgr.last_connect_ip_port:
            self._connect_ip_entry.insert(0, self.config_mgr.last_connect_ip_port)

        opts = self.config_mgr.get_launch_options()

        vd_label = self._vd_key_to_label.get(
            opts.virtual_display_size,
            VIRTUAL_DISPLAY_PRESETS[DEFAULT_VIRTUAL_DISPLAY_KEY].label,
        )
        self._vd_size_var.set(vd_label)
        pkg = opts.target_app_package or DEFAULT_APP_PACKAGE
        self._app_pkg_entry.insert(0, pkg)
        self._close_app_on_exit_var.set(opts.close_app_on_exit)
        self._korean_uhid_var.set(opts.korean_keyboard_uhid)
        self._auto_open_calc_var.set(opts.auto_open_calc)
        self._block_mouse_var.set(opts.block_mouse_shortcuts)

        preset_label = self._preset_key_to_label.get(
            opts.preset, PRESETS[DEFAULT_PRESET_KEY].label
        )
        self._preset_var.set(preset_label)
        self._screen_off_var.set(opts.turn_screen_off)
        self._stay_awake_var.set(opts.stay_awake)
        self._audio_var.set(opts.enable_audio)
        self._hwdec_var.set(opts.hardware_decoding)
        self._always_on_top_var.set(opts.always_on_top)

        self._update_geometry_label()

    def _collect_launch_options(self) -> LaunchOptions:
        saved = self.config_mgr.get_launch_options()
        preset_key = self._preset_label_to_key.get(
            self._preset_var.get(), DEFAULT_PRESET_KEY
        )
        vd_key = self._vd_label_to_key.get(
            self._vd_size_var.get(), DEFAULT_VIRTUAL_DISPLAY_KEY
        )
        return LaunchOptions(
            preset=preset_key,
            display_mode=DISPLAY_MODE_VIRTUAL,
            virtual_display_size=vd_key,
            target_app_package=self._app_pkg_entry.get().strip() or DEFAULT_APP_PACKAGE,
            close_app_on_exit=self._close_app_on_exit_var.get(),
            korean_keyboard_uhid=self._korean_uhid_var.get(),
            auto_open_calc=self._auto_open_calc_var.get(),
            block_mouse_shortcuts=self._block_mouse_var.get(),
            turn_screen_off=self._screen_off_var.get(),
            stay_awake=self._stay_awake_var.get(),
            enable_audio=self._audio_var.get(),
            hardware_decoding=self._hwdec_var.get(),
            always_on_top=self._always_on_top_var.get(),
            window_title=saved.window_title or DEFAULT_WINDOW_TITLE,
            window_x=saved.window_x,
            window_y=saved.window_y,
            window_width=saved.window_width,
            window_height=saved.window_height,
        )

    def _apply_window_icon(self) -> None:
        icon_path = get_icon_path()
        if icon_path.exists():
            icon_str = str(icon_path)

            def _apply_now() -> None:
                try:
                    self.iconbitmap(icon_str)
                    set_window_icon_hires(self.winfo_id(), icon_str)
                except Exception:
                    pass

            _apply_now()
            self.after(200, _apply_now)

    def _fit_window_height(self) -> None:
        """Ensure the launch button and ~3-line log console fit cleanly on any DPI."""
        self.update_idletasks()
        scaling = self._get_window_scaling()
        req_h_logical = int(round(self.winfo_reqheight() / max(scaling, 0.5))) + 10
        target_h = (
            max(EXPANDED_WINDOW_HEIGHT, req_h_logical)
            if self._console.expanded
            else max(COMPACT_WINDOW_HEIGHT, req_h_logical)
        )
        cur_w = max(BASE_WINDOW_WIDTH, int(round(self.winfo_width() / max(scaling, 0.5))))
        self.minsize(BASE_WINDOW_WIDTH, min(req_h_logical, 740))
        self.geometry(f"{cur_w}x{target_h}")

    def _open_connection_guide(self) -> None:
        ConnectionGuideDialog(self)

    def _trigger_update_check(self, *, manual: bool) -> None:
        if self._update_in_flight or self._closing:
            return
        self._update_in_flight = True
        if manual:
            self._check_update_btn.configure(state="disabled", text="확인 중...")

        def _worker() -> None:
            ok, info, msg = check_for_update()

            def _done() -> None:
                self._update_in_flight = False
                if self._closing:
                    return
                self._check_update_btn.configure(state="normal", text="업데이트 확인")
                if ok and info is not None and info.has_update:
                    self._pending_update = info
                    note_suffix = f" ({info.notes})" if info.notes else ""
                    self._update_banner_label.configure(
                        text=f"새 버전 v{info.latest_version} 출시!{note_suffix} · 현재 v{APP_VERSION}"
                    )
                    self._update_banner.pack(
                        fill="x",
                        pady=(0, 8),
                        after=self._root_container.winfo_children()[0],
                    )
                    self._fit_window_height()
                    self._schedule_log(
                        f"[업데이트] 새 버전 v{info.latest_version} 발견 (현재 v{APP_VERSION})"
                    )
                elif manual:
                    if ok and info is not None:
                        self._schedule_log(
                            f"[업데이트] 현재 최신 버전(v{APP_VERSION})을 사용 중입니다."
                        )
                    else:
                        self._schedule_log(f"[업데이트] {msg}")

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_apply_update_clicked(self) -> None:
        info = self._pending_update
        if info is None or self._update_in_flight:
            return
        self._update_in_flight = True
        self._apply_update_btn.configure(state="disabled", text="다운로드 중...")
        self._check_update_btn.configure(state="disabled")
        self._schedule_log(f"[업데이트] v{info.latest_version} 다운로드 시작...")

        def _on_progress(dl_mb: float, total_mb: float) -> None:
            if self._closing:
                return
            if total_mb > 0:
                pct = min(100, int(dl_mb / total_mb * 100))
                txt = f"업데이트 다운로드 중... {dl_mb:.1f} / {total_mb:.1f} MB ({pct}%)"
            else:
                txt = f"업데이트 다운로드 중... {dl_mb:.1f} MB"
            self.after(0, lambda t=txt: self._update_banner_label.configure(text=t))

        def _worker() -> None:
            ok, new_exe, msg = download_and_prepare_update(info, on_progress=_on_progress)
            if not ok or new_exe is None:
                def _fail() -> None:
                    self._update_in_flight = False
                    self._apply_update_btn.configure(state="normal", text="지금 업데이트")
                    self._check_update_btn.configure(state="normal")
                    self._update_banner_label.configure(text=msg)
                    self._schedule_log(f"[업데이트 실패] {msg}")

                self.after(0, _fail)
                return

            applied, apply_msg = apply_update_and_restart(new_exe)

            def _finish() -> None:
                self._schedule_log(f"[업데이트] {apply_msg}")
                if applied:
                    self._on_close()
                else:
                    self._update_in_flight = False
                    self._apply_update_btn.configure(state="normal", text="지금 업데이트")
                    self._check_update_btn.configure(state="normal")
                    self._update_banner_label.configure(text=apply_msg)

            self.after(0, _finish)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_option_changed(self, *_args: object) -> None:
        self.config_mgr.update_launch_options(self._collect_launch_options())

    def _update_geometry_label(self) -> None:
        opts = self.config_mgr.get_launch_options()
        if all(
            v is not None
            for v in (opts.window_x, opts.window_y, opts.window_width, opts.window_height)
        ):
            geom_text = (
                f'창 제목: "{opts.window_title}" · 저장된 위치 '
                f"({opts.window_x}, {opts.window_y}) / {opts.window_width}×{opts.window_height}"
            )
        else:
            geom_text = f'창 제목: "{opts.window_title}" · 창 위치/크기 자동 기억 대기 중'
        self._geom_label.configure(text=geom_text)

    def _reset_window_geometry(self) -> None:
        self.config_mgr.save_window_geometry(None, None, None, None)
        self._update_geometry_label()
        self._schedule_log("[설정] 저장된 scrcpy 창 위치 및 크기를 초기화했습니다.")

    def _refresh_binary_status(self) -> bool:
        ok, missing = check_required_binaries()
        if ok:
            self._bin_badge.configure(
                text="bin/ 준비됨", fg_color="#064E3B", text_color="#6EE7B7"
            )
            self._bin_warning.pack_forget()
        else:
            self._bin_badge.configure(
                text="bin/ 파일 누락", fg_color="#78350F", text_color="#FDE68A"
            )
            missing_str = ", ".join(missing)
            self._bin_warning_label.configure(
                text=f"공식 scrcpy 릴리즈 파일 누락: {missing_str}\n"
                f"위치: {get_bin_dir()}"
            )
            self._bin_warning.pack(
                fill="x", pady=(0, 8), after=self._root_container.winfo_children()[0]
            )
        return ok

    def _open_bin_folder(self) -> None:
        bin_dir = get_bin_dir()
        bin_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(bin_dir))

    # ------------------------------------------------------------ Device Polling

    def _poll_loop(self) -> None:
        if self._closing:
            return
        self._trigger_device_poll(manual=False)
        self.after(POLL_INTERVAL_MS, self._poll_loop)

    def _trigger_device_poll(self, *, manual: bool) -> None:
        if self._poll_in_flight:
            return
        self._poll_in_flight = True

        def _worker() -> None:
            try:
                devices = self.device_mgr.list_devices(log_command=manual)
                self.after(0, lambda: self._apply_device_list(devices))
            finally:
                self._poll_in_flight = False

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_device_list(self, devices: list[AndroidDevice]) -> None:
        self._refresh_binary_status()
        prev_selected = self._device_var.get()
        self._devices = devices
        self._device_map = {d.display_label: d for d in devices}

        if not devices:
            self._device_menu.configure(values=["연결된 기기 없음"])
            self._device_var.set("연결된 기기 없음")
            self._status_dot.configure(
                text="● 연결된 기기 없음 (USB 연결 또는 무선 연결 필요)",
                text_color=TEXT_MUTED,
            )
            return

        labels = list(self._device_map.keys())
        self._device_menu.configure(values=labels)
        if prev_selected in self._device_map:
            self._device_var.set(prev_selected)
        else:
            self._device_var.set(labels[0])

        self._update_selected_device_status()

    def _on_device_selected(self, _value: str) -> None:
        self._update_selected_device_status()

    def _get_selected_device(self) -> AndroidDevice | None:
        return self._device_map.get(self._device_var.get())

    def _update_selected_device_status(self) -> None:
        device = self._get_selected_device()
        if device is None:
            self._status_dot.configure(text="● 연결된 기기 없음", text_color=TEXT_MUTED)
            return
        if device.is_ready:
            self._status_dot.configure(
                text=f"● 연결됨 ({device.connection_type}) · {device.model}",
                text_color="#34D399",
            )
        else:
            self._status_dot.configure(
                text=f"● 상태 확인 필요 ({device.state}) · 스마트폰에서 디버깅 허용을 확인하세요",
                text_color="#FBBF24",
            )

    # ------------------------------------------------------------ User Actions

    def _on_load_apps_clicked(self) -> None:
        if not self._refresh_binary_status():
            self._schedule_log("[오류] bin/ 폴더에 공식 scrcpy 릴리즈 파일을 먼저 배치하세요.")
            return

        selected = self._get_selected_device()
        if selected is None or not selected.is_ready:
            self._schedule_log("[안내] 먼저 안드로이드 기기를 USB 또는 무선으로 연결하세요.")
            return

        self._load_apps_btn.configure(state="disabled", text="불러오는 중...")

        def _worker() -> None:
            ok, apps, msg = self.device_mgr.list_installed_apps(serial=selected.serial)

            def _done() -> None:
                self._load_apps_btn.configure(state="normal", text="앱 목록 불러오기")
                if ok and apps:
                    AppPickerDialog(self, apps, self._on_app_picked)
                else:
                    self._schedule_log(f"[실패] 앱 목록 조회 실패: {msg}")

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_app_picked(self, app: InstalledApp) -> None:
        self._app_pkg_entry.delete(0, "end")
        self._app_pkg_entry.insert(0, app.package)
        self._on_option_changed()
        self._schedule_log(f"[설정] 실행 대상 앱 지정: {app.name} ({app.package})")

    def _on_pair_clicked(self) -> None:
        ip_port = self._pair_ip_entry.get().strip()
        code = self._pair_code_entry.get().strip()
        if not ip_port or not code:
            self._schedule_log("[안내] 페어링 IP:포트와 6자리 페어링 코드를 모두 입력하세요.")
            return

        self._pair_btn.configure(state="disabled", text="진행 중...")

        def _worker() -> None:
            ok, msg = self.device_mgr.pair_device(ip_port, code)

            def _done() -> None:
                self._pair_btn.configure(state="normal", text="페어링")
                if ok:
                    self.config_mgr.last_pair_ip_port = ip_port
                    self._pair_code_entry.delete(0, "end")
                    self._schedule_log("[성공] 무선 디버깅 페어링이 완료되었습니다.")
                else:
                    self._schedule_log(f"[실패] 페어링 실패: {msg}")

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_connect_clicked(self) -> None:
        ip_port = self._connect_ip_entry.get().strip()
        if not ip_port:
            self._schedule_log("[안내] 연결할 무선 디버깅 IP:포트를 입력하세요.")
            return

        self._connect_btn.configure(state="disabled", text="연결 중...")

        def _worker() -> None:
            ok, msg = self.device_mgr.connect_device(ip_port)

            def _done() -> None:
                self._connect_btn.configure(state="normal", text="무선 연결")
                if ok:
                    self.config_mgr.last_connect_ip_port = ip_port
                    self._schedule_log(
                        f"[성공] 무선 연결 완료 및 config.json 저장 ({ip_port})"
                    )
                    self._trigger_device_poll(manual=False)
                else:
                    self._schedule_log(f"[실패] 무선 연결 실패: {msg}")

            self.after(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_tcpip_clicked(self) -> None:
        if self.device_mgr.is_scrcpy_running:
            self._schedule_log("[안내] 이미 scrcpy가 실행 중입니다. 먼저 중지해주세요.")
            return
        if not self._refresh_binary_status():
            self._schedule_log("[오류] bin/ 폴더에 공식 scrcpy 릴리즈 파일을 먼저 배치하세요.")
            return

        options = self._collect_launch_options()
        self.config_mgr.update_launch_options(options)

        selected = self._get_selected_device()
        usb_device = (
            selected
            if (selected and selected.is_ready and selected.connection_type == "유선")
            else next(
                (d for d in self._devices if d.is_ready and d.connection_type == "유선"),
                None,
            )
        )
        saved_ip = self._connect_ip_entry.get().strip() or self.config_mgr.last_connect_ip_port
        tcpip_target = None if usb_device is not None else (saved_ip or None)

        ok, msg = self.device_mgr.launch_scrcpy(
            options,
            serial=usb_device.serial if usb_device is not None else None,
            tcpip_mode=True,
            tcpip_target=tcpip_target,
        )
        if not ok:
            self._schedule_log(f"[실패] {msg}")

    def _on_launch_clicked(self) -> None:
        if self.device_mgr.is_scrcpy_running:
            self.device_mgr.stop_scrcpy()
            return

        if not self._refresh_binary_status():
            self._schedule_log("[오류] bin/ 폴더에 공식 scrcpy 릴리즈 파일을 먼저 배치하세요.")
            return

        options = self._collect_launch_options()
        self.config_mgr.update_launch_options(options)

        selected = self._get_selected_device()
        serial = selected.serial if selected and selected.is_ready else None

        if self.device_mgr.is_device_locked(serial):
            self._status_dot.configure(
                text="● 스마트폰이 잠겨 있습니다! 잠금을 먼저 풀어야 터치가 작동합니다",
                text_color="#FBBF24",
            )
            self._schedule_log(
                "[주의] 스마트폰이 잠금 상태입니다. 잠금을 해제해야 PC에서 터치가 정상 작동합니다."
            )

        ok, msg = self.device_mgr.launch_scrcpy(options, serial=serial)
        if not ok:
            self._schedule_log(f"[실패] {msg}")

    # ------------------------------------------------------------ Callbacks

    def _schedule_log(self, message: str) -> None:
        if self._closing:
            return
        self.after(0, lambda: self._console.append_line(message))

    def _schedule_scrcpy_state(self, running: bool) -> None:
        if self._closing:
            return
        self.after(0, lambda: self._apply_scrcpy_state(running))

    def _apply_scrcpy_state(self, running: bool) -> None:
        if running:
            self._launch_btn.configure(
                text="■  실행 중지 (scrcpy 종료)",
                fg_color=ACCENT_RED,
                hover_color=ACCENT_RED_HOVER,
            )
            self._tcpip_btn.configure(state="disabled")
            self._show_scrcpy_toolbar()
        else:
            self._close_scrcpy_toolbar()
            self._launch_btn.configure(
                text="▶  포켓몬 챔피언스 실행 (scrcpy)",
                fg_color=ACCENT_GREEN,
                hover_color=ACCENT_GREEN_HOVER,
            )
            self._tcpip_btn.configure(state="normal")
            self._trigger_device_poll(manual=False)

    def _show_scrcpy_toolbar(self) -> None:
        self._close_scrcpy_toolbar()
        opts = self._collect_launch_options()
        self._game_window = UnifiedGameWindow(
            self,
            scrcpy_title=opts.window_title,
            config_mgr=self.config_mgr,
            always_on_top=opts.always_on_top,
            auto_open_calc=opts.auto_open_calc,
            on_log=self._schedule_log,
            on_request_stop=self.device_mgr.stop_scrcpy,
        )

    def _close_scrcpy_toolbar(self) -> None:
        if self._game_window is not None:
            self._game_window.close()
            self._game_window = None

    def _schedule_save_geometry(self, x: int, y: int, width: int, height: int) -> None:
        if self._closing:
            return

        def _save() -> None:
            self.config_mgr.save_window_geometry(x, y, width, height)
            self._update_geometry_label()
            self._console.append_line(
                f"[설정] scrcpy 창 위치/크기 저장됨: ({x}, {y}) {width}x{height}"
            )

        self.after(0, _save)

    def _on_console_toggled(self, expanded: bool) -> None:
        self.config_mgr.console_expanded = expanded
        self._fit_window_height()

    def _on_close(self) -> None:
        self._closing = True
        opts = self._collect_launch_options()
        was_running = self.device_mgr.is_scrcpy_running
        self._close_scrcpy_toolbar()
        self.device_mgr.stop_scrcpy(force_stop=opts.close_app_on_exit)
        if not was_running and opts.close_app_on_exit and opts.target_app_package:
            selected = self._get_selected_device()
            if selected is not None and selected.is_ready:
                self.device_mgr.force_stop_app(
                    opts.target_app_package, serial=selected.serial
                )
        self.destroy()
