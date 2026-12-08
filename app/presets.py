"""Pokémon Champions scrcpy presets and CLI argument builder."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class QualityPreset:
    key: str
    label: str
    max_fps: int
    video_bit_rate: str
    description: str


PRESETS: dict[str, QualityPreset] = {
    "high_60": QualityPreset(
        key="high_60",
        label="고화질 60fps (16M)",
        max_fps=60,
        video_bit_rate="16M",
        description="유선 연결 및 고화질 플레이 권장",
    ),
    "wireless_60": QualityPreset(
        key="wireless_60",
        label="무선 안정 60fps (10M)",
        max_fps=60,
        video_bit_rate="10M",
        description="Wi-Fi 무선 디버깅 환경에서 지연 최소화",
    ),
    "high_120": QualityPreset(
        key="high_120",
        label="고주사율 120fps (20M)",
        max_fps=120,
        video_bit_rate="20M",
        description="120Hz 지원 기기 및 유선 USB 권장",
    ),
}

DEFAULT_PRESET_KEY = "high_60"
DEFAULT_WINDOW_TITLE = "Pokemon Champions PC"


@dataclass
class LaunchOptions:
    preset: str = DEFAULT_PRESET_KEY
    turn_screen_off: bool = True
    stay_awake: bool = True
    enable_audio: bool = True
    always_on_top: bool = False
    window_title: str = DEFAULT_WINDOW_TITLE
    window_x: int | None = None
    window_y: int | None = None
    window_width: int | None = None
    window_height: int | None = None


def build_scrcpy_args(
    scrcpy_exe: str,
    options: LaunchOptions,
    serial: str | None = None,
    tcpip_mode: bool = False,
    tcpip_target: str | None = None,
) -> list[str]:
    """Construct the exact scrcpy CLI argument list from launch options."""
    preset = PRESETS.get(options.preset, PRESETS[DEFAULT_PRESET_KEY])
    args: list[str] = [scrcpy_exe]

    if tcpip_mode:
        if tcpip_target:
            args.append(f"--tcpip={tcpip_target}")
        else:
            args.append("--tcpip")
    elif serial:
        args.extend(["-s", serial])

    args.append(f"--max-fps={preset.max_fps}")
    args.append(f"--video-bit-rate={preset.video_bit_rate}")

    if options.turn_screen_off:
        args.append("--turn-screen-off")

    if options.stay_awake:
        args.append("--stay-awake")

    if not options.enable_audio:
        args.append("--no-audio")

    if options.always_on_top:
        args.append("--always-on-top")

    title = (options.window_title or DEFAULT_WINDOW_TITLE).strip()
    args.append(f"--window-title={title}")

    if options.window_x is not None:
        args.append(f"--window-x={int(options.window_x)}")
    if options.window_y is not None:
        args.append(f"--window-y={int(options.window_y)}")
    if options.window_width is not None and options.window_width >= 160:
        args.append(f"--window-width={int(options.window_width)}")
    if options.window_height is not None and options.window_height >= 160:
        args.append(f"--window-height={int(options.window_height)}")

    return args
