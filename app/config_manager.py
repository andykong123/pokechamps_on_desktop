"""Local config.json persistence manager (zero network usage)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from app.ocr_scanner import DEFAULT_OPPONENT_ROI, DEFAULT_PLAYER_ROI
from app.paths import get_config_path
from app.presets import (
    DEFAULT_APP_PACKAGE,
    DEFAULT_PRESET_KEY,
    DEFAULT_VIRTUAL_DISPLAY_KEY,
    DEFAULT_WINDOW_TITLE,
    DISPLAY_MODE_VIRTUAL,
    LaunchOptions,
)

DEFAULT_CONFIG: dict[str, Any] = {
    "wireless": {
        "last_connect_ip_port": "",
        "last_pair_ip_port": "",
    },
    "launch_options": {
        "preset": DEFAULT_PRESET_KEY,
        "display_mode": DISPLAY_MODE_VIRTUAL,
        "virtual_display_size": DEFAULT_VIRTUAL_DISPLAY_KEY,
        "target_app_package": DEFAULT_APP_PACKAGE,
        "close_app_on_exit": True,
        "korean_keyboard_uhid": True,
        "auto_open_calc": True,
        "block_mouse_shortcuts": True,
        "turn_screen_off": True,
        "stay_awake": True,
        "enable_audio": True,
        "hardware_decoding": True,
        "always_on_top": False,
        "window_title": DEFAULT_WINDOW_TITLE,
        "window_x": None,
        "window_y": None,
        "window_width": None,
        "window_height": None,
    },
    "ui": {
        "console_expanded": False,
    },
    "ocr": {
        "opponent_roi": DEFAULT_OPPONENT_ROI,
        "player_roi": DEFAULT_PLAYER_ROI,
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge override into a copy of base, preserving default keys."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


class ConfigManager:
    """Reads and writes local config.json safely."""

    def __init__(self, config_path: Path | None = None) -> None:
        self.path = config_path or get_config_path()
        self.data: dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)
        self.load()

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            self.data = copy.deepcopy(DEFAULT_CONFIG)
            return self.data
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self.data = _deep_merge(DEFAULT_CONFIG, raw)
            else:
                self.data = copy.deepcopy(DEFAULT_CONFIG)
        except (OSError, json.JSONDecodeError):
            self.data = copy.deepcopy(DEFAULT_CONFIG)
        return self.data

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.path.with_suffix(".json.tmp")
        temp_path.write_text(
            json.dumps(self.data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temp_path.replace(self.path)

    # --- Wireless settings ---

    @property
    def last_connect_ip_port(self) -> str:
        return str(self.data["wireless"].get("last_connect_ip_port", ""))

    @last_connect_ip_port.setter
    def last_connect_ip_port(self, value: str) -> None:
        self.data["wireless"]["last_connect_ip_port"] = value.strip()
        self.save()

    @property
    def last_pair_ip_port(self) -> str:
        return str(self.data["wireless"].get("last_pair_ip_port", ""))

    @last_pair_ip_port.setter
    def last_pair_ip_port(self, value: str) -> None:
        self.data["wireless"]["last_pair_ip_port"] = value.strip()
        self.save()

    # --- Launch options ---

    def get_launch_options(self) -> LaunchOptions:
        opts = self.data["launch_options"]
        return LaunchOptions(
            preset=str(opts.get("preset", DEFAULT_PRESET_KEY)),
            display_mode=str(opts.get("display_mode", DISPLAY_MODE_VIRTUAL)),
            virtual_display_size=str(
                opts.get("virtual_display_size", DEFAULT_VIRTUAL_DISPLAY_KEY)
            ),
            target_app_package=str(opts.get("target_app_package", DEFAULT_APP_PACKAGE)),
            close_app_on_exit=bool(opts.get("close_app_on_exit", True)),
            korean_keyboard_uhid=bool(opts.get("korean_keyboard_uhid", True)),
            auto_open_calc=bool(opts.get("auto_open_calc", True)),
            block_mouse_shortcuts=bool(opts.get("block_mouse_shortcuts", True)),
            turn_screen_off=bool(opts.get("turn_screen_off", True)),
            stay_awake=bool(opts.get("stay_awake", True)),
            enable_audio=bool(opts.get("enable_audio", True)),
            hardware_decoding=bool(opts.get("hardware_decoding", True)),
            always_on_top=bool(opts.get("always_on_top", False)),
            window_title=str(opts.get("window_title", DEFAULT_WINDOW_TITLE)),
            window_x=opts.get("window_x"),
            window_y=opts.get("window_y"),
            window_width=opts.get("window_width"),
            window_height=opts.get("window_height"),
        )

    def update_launch_options(self, options: LaunchOptions) -> None:
        self.data["launch_options"].update(
            {
                "preset": options.preset,
                "display_mode": options.display_mode,
                "virtual_display_size": options.virtual_display_size,
                "target_app_package": options.target_app_package.strip(),
                "close_app_on_exit": options.close_app_on_exit,
                "korean_keyboard_uhid": options.korean_keyboard_uhid,
                "auto_open_calc": options.auto_open_calc,
                "block_mouse_shortcuts": options.block_mouse_shortcuts,
                "turn_screen_off": options.turn_screen_off,
                "stay_awake": options.stay_awake,
                "enable_audio": options.enable_audio,
                "hardware_decoding": options.hardware_decoding,
                "always_on_top": options.always_on_top,
                "window_title": options.window_title,
                "window_x": options.window_x,
                "window_y": options.window_y,
                "window_width": options.window_width,
                "window_height": options.window_height,
            }
        )
        self.save()

    def save_window_geometry(
        self, x: int | None, y: int | None, width: int | None, height: int | None
    ) -> None:
        self.data["launch_options"]["window_x"] = x
        self.data["launch_options"]["window_y"] = y
        self.data["launch_options"]["window_width"] = width
        self.data["launch_options"]["window_height"] = height
        self.save()

    # --- UI state ---

    @property
    def console_expanded(self) -> bool:
        return bool(self.data["ui"].get("console_expanded", False))

    @console_expanded.setter
    def console_expanded(self, value: bool) -> None:
        self.data["ui"]["console_expanded"] = bool(value)
        self.save()

    # --- OCR ROI settings ---

    def get_ocr_rois(self) -> tuple[list[float], list[float]]:
        ocr = self.data.get("ocr", {})
        opp = ocr.get("opponent_roi", DEFAULT_OPPONENT_ROI)
        plr = ocr.get("player_roi", DEFAULT_PLAYER_ROI)
        if not isinstance(opp, list) or len(opp) != 4:
            opp = list(DEFAULT_OPPONENT_ROI)
        if not isinstance(plr, list) or len(plr) != 4:
            plr = list(DEFAULT_PLAYER_ROI)
        return ([float(v) for v in opp], [float(v) for v in plr])

    def save_ocr_rois(self, opponent_roi: list[float], player_roi: list[float]) -> None:
        self.data.setdefault("ocr", {})
        self.data["ocr"]["opponent_roi"] = [round(float(v), 4) for v in opponent_roi]
        self.data["ocr"]["player_roi"] = [round(float(v), 4) for v in player_roi]
        self.save()
