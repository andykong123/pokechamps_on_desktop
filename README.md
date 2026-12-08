# Pokémon Champions PC Launcher

안드로이드 스마트폰의 **포켓몬 챔피언스**를 PC에서 쾌적하게 플레이하기 위한 경량 로컬 데스크톱 런처입니다.

## 주요 기능
- **가상 디스플레이 독립 실행 (`--new-display` + `--start-app`)**: Windows '휴대폰과 연결'처럼 PC에는 포켓몬 챔피언스 전용 가상 화면만 띄우고, 스마트폰 본체에서는 다른 앱을 자유롭게 동시에 사용할 수 있습니다. (`일반 화면 미러링` 모드로 언제든 전환 가능)
- **설치된 앱 자동 탐색**: `앱 목록 불러오기` (`scrcpy --list-apps`)로 연결된 폰에서 포켓몬 챔피언스 패키지명을 한 번만 선택해 `config.json`에 저장할 수 있습니다.
- **유선/무선 디버깅 자동 감지**: USB 및 Android 11+ 무선 디버깅 페어링(`adb pair`), 무선 연결(`adb connect`), 원클릭 `--tcpip` 재연결 지원.

## 보안 및 동작 원칙
- **외부 통신 제로**: 네트워크 요청, 텔레메트리, 자동 업데이트 등 외부 서버로 데이터를 전송하는 코드가 전혀 없습니다.
- **공식 바이너리만 로컬 호출**: `bin/` 폴더에 사용자가 직접 배치한 공식 `adb.exe` 및 `scrcpy.exe`만 로컬 서브프로세스로 실행합니다.
- **투명한 CLI 로그 콘솔**: 하단 콘솔을 펼치면 실제 실행되는 `adb` / `scrcpy` 명령어 원문과 표준 출력/에러를 실시간으로 확인할 수 있습니다.

## 폴더 구조

```text
pokechamps_on_desktop/
├── main.py                  # 앱 진입점
├── requirements.txt         # Python 의존성 (customtkinter, pyinstaller)
├── build_exe.ps1            # 단일 .exe 빌드 스크립트
├── config.json              # 실행 시 자동 생성되는 로컬 설정 파일
├── bin/                     # 공식 scrcpy Windows 릴리즈 파일 배치 위치
│   ├── README.txt
│   ├── scrcpy.exe
│   ├── scrcpy-server
│   ├── adb.exe
│   └── (*.dll 파일들)
├── app/
│   ├── paths.py             # 개발/PyInstaller 빌드 겸용 경로 해석
│   ├── config_manager.py    # config.json 로드/저장
│   ├── presets.py           # 화질/FPS 프리셋 및 scrcpy 인자 조립
│   ├── device_manager.py    # adb/scrcpy 서브프로세스 관리 & 창 위치 추적
│   └── ui/
│       ├── main_window.py   # CustomTkinter 다크 테마 메인 UI
│       └── log_console.py   # 접이식 실시간 로그 콘솔
└── tests/
    └── test_core.py         # 단위 테스트
```

## 1. `bin/` 폴더 세팅 안내

1. [공식 scrcpy GitHub Releases](https://github.com/Genymobile/scrcpy/releases)에서 최신 `scrcpy-win64-v*.zip`을 다운로드합니다.
2. 압축을 풀어 내부 파일 전부(`scrcpy.exe`, `scrcpy-server`, `adb.exe`, 모든 `.dll` 파일)를 프로젝트 루트의 `bin/` 폴더에 복사합니다.

## 2. 개발 환경 실행

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

## 3. 단일 실행 파일(`.exe`) 빌드

```powershell
.\build_exe.ps1
```

또는 직접 명령어 실행:

```powershell
pyinstaller --noconfirm --clean --onefile --windowed --name "PokeChampsLauncher" --collect-all customtkinter main.py
```

빌드가 완료되면 `dist\PokeChampsLauncher.exe`가 생성됩니다. 실행 시 `dist\bin\` 폴더를 만들어 공식 scrcpy 릴리즈 파일을 함께 두세요.
