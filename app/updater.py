"""Lightweight self-updater using GitHub raw version.json + SHA-256 verified zip."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

APP_VERSION = "1.1.12"
VERSION_JSON_URL = (
    "https://raw.githubusercontent.com/andykong123/pokechamps_on_desktop/"
    "main/releases/version.json"
)
DEFAULT_DOWNLOAD_URL = (
    "https://github.com/andykong123/pokechamps_on_desktop/"
    "raw/main/releases/PokeChampsLauncher_Windows.zip"
)


@dataclass(frozen=True)
class UpdateInfo:
    latest_version: str
    download_url: str
    sha256: str
    notes: str
    has_update: bool


def parse_version_tuple(version_str: str) -> tuple[int, ...]:
    """Parse a semantic version string like 'v1.2.3' into (1, 2, 3)."""
    cleaned = version_str.strip().lstrip("vV")
    parts: list[int] = []
    for token in cleaned.split("."):
        digits = "".join(ch for ch in token if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) if parts else (0,)


def is_newer_version(latest: str, current: str = APP_VERSION) -> bool:
    """Return True if latest > current using numeric tuple comparison."""
    a = parse_version_tuple(latest)
    b = parse_version_tuple(current)
    max_len = max(len(a), len(b))
    a_pad = a + (0,) * (max_len - len(a))
    b_pad = b + (0,) * (max_len - len(b))
    return a_pad > b_pad


def check_for_update(
    *,
    current_version: str = APP_VERSION,
    version_url: str = VERSION_JSON_URL,
    timeout: int = 8,
) -> tuple[bool, UpdateInfo | None, str]:
    """Fetch remote version.json from GitHub and compare against current_version."""
    try:
        req = urllib.request.Request(
            version_url,
            headers={"User-Agent": f"PokeChampsLauncher/{current_version}"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        latest = str(data.get("version", "")).strip()
        if not latest:
            return (False, None, "원격 버전 정보가 비어 있습니다.")
        url = str(data.get("download_url", DEFAULT_DOWNLOAD_URL)).strip()
        sha = str(data.get("sha256", "")).strip().lower()
        notes = str(data.get("notes", "")).strip()
        info = UpdateInfo(
            latest_version=latest,
            download_url=url,
            sha256=sha,
            notes=notes,
            has_update=is_newer_version(latest, current_version),
        )
        return (True, info, "최신 버전 확인 완료")
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as exc:
        return (False, None, f"업데이트 확인 실패: {exc}")


def download_and_prepare_update(
    info: UpdateInfo,
    *,
    on_progress: Callable[[float, float], None] | None = None,
) -> tuple[bool, Path | None, str]:
    """Download the release zip, verify SHA-256 (if provided), and extract new .exe."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="pokechamps_upd_"))
    zip_path = tmp_dir / "update.zip"

    try:
        req = urllib.request.Request(
            info.download_url,
            headers={"User-Agent": f"PokeChampsLauncher/{APP_VERSION}"},
        )
        hasher = hashlib.sha256()
        with urllib.request.urlopen(req, timeout=60) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            with zip_path.open("wb") as out_f:
                while True:
                    chunk = resp.read(256 * 1024)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    hasher.update(chunk)
                    downloaded += len(chunk)
                    if on_progress:
                        on_progress(downloaded / (1024 * 1024), total / (1024 * 1024))

        if info.sha256 and hasher.hexdigest().lower() != info.sha256.lower():
            return (False, None, "다운로드 파일 무결성(SHA-256) 검증에 실패했습니다.")

        new_exe = tmp_dir / "PokeChampsLauncher_new.exe"
        with zipfile.ZipFile(zip_path, "r") as zf:
            exe_member = next(
                (n for n in zf.namelist() if n.lower().endswith("pokechampslauncher.exe")),
                None,
            )
            if not exe_member:
                return (False, None, "압축 파일에서 PokeChampsLauncher.exe를 찾지 못했습니다.")
            with zf.open(exe_member) as src, new_exe.open("wb") as dst:
                dst.write(src.read())

        try:
            zip_path.unlink(missing_ok=True)
        except OSError:
            pass
        return (True, new_exe, "업데이트 다운로드 및 검증 완료")
    except (urllib.error.URLError, TimeoutError, OSError, zipfile.BadZipFile) as exc:
        return (False, None, f"업데이트 다운로드 실패: {exc}")


