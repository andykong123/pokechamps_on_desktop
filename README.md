# Pokémon Champions PC Launcher

[![Platform](https://img.shields.io/badge/Platform-Windows%2011%20(64--bit)-0078D4?style=flat-square&logo=windows)](https://github.com/andykong123/pokechamps_on_desktop)
[![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![scrcpy](https://img.shields.io/badge/scrcpy-v5.0.1%20Local-059669?style=flat-square)](https://github.com/Genymobile/scrcpy)
[![Telemetry](https://img.shields.io/badge/Telemetry-Zero%20Outbound-1E293B?style=flat-square)](#security--privacy)

> ### Windows 바로 실행 파일 다운로드
> 별도 Python 설치 없이 바로 실행할 수 있는 패키징 버전입니다 (`PokeChampsLauncher.exe` + 공식 `scrcpy`/`adb` 포함).
>
> **[⬇️ PokeChampsLauncher_Windows.zip 다운로드 (약 89MB)](https://github.com/andykong123/pokechamps_on_desktop/raw/main/releases/PokeChampsLauncher_Windows.zip)**
>
> 압축 해제 → `PokeChampsLauncher.exe` 실행 → 처음 연결 시 우측 상단 **`? 연결 방법 안내`** 버튼을 따라 USB 또는 무선 디버깅을 연결하세요.

---

안드로이드 스마트폰의 **포켓몬 챔피언스(`jp.pokemon.pokemonchampions`)**를 PC에서 가상 디스플레이로 독립 실행하고, 내장 데미지 계산기(`damage-calc.com`)와 **로컬 아이콘·기술 자동 스캔 + WebView2 CDP 직접 주입**을 하나의 창으로 통합한 경량 Windows 데스크톱 런처입니다.

## Architecture

```mermaid
flowchart LR
    Phone["Android Phone\n(Pokémon Champions)"] <-->|"USB / Wireless ADB\n(--new-display)"| Scrcpy["scrcpy.exe\n(Virtual Display)"]
    Launcher["LauncherApp\n(CustomTkinter)"] -->|"Subprocess + am force-stop"| Scrcpy
    Launcher -->|"Win32 SetParent\n(0px Seamless Host)"| Unified["UnifiedGameWindow"]
    Scrcpy -.->|"Embedded Left Pane"| Unified
    WebView["WebView2 Process\n(damage-calc.com)"] -.->|"Embedded Right Pane"| Unified
    Unified -->|"100% Local OpenCV\n(539 Normal+Shiny Icons)"| Matcher["PokemonIconMatcher"]
    Unified -->|"WinRT Korean OCR\n(920 Official Moves)"| MoveOCR["MoveScanner"]
    Matcher & MoveOCR -->|"JSON stdin IPC\n(Zero OS Mouse / Clipboard)"| CDP["CoreWebView2 CDP\n(Input.dispatchMouseEvent / insertText)"]
    CDP --> WebView
```

## Key Features

| 영역 | 기능 | 구현 방식 |
| :--- | :--- | :--- |
| **일체형 게임 창** | `scrcpy` + `damage-calc.com` 단일 Windows 창 통합 | 64비트 Win32 `SetParent` + `WS_CLIPCHILDREN` + `AttachThreadInput`, 창 위치/크기 자동 저장 및 세로→가로 회전 자동 리사이즈 |
| **포켓몬 자동 스캔** | 닉네임(별명)에 무관한 HP 바 아이콘 100% 로컬 인식 | OpenCV 실루엣+전경+엣지 결합 매칭, **539개 템플릿**(챔피언스 272종 일반 + 270종 PokéAPI 도감번호 기준 HSV LUT 이로치, 메가진화 42종 포함) + Top-3 원클릭 보정 칩 |
| **기술 4칸 자동 입력** | 배틀 기술 목록 열림 감지 시 공격측 기술 자동 반영 | <2ms 픽셀 휴리스틱 + Windows 11 내장 WinRT 한글 OCR + 920종 공식 한글 기술 사전(자모 유사도 매칭), 확장 모드 `변화기 보기` 자동 체크 |
| **Zero-Mouse CDP 주입** | OS 마우스 커서·클립보드 미사용 계산기 자동 입력 | `CoreWebView2.CallDevToolsProtocolMethodAsync` (`Input.dispatchMouseEvent`, `Input.insertText`, `mouseWheel`), 하단 `계산기` 탭 자동 복귀, 이미 일치하는 포켓몬·기술 자동 스킵, 입력 후 `대미지` 탭 이동 |
| **안드로이드 최적화** | 폰은 꺼두고 PC에서만 쾌적하게 플레이 | `--new-display` 독립 실행, `--turn-screen-off`, `--stay-awake` + `--screen-off-timeout=3600`, `--mouse-bind=----:bhsn`, `--keyboard=uhid`, 종료 시 `adb shell am force-stop` 자동 종료 |
| **유선/무선 연결** | USB & Android 11+ 무선 디버깅 원클릭 지원 | `adb pair`, `adb connect`, `USB→무선 전환`(`-s <USB> --tcpip`), `scrcpy --list-apps`, 실행 전 잠금 화면 사전 감지, 초보자용 `? 연결 안내` 모달 |
| **자동 업데이트** | GitHub 기반 원클릭 셀프 업데이트 | 시작 시 자동 확인 + `업데이트 확인` 수동 버튼, `releases/version.json` SHA-256 무결성 검증, `config.json`/`.calc_webview2` 보존한 채 `.exe`만 안전 교체 후 자동 재실행 |

## Security & Privacy

- **Zero Telemetry**: 개인정보·사용 통계·로그를 외부 서버로 전송하는 코드가 전혀 없습니다. (외부 네트워크 요청은 사용자가 사용하는 내장 계산기 `https://damage-calc.com/` 및 본 GitHub 저장소의 `releases/version.json` 업데이트 확인·다운로드만 수행합니다.)
- **Official Binaries Only**: `bin/` 폴더에 배치된 공식 `adb.exe` 및 `scrcpy.exe`만 로컬 서브프로세스로 호출합니다.
- **Transparent CLI Console**: 하단 접이식 로그 콘솔에서 실제 실행되는 `adb` / `scrcpy` 명령어와 출력 로그를 실시간으로 확인할 수 있습니다.

## Repository Structure

```text
pokechamps_on_desktop/
├── main.py                                # Entry point (--calc-overlay child process routing)
├── requirements.txt                       # Python dependencies
├── build_exe.ps1                          # PyInstaller single-file .exe build script
├── releases/
│   ├── PokeChampsLauncher_Windows.zip     # Ready-to-run Windows package (exe + bin/)
│   └── version.json                       # Latest version & SHA-256 manifest for self-updater
├── bin/                                   # Official scrcpy Windows binaries (gitignored)
├── app/
│   ├── paths.py                           # Dev / PyInstaller _MEIPASS path resolution
│   ├── config_manager.py                  # Atomic local config.json persistence
│   ├── presets.py                         # Quality/FPS/VD presets & scrcpy CLI builder
│   ├── device_manager.py                  # adb/scrcpy subprocess, lockscreen check, force-stop
│   ├── win32_helper.py                    # 64-bit Win32 SetParent / Focus / SendInput API
│   ├── calc_overlay.py                    # Embedded WebView2 panel & CoreWebView2 CDP engine
│   ├── icon_matcher.py                    # Local OpenCV normal+Shiny icon template matcher
│   ├── move_scanner.py                    # Move-menu detector + Korean move OCR matcher
│   ├── ocr_scanner.py                     # Windows 11 WinRT Korean OCR batch runner
│   ├── updater.py                         # GitHub version.json check + SHA-256 self-updater
│   ├── data/
│   │   ├── app_icon.ico                   # Custom transparent C-Pokéball app icon
│   │   ├── pokemon_icon_db.json.gz        # 272 Champions Pokémon normal + Shiny icon DB (v6)
│   │   └── moves_ko.json                  # 920 official Korean move names
│   └── ui/
│       ├── main_window.py                 # Dark-theme CustomTkinter launcher UI
│       ├── unified_game_window.py         # Single OS host window (scrcpy + WebView2)
│       ├── connection_guide.py            # Step-by-step USB/Wireless setup modal
│       ├── app_picker.py                  # Installed Android app picker modal
│       └── log_console.py                 # Collapsible real-time CLI log viewer
└── tests/
    └── test_core.py                       # Unit test suite (unittest)
```

## Local Development & Build

### 1. Place Official `scrcpy` Binaries
1. Download the latest `scrcpy-win64-v*.zip` from [Genymobile/scrcpy Releases](https://github.com/Genymobile/scrcpy/releases).
2. Extract all files (`scrcpy.exe`, `scrcpy-server`, `adb.exe`, and all `.dll`s) into `bin/`.

### 2. Run & Test from Source
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Run unit tests
python -m unittest discover -s tests -v

# Launch app
python main.py
```

### 3. Build Single-File Executable
```powershell
.\.venv\Scripts\Activate.ps1
.\build_exe.ps1
```
Output is generated at `dist\PokeChampsLauncher.exe`. Place the official `scrcpy` release files in `dist\bin\` next to the executable (do **not** bundle personal `config.json` or `.calc_webview2/` when sharing).
