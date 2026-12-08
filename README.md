# Pokémon Champions PC Launcher

안드로이드 스마트폰의 **포켓몬 챔피언스(`jp.pokemon.pokemonchampions`)**를 PC에서 쾌적하게 플레이하고, 데미지 계산기까지 한 창에서 함께 쓰기 위한 경량 로컬 Windows 데스크톱 런처입니다.

## 주요 기능

- **일체형 게임 + 데미지 계산기 창 (`UnifiedGameWindow`)**
  - 좌측 `scrcpy` 가상 디스플레이(`--new-display`)와 우측 내장 WebView2(`https://damage-calc.com/`) 패널을 **0px 간격의 단일 Windows 창**으로 통합합니다.
  - 창 위치/크기를 `config.json`에 자동 저장·복원하며, 게임 진입 시 세로→가로 회전이 일어나도 빈 여백 없이 게임 화면을 자동으로 꽉 채웁니다.
- **순수 로컬 아이콘 기반 포켓몬 스캔 (`포켓몬 스캔`)**
  - 외부 AI API나 OCR 없이, 배틀 HP 바의 포켓몬 아이콘만 분석해 내장 OpenCV 템플릿 DB(**총 539개**: 챔피언스 272종 일반 + 267종 이로치, 메가진화 42종 포함)와 100% 로컬 매칭합니다.
  - 상대나 내 포켓몬에 닉네임(별명)이 붙어 있어도 전혀 혼동하지 않으며, 상단 바에 Top-3 후보 원클릭 보정 칩을 제공합니다.
- **WebView2 CDP 직접 주입 (OS 마우스·클립보드 미사용)**
  - 스캔된 포켓몬을 Windows 마우스 커서 이동이나 클립보드 덮어쓰기 없이 WebView2 내부 Chrome DevTools Protocol(`Input.dispatchMouseEvent` / `Input.insertText`)로 계산기에 직접 입력합니다.
  - 계산기의 **간단 모드 / 확장 모드(4탭)**를 자동 판별하며, 확장 모드에서는 `공격측` → `방어측` 입력 후 **`대미지` 탭으로 자동 이동**합니다.
- **포켓몬 챔피언스 최적화 실행 옵션**
  - 가상 디스플레이 독립 실행(`--new-display` + `--start-app=jp.pokemon.pokemonchampions`)
  - 종료 시 스마트폰에서도 포챔스 앱 함께 끄기(`adb shell am force-stop`, 체크 해제 시 `--no-vd-destroy-content`로 유지)
  - 스마트폰 화면 끄기(`--turn-screen-off`), 유선/무선 자동 잠금 방지(`--stay-awake`, `--screen-off-timeout=3600`), 실행 전 스마트폰 잠금 상태 사전 안내
  - 우클릭/휠클릭 실수 튕김 방지(`--mouse-bind=----:bhsn`, `Shift+클릭` 유지), 한글 키보드 지원(`--keyboard=uhid`)
- **유선/무선 디버깅 & 초보자용 연결 가이드**
  - USB 및 Android 11+ 무선 디버깅 페어링(`adb pair`), 무선 연결(`adb connect`), `USB→무선 전환`, `앱 목록 불러오기`(`scrcpy --list-apps`), 상단 `? 연결 방법 안내` 창을 제공합니다.

## 보안 및 동작 원칙

- **런처 자체 외부 통신 제로**: 텔레메트리, 로그 전송, 자동 업데이트 등 외부 서버로 데이터를 보내는 코드가 전혀 없습니다. (내장 계산기 패널은 사용자가 사용하는 `https://damage-calc.com/`만 로드합니다.)
- **공식 바이너리만 로컬 호출**: `bin/` 폴더에 배치한 공식 `adb.exe` 및 `scrcpy.exe`만 로컬 서브프로세스로 실행합니다.
- **투명한 CLI 로그 콘솔**: 하단 콘솔을 펼치면 실제 실행되는 `adb` / `scrcpy` 명령어와 출력 로그를 실시간으로 확인할 수 있습니다.

## 폴더 구조

```text
pokechamps_on_desktop/
├── main.py                              # 앱 진입점 (--calc-overlay 서브프로세스 분기 포함)
├── requirements.txt                     # Python 의존성
├── build_exe.ps1                        # 단일 .exe 빌드 스크립트
├── config.json                          # 실행 시 자동 생성되는 로컬 설정 파일
├── bin/                                 # 공식 scrcpy Windows 릴리즈 파일 배치 위치
│   ├── scrcpy.exe
│   ├── scrcpy-server
│   ├── adb.exe
│   └── (*.dll 파일들)
├── app/
│   ├── paths.py                         # 개발/PyInstaller 빌드 겸용 경로 해석
│   ├── config_manager.py                # config.json 로드/저장
│   ├── presets.py                       # 화질/FPS 프리셋 및 scrcpy CLI 인자 조립
│   ├── device_manager.py                # adb/scrcpy 서브프로세스 관리, 잠금 감지, am force-stop
│   ├── win32_helper.py                  # 64비트 Win32 SetParent/Focus/SendInput 헬퍼
│   ├── calc_overlay.py                  # 내장 WebView2 계산기 패널 & CDP 직접 주입 엔진
│   ├── icon_matcher.py                  # OpenCV 기반 로컬 포켓몬 아이콘 매처 (일반+이로치)
│   ├── data/
│   │   └── pokemon_icon_db.json.gz      # 챔피언스 272종 일반+이로치 아이콘 템플릿 DB
│   └── ui/
│       ├── main_window.py               # CustomTkinter 다크 테마 메인 런처 UI
│       ├── unified_game_window.py       # scrcpy + WebView2 일체형 단일 게임 창
│       ├── connection_guide.py          # 초보자용 USB/무선 연결 방법 안내 모달
│       ├── app_picker.py                # 설치된 Android 앱 선택 모달
│       └── log_console.py               # 접이식 실시간 로그 콘솔
└── tests/
    └── test_core.py                     # 단위 테스트
```

## 1. `bin/` 폴더 세팅 안내

1. [공식 scrcpy GitHub Releases](https://github.com/Genymobile/scrcpy/releases)에서 최신 `scrcpy-win64-v*.zip`을 다운로드합니다.
2. 압축을 풀어 내부 파일 전부(`scrcpy.exe`, `scrcpy-server`, `adb.exe`, 모든 `.dll` 파일)를 프로젝트 루트의 `bin/` 폴더에 복사합니다.

## 2. 개발 환경 실행 및 테스트

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m unittest discover -s tests -v
python main.py
```

## 3. 단일 실행 파일(`.exe`) 빌드

```powershell
.\.venv\Scripts\Activate.ps1
.\build_exe.ps1
```

빌드가 완료되면 `dist\PokeChampsLauncher.exe`가 생성됩니다. 실행 시 같은 폴더의 `dist\bin\`에 공식 scrcpy 릴리즈 파일을 함께 두세요.
