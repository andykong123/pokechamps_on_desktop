"""Path resolution for both development runs and PyInstaller one-file builds."""

from __future__ import annotations

import sys
from pathlib import Path


def get_app_dir() -> Path:
    """Return the directory containing the executable (frozen) or project root (dev)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_bin_dir() -> Path:
    """Return the local bin/ directory where official scrcpy & adb binaries reside."""
    return get_app_dir() / "bin"


def get_adb_path() -> Path:
    """Return path to local adb.exe."""
    return get_bin_dir() / "adb.exe"


def get_scrcpy_path() -> Path:
    """Return path to local scrcpy.exe."""
    return get_bin_dir() / "scrcpy.exe"


def get_config_path() -> Path:
    """Return path to local config.json next to the launcher."""
    return get_app_dir() / "config.json"


def get_icon_path() -> Path:
    """Return path to bundled app_icon.ico in both dev and PyInstaller builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app" / "data" / "app_icon.ico"
    return Path(__file__).resolve().parent / "data" / "app_icon.ico"


def check_required_binaries() -> tuple[bool, list[str]]:
    """Verify that required official scrcpy release binaries exist in bin/."""
    required = ["adb.exe", "scrcpy.exe", "scrcpy-server"]
    bin_dir = get_bin_dir()
    missing = [name for name in required if not (bin_dir / name).exists()]
    return (len(missing) == 0, missing)
