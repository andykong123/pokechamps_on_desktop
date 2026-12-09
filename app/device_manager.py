"""Local subprocess manager for official adb.exe and scrcpy.exe binaries."""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.paths import get_adb_path, get_scrcpy_path
from app.presets import LaunchOptions, build_scrcpy_args

LogCallback = Callable[[str], None]
StateCallback = Callable[[bool], None]
GeometryCallback = Callable[[int, int, int, int], None]

_WIRELESS_SERIAL_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}:\d+$")
_CONNECTED_TCPIP_RE = re.compile(r"Connected to\s+(\d{1,3}(?:\.\d{1,3}){3}:\d+)")
_APP_LINE_RE = re.compile(r"^\s*([*-])\s+(.+?)\s+([a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)+)\s*$")
_POKEMON_KEYWORDS = ("pokemon", "pokémon", "포켓몬", "champions", "챔피언")


def is_windows_native_crash_exit_code(exit_code: int) -> bool:
    """Return True for Windows NTSTATUS native crash codes (e.g. 0xC0000094 divide-by-zero)."""
    unsigned = int(exit_code) & 0xFFFFFFFF
    return 0xC0000000 <= unsigned <= 0xCFFFFFFF


def build_hwdec_fallback_cmd(
    cmd: list[str], *, connected_tcpip: str | None = None
) -> list[str]:
    """Build a software-decoding (--hwdec=disabled) retry command after a D3D11VA startup crash."""
    out: list[str] = []
    i = 0
    while i < len(cmd):
        arg = cmd[i]
        if connected_tcpip:
            if arg == "--tcpip" or arg.startswith("--tcpip="):
                i += 1
                continue
            if arg == "-s" and i + 1 < len(cmd):
                i += 2
                continue
        if arg.startswith("--hwdec="):
            i += 1
            continue
        out.append(arg)
        i += 1

    if connected_tcpip and out:
        out = [out[0], "-s", connected_tcpip, *out[1:]]

    out.append("--hwdec=disabled")
    return out


@dataclass(frozen=True)
class InstalledApp:
    name: str
    package: str
    is_system: bool

    @property
    def display_label(self) -> str:
        prefix = "[시스템] " if self.is_system else ""
        return f"{prefix}{self.name}  ({self.package})"


def parse_scrcpy_list_apps_output(output: str) -> list[InstalledApp]:
    """Parse `scrcpy --list-apps` stdout into InstalledApp entries."""
    apps: list[InstalledApp] = []
    for raw_line in output.splitlines():
        match = _APP_LINE_RE.match(raw_line)
        if not match:
            continue
        marker, name, package = match.groups()
        apps.append(
            InstalledApp(
                name=name.strip(),
                package=package.strip(),
                is_system=(marker == "*"),
            )
        )

    def _sort_key(item: InstalledApp) -> tuple[int, int, str]:
        haystack = f"{item.name} {item.package}".lower()
        is_poke = 0 if any(k in haystack for k in _POKEMON_KEYWORDS) else 1
        sys_rank = 1 if item.is_system else 0
        return (is_poke, sys_rank, item.name.lower())

    apps.sort(key=_sort_key)
    return apps


@dataclass(frozen=True)
class AndroidDevice:
    serial: str
    state: str
    connection_type: str  # "무선" or "유선"
    model: str

    @property
    def is_ready(self) -> bool:
        return self.state == "device"

    @property
    def display_label(self) -> str:
        status_suffix = "" if self.is_ready else f" [{self.state}]"
        return f"[{self.connection_type}] {self.model} ({self.serial}){status_suffix}"


def _subprocess_creation_flags() -> int:
    if sys.platform == "win32":
        return subprocess.CREATE_NO_WINDOW
    return 0


def parse_adb_devices_output(output: str) -> list[AndroidDevice]:
    """Parse `adb devices -l` stdout into structured AndroidDevice entries."""
    devices: list[AndroidDevice] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        kv_tokens = parts[2:]

        model = ""
        for token in kv_tokens:
            if token.startswith("model:"):
                model = token.split(":", 1)[1].replace("_", " ")
                break
        if not model:
            model = "Unknown Android"

        is_wireless = bool(
            _WIRELESS_SERIAL_RE.match(serial)
            or "_adb-tls-connect" in serial
            or serial.endswith("._tcp")
        )
        conn_type = "무선" if is_wireless else "유선"
        devices.append(
            AndroidDevice(
                serial=serial,
                state=state,
                connection_type=conn_type,
                model=model,
            )
        )
    return devices