def _build_clean_relaunch_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Strip PyInstaller --onefile _PYI_*/_MEIPASS* vars so relaunched .exe unpacks cleanly."""
    src = os.environ if base_env is None else base_env
    clean: dict[str, str] = {}
    meipass = getattr(sys, "_MEIPASS", "") or ""
    meipass_norm = os.path.normcase(os.path.normpath(meipass)) if meipass else ""
    skip_exact = {"_MEIPASS2", "TCL_LIBRARY", "TK_LIBRARY", "PYTHONHOME", "PYTHONPATH"}

    for key, val in src.items():
        ku = key.upper()
        if ku.startswith("_PYI_") or ku.startswith("_MEIPASS") or ku in skip_exact:
            continue
        if ku == "PATH":
            parts = []
            for p in val.split(os.pathsep):
                p_norm = os.path.normcase(os.path.normpath(p)) if p else ""
                if meipass_norm and p_norm == meipass_norm:
                    continue
                if "\\_mei" in p_norm or "/_mei" in p_norm:
                    continue
                parts.append(p)
            clean[key] = os.pathsep.join(parts)
        else:
            clean[key] = val
    return clean


def apply_update_and_restart(new_exe_path: Path) -> tuple[bool, str]:
    """Spawn a detached PowerShell helper to swap the running .exe and relaunch it."""
    if not getattr(sys, "frozen", False):
        return (False, "개발 모드(python main.py)에서는 자동 교체를 건너뜁니다. (.exe 빌드에서 동작)")

    target_exe = Path(sys.executable).resolve()
    pid = os.getpid()

    ps_script = new_exe_path.parent / "apply_update.ps1"
    # Escape single quotes for PowerShell single-quoted string literals
    src_ps = str(new_exe_path).replace("'", "''")
    dst_ps = str(target_exe).replace("'", "''")
    dir_ps = str(target_exe.parent).replace("'", "''")
    script_body = f"""$ErrorActionPreference = 'Stop'
$pidToWait = {pid}
for ($i = 0; $i -lt 40; $i++) {{
    if (-not (Get-Process -Id $pidToWait -ErrorAction SilentlyContinue)) {{ break }}
    Start-Sleep -Milliseconds 250
}}
# PyInstaller --onefile parent bootloader may briefly hold the .exe lock; retry up to 8s
$copied = $false
for ($i = 0; $i -lt 32; $i++) {{
    try {{
        Copy-Item -Force -LiteralPath '{src_ps}' -Destination '{dst_ps}' -ErrorAction Stop
        $copied = $true
        break
    }} catch {{
        Start-Sleep -Milliseconds 250
    }}
}}
if ($copied) {{
    Get-ChildItem Env:_PYI_* -ErrorAction SilentlyContinue | Remove-Item -ErrorAction SilentlyContinue
    Get-ChildItem Env:_MEIPASS* -ErrorAction SilentlyContinue | Remove-Item -ErrorAction SilentlyContinue
    Start-Process -FilePath '{dst_ps}' -WorkingDirectory '{dir_ps}'
    Remove-Item -Force -LiteralPath '{src_ps}' -ErrorAction SilentlyContinue
}}
"""
    # UTF-8 with BOM is mandatory so Windows PowerShell 5.1 reads Korean paths (e.g. 바탕 화면) cleanly!
    ps_script.write_text(script_body, encoding="utf-8-sig")

    try:
        # IMPORTANT: Never combine CREATE_NO_WINDOW with DETACHED_PROCESS —
        # on Windows GUI (pythonw / PyInstaller --windowed) apps, combining them
        # causes powershell.exe to exit immediately with rc=0 without running the script!
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        subprocess.Popen(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-WindowStyle",
                "Hidden",
                "-File",
                str(ps_script),
            ],
            env=_build_clean_relaunch_env(),
            close_fds=True,
            creationflags=flags,
        )
        return (True, "업데이터 실행 완료 — 런처를 재시작합니다.")
    except OSError as exc:
        return (False, f"업데이터 실행 실패: {exc}")
