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


@dataclass(frozen=True)
class VirtualDisplayPreset:
    key: str
    label: str
    spec: str  # Empty string means bare --new-display (device default)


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

VIRTUAL_DISPLAY_PRESETS: dict[str, VirtualDisplayPreset] = {
    "fhd_landscape": VirtualDisplayPreset(
        key="fhd_landscape",
        label="1920x1080 (FHD 가로)",
        spec="1920x1080/420",
    ),
    "hd_plus_landscape": VirtualDisplayPreset(
        key="hd_plus_landscape",
        label="1600x900 (가로)",
        spec="1600x900/360",
    ),
    "hd_landscape": VirtualDisplayPreset(
        key="hd_landscape",
        label="1280x720 (HD 가로)",
        spec="1280x720/300",
    ),
    "device_default": VirtualDisplayPreset(
        key="device_default",
        label="기기 기본 해상도",
        spec="",
    ),
}

DISPLAY_MODE_VIRTUAL = "virtual_display"
DISPLAY_MODE_MIRROR = "mirror"

DEFAULT_PRESET_KEY = "wireless_60"
DEFAULT_VIRTUAL_DISPLAY_KEY = "fhd_landscape"
DEFAULT_APP_PACKAGE = "jp.pokemon.pokemonchampions"
DEFAULT_WINDOW_TITLE = "Pokemon Champions PC"


@dataclass
class LaunchOptions:
    preset: str = DEFAULT_PRESET_KEY
    display_mode: str = DISPLAY_MODE_VIRTUAL
    virtual_display_size: str = DEFAULT_VIRTUAL_DISPLAY_KEY
    target_app_package: str = DEFAULT_APP_PACKAGE
    close_app_on_exit: bool = True
    korean_keyboard_uhid: bool = True
    auto_open_calc: bool = True
    block_mouse_shortcuts: bool = True
    turn_screen_off: bool = True
    stay_awake: bool = True
    enable_audio: bool = True
    hardware_decoding: bool = True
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
            if serial:
                args.extend(["-s", serial])
            args.append("--tcpip")
    elif serial:
        args.extend(["-s", serial])

    # Always launch in independent virtual display mode (--new-display)
    vd_preset = VIRTUAL_DISPLAY_PRESETS.get(
        options.virtual_display_size,
        VIRTUAL_DISPLAY_PRESETS[DEFAULT_VIRTUAL_DISPLAY_KEY],
    )
    if vd_preset.spec:
        args.append(f"--new-display={vd_preset.spec}")
    else:
        args.append("--new-display")

    if not options.close_app_on_exit:
        args.append("--no-vd-destroy-content")

    pkg = options.target_app_package.strip()
    if pkg:
        args.append(f"--start-app={pkg}")

    args.append(f"--max-fps={preset.max_fps}")
    args.append(f"--video-bit-rate={preset.video_bit_rate}")

    if not options.hardware_decoding:
        args.append("--hwdec=disabled")

    # Ignore accidental right/middle/side clicks (Back/Home); Shift+click still works.
    if options.block_mouse_shortcuts:
        args.append("--mouse-bind=----:bhsn")

    # Never forward hover-only mouse motion (prevents Samsung DeX taskbar from popping up
    # when hovering on the bottom black letterbox bar of the scrcpy window).
    args.append("--no-mouse-hover")

    # Emulate physical HID keyboard so Android's Korean IME works (Hangul/English).
    if options.korean_keyboard_uhid:
        args.append("--keyboard=uhid")

    # Turns off the physical display panel without triggering Android lockscreen.
    if options.turn_screen_off:
        args.append("--turn-screen-off")

    # --stay-awake works when plugged in; --screen-off-timeout also protects wireless sessions
    # (6 hours while scrcpy is running; scrcpy automatically restores the phone's original timeout on exit).
    if options.stay_awake:
        args.append("--stay-awake")
        args.append("--screen-off-timeout=21600")

    if not options.enable_audio:
        args.append("--no-audio")

    if options.always_on_top:
        args.append("--always-on-top")

    title = (options.window_title or DEFAULT_WINDOW_TITLE).strip()
    args.append(f"--window-title={title}")
    args.append("--window-borderless")

    if options.window_x is not None:
        args.append(f"--window-x={int(options.window_x)}")
    if options.window_y is not None:
        args.append(f"--window-y={int(options.window_y)}")
    if options.window_width is not None and options.window_width >= 160:
        args.append(f"--window-width={int(options.window_width)}")
    if options.window_height is not None and options.window_height >= 160:
        args.append(f"--window-height={int(options.window_height)}")

    return args