def get_window_rect_by_title(window_title: str) -> tuple[int, int, int, int] | None:
    """Query a Windows top-level window's (x, y, width, height) using Win32 API."""
    if sys.platform != "win32" or not window_title:
        return None
    try:
        user32 = ctypes.windll.user32
        hwnd = user32.FindWindowW(None, window_title)
        if not hwnd:
            return None
        if user32.IsIconic(hwnd):
            return None
        rect = ctypes.wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if rect.left <= -30000 or rect.top <= -30000 or width < 160 or height < 160:
            return None
        return (int(rect.left), int(rect.top), int(width), int(height))
    except OSError:
        return None


class DeviceManager:
    """Runs local adb.exe and scrcpy.exe commands with real-time log streaming."""

    def __init__(
        self,
        on_log: LogCallback | None = None,
        on_scrcpy_state_change: StateCallback | None = None,
        on_window_geometry: GeometryCallback | None = None,
        adb_path: Path | None = None,
        scrcpy_path: Path | None = None,
    ) -> None:
        self._on_log = on_log
        self._on_scrcpy_state_change = on_scrcpy_state_change
        self._on_window_geometry = on_window_geometry
        self.adb_path = adb_path or get_adb_path()
        self.scrcpy_path = scrcpy_path or get_scrcpy_path()

        self._scrcpy_proc: subprocess.Popen[str] | None = None
        self._scrcpy_lock = threading.Lock()
        self._last_tracked_rect: tuple[int, int, int, int] | None = None
        self._last_serial: str | None = None
        self._last_package: str = ""
        self._last_close_app_on_exit: bool = True
        self._stop_requested: bool = False

    def _log(self, message: str) -> None:
        if self._on_log:
            self._on_log(message)

    def _format_cmd(self, args: list[str]) -> str:
        return subprocess.list2cmdline(args)

    @property
    def is_scrcpy_running(self) -> bool:
        with self._scrcpy_lock:
            return self._scrcpy_proc is not None and self._scrcpy_proc.poll() is None

    def run_adb(
        self,
        adb_args: list[str],
        *,
        log_command: bool = True,
        timeout: int = 15,
    ) -> tuple[int, str]:
        """Execute a short-lived local adb command and return (returncode, combined_output)."""
        if not self.adb_path.exists():
            msg = f"[오류] adb.exe를 찾을 수 없습니다: {self.adb_path}"
            if log_command:
                self._log(msg)
            return (1, msg)

        cmd = [str(self.adb_path), *adb_args]
        if log_command:
            self._log(f"$ {self._format_cmd(cmd)}")

        try:
            completed = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                creationflags=_subprocess_creation_flags(),
            )
            output = (completed.stdout or "").strip()
            if log_command and output:
                for line in output.splitlines():
                    self._log(f"  {line}")
            return (completed.returncode, output)
        except subprocess.TimeoutExpired:
            msg = f"[오류] 명령 실행 시간 초과 ({timeout}초): {' '.join(adb_args)}"
            if log_command:
                self._log(msg)
            return (124, msg)
        except OSError as exc:
            msg = f"[오류] adb 실행 실패: {exc}"
            if log_command:
                self._log(msg)
            return (1, msg)

    def list_devices(self, *, log_command: bool = False) -> list[AndroidDevice]:
        """Query connected Android devices via `adb devices -l`."""
        rc, output = self.run_adb(["devices", "-l"], log_command=log_command, timeout=10)
        if rc != 0:
            return []
        return parse_adb_devices_output(output)

    def pair_device(self, ip_port: str, pairing_code: str) -> tuple[bool, str]:
        """Pair with an Android 11+ device via `adb pair <ip:port> <code>`."""
        target = ip_port.strip()
        code = pairing_code.strip()
        if not target or not code:
            return (False, "페어링 IP:포트와 6자리 코드를 모두 입력해주세요.")

        rc, output = self.run_adb(["pair", target, code], log_command=True, timeout=20)
        lowered = output.lower()
        success = rc == 0 and ("successfully paired" in lowered or "paired" in lowered)
        return (success, output or ("페어링 완료" if success else "페어링 실패"))

    def connect_device(self, ip_port: str) -> tuple[bool, str]:
        """Connect to a wireless Android device via `adb connect <ip:port>`."""
        target = ip_port.strip()
        if not target:
            return (False, "연결할 IP:포트를 입력해주세요.")

        rc, output = self.run_adb(["connect", target], log_command=True, timeout=15)
        lowered = output.lower()
        success = rc == 0 and (
            "connected to" in lowered or "already connected" in lowered
        )
        return (success, output or ("무선 연결 완료" if success else "무선 연결 실패"))

    def disconnect_device(self, target: str) -> tuple[bool, str]:
        """Disconnect a wireless ADB target."""
        rc, output = self.run_adb(["disconnect", target.strip()], log_command=True, timeout=10)
        return (rc == 0, output)

    def force_stop_app(
        self, package: str, serial: str | None = None
    ) -> tuple[bool, str]:
        """Force-stop an Android app on the connected device via `adb shell am force-stop`."""
        pkg = package.strip()
        if not pkg:
            return (False, "패키지명이 비어 있습니다.")
        args = (["-s", serial] if serial else []) + ["shell", "am", "force-stop", pkg]
        rc, output = self.run_adb(args, log_command=True, timeout=4)
        return (rc == 0, output)

    def is_device_locked(self, serial: str | None = None) -> bool:
        """Check via ADB whether the Android keyguard/lockscreen is currently active."""
        args = (["-s", serial] if serial else []) + ["shell", "dumpsys", "window"]
        rc, output = self.run_adb(args, log_command=False, timeout=5)
        if rc != 0:
            return False
        return (
            "mDreamingLockscreen=true" in output
            or "isStatusBarKeyguard=true" in output
            or "mShowingLockscreen=true" in output
        )

    def list_installed_apps(
        self, serial: str | None = None
    ) -> tuple[bool, list[InstalledApp], str]:
        """Query installed Android apps via `scrcpy --list-apps`."""
        if not self.scrcpy_path.exists():
            msg = f"[오류] scrcpy.exe를 찾을 수 없습니다: {self.scrcpy_path}"
            self._log(msg)
            return (False, [], msg)

        cmd: list[str] = [str(self.scrcpy_path)]
        if serial:
            cmd.extend(["-s", serial])
        cmd.append("--list-apps")
        self._log(f"$ {self._format_cmd(cmd)}")

        try:
            completed = subprocess.run(
                cmd,
                cwd=str(self.scrcpy_path.parent),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                creationflags=_subprocess_creation_flags(),
            )
            output = (completed.stdout or "").strip()
            apps = parse_scrcpy_list_apps_output(output)
            if apps:
                self._log(f"  [완료] 설치된 앱 {len(apps)}개를 불러왔습니다.")
                return (True, apps, f"{len(apps)}개 앱 로드 완료")
            if output:
                for line in output.splitlines()[-6:]:
                    self._log(f"  {line}")
            return (False, [], output or "앱 목록을 불러오지 못했습니다.")
        except subprocess.TimeoutExpired:
            msg = "[오류] 앱 목록 조회 시간 초과 (30초)"
            self._log(msg)
            return (False, [], msg)
        except OSError as exc:
            msg = f"[오류] scrcpy --list-apps 실행 실패: {exc}"
            self._log(msg)
            return (False, [], msg)

    def launch_scrcpy(
        self,
        options: LaunchOptions,
        *,
        serial: str | None = None,
        tcpip_mode: bool = False,
        tcpip_target: str | None = None,
    ) -> tuple[bool, str]:
        """Spawn scrcpy.exe in the background and stream its stdout/stderr."""
        if not self.scrcpy_path.exists():
            msg = f"[오류] scrcpy.exe를 찾을 수 없습니다: {self.scrcpy_path}"
            self._log(msg)
            return (False, msg)

        with self._scrcpy_lock:
            if self._scrcpy_proc is not None and self._scrcpy_proc.poll() is None:
                return (False, "scrcpy가 이미 실행 중입니다.")

            cmd = build_scrcpy_args(
                str(self.scrcpy_path),
                options,
                serial=serial,
                tcpip_mode=tcpip_mode,
                tcpip_target=tcpip_target,
            )
            self._log(f"$ {self._format_cmd(cmd)}")

            try:
                proc = subprocess.Popen(
                    cmd,
                    cwd=str(self.scrcpy_path.parent),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=_subprocess_creation_flags(),
                )
            except OSError as exc:
                msg = f"[오류] scrcpy 실행 실패: {exc}"
                self._log(msg)
                return (False, msg)

            self._scrcpy_proc = proc
            self._last_tracked_rect = None
            self._last_serial = serial
            self._last_package = options.target_app_package.strip()
            self._last_close_app_on_exit = options.close_app_on_exit
            self._stop_requested = False

        if self._on_scrcpy_state_change:
            self._on_scrcpy_state_change(True)

        reader_thread = threading.Thread(
            target=self._watch_scrcpy_process,
            args=(proc, options.window_title, list(cmd)),
            daemon=True,
        )
        reader_thread.start()
        return (True, "scrcpy 실행 시작")

    def _watch_scrcpy_process(
        self,
        proc: subprocess.Popen[str],
        window_title: str,
        cmd: list[str],
    ) -> None:
        stop_tracking = threading.Event()
        tracker_thread = threading.Thread(
            target=self._track_window_geometry,
            args=(window_title, stop_tracking),
            daemon=True,
        )
        tracker_thread.start()

        current_proc = proc
        current_cmd = cmd
        fallback_attempted = False
        try:
            while True:
                started_at = time.monotonic()
                connected_tcpip: str | None = None
                if current_proc.stdout is not None:
                    for line in current_proc.stdout:
                        cleaned = line.rstrip("\r\n")
                        if cleaned:
                            self._log(f"  {cleaned}")
                            m_tcp = _CONNECTED_TCPIP_RE.search(cleaned)
                            if m_tcp:
                                connected_tcpip = m_tcp.group(1)
                rc = current_proc.wait()
                self._log(f"[scrcpy 종료] exit code={rc}")

                elapsed = time.monotonic() - started_at
                should_retry = (
                    not fallback_attempted
                    and not self._stop_requested
                    and elapsed <= 15.0
                    and is_windows_native_crash_exit_code(rc)
                    and "--hwdec=disabled" not in current_cmd
                )
                if not should_retry:
                    break

                fallback_attempted = True
                retry_cmd = build_hwdec_fallback_cmd(
                    current_cmd, connected_tcpip=connected_tcpip
                )
                self._log(
                    f"[자동 복구] 하드웨어 디코더 초기화 충돌(0x{rc & 0xFFFFFFFF:08X}) 감지 → "
                    "소프트웨어 디코딩(--hwdec=disabled)으로 즉시 재실행합니다."
                )
                self._log(f"$ {self._format_cmd(retry_cmd)}")
                try:
                    retry_proc = subprocess.Popen(
                        retry_cmd,
                        cwd=str(self.scrcpy_path.parent),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        creationflags=_subprocess_creation_flags(),
                    )
                except OSError as exc:
                    self._log(f"[자동 복구 실패] scrcpy 재실행 오류: {exc}")
                    break

                with self._scrcpy_lock:
                    if self._scrcpy_proc is current_proc:
                        self._scrcpy_proc = retry_proc
                    if connected_tcpip:
                        self._last_serial = connected_tcpip
                current_proc = retry_proc
                current_cmd = retry_cmd
        finally:
            stop_tracking.set()
            tracker_thread.join(timeout=1.0)
            final_rect = self._last_tracked_rect
            with self._scrcpy_lock:
                if self._scrcpy_proc is current_proc:
                    self._scrcpy_proc = None
            if final_rect and self._on_window_geometry:
                self._on_window_geometry(*final_rect)
            if self._on_scrcpy_state_change:
                self._on_scrcpy_state_change(False)

    def _track_window_geometry(
        self, window_title: str, stop_event: threading.Event
    ) -> None:
        """Periodically record the scrcpy window position & size while open."""
        while not stop_event.wait(1.0):
            rect = get_window_rect_by_title(window_title)
            if rect is not None:
                self._last_tracked_rect = rect

    def stop_scrcpy(self, *, force_stop: bool | None = None) -> None:
        """Gracefully stop the running scrcpy process and optionally force-stop the app."""
        with self._scrcpy_lock:
            self._stop_requested = True
            proc = self._scrcpy_proc
            serial = self._last_serial
            package = self._last_package
            should_force_stop = (
                self._last_close_app_on_exit if force_stop is None else force_stop
            )

        if proc is not None and proc.poll() is None:
            self._log("[알림] scrcpy 종료 요청 중...")
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
            except OSError:
                pass

        if should_force_stop and package:
            self._log(f"[알림] 스마트폰에서 앱 종료 중: {package}")
            self.force_stop_app(package, serial=serial)
