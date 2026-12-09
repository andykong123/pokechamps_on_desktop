# Build PokeChampsLauncher.exe (single-file Windows executable)
# Usage: .\build_exe.ps1

$ErrorActionPreference = "Stop"

Write-Host "[1/2] Building single-file executable with PyInstaller..." -ForegroundColor Cyan

pyinstaller `
    --noconfirm `
    --clean `
    --onefile `
    --windowed `
    --name "PokeChampsLauncher" `
    --icon "app\data\app_icon.ico" `
    --add-data "app\data\app_icon.ico;app\data" `
    --add-data "app\data\pokemon_icon_db.json.gz;app\data" `
    --add-data "app\data\moves_ko.json;app\data" `
    --collect-all customtkinter `
    --collect-all webview `
    --collect-all clr_loader `
    --collect-all pythonnet `
    main.py

Write-Host "[2/2] Build complete!" -ForegroundColor Green
Write-Host "Output: dist\PokeChampsLauncher.exe"
Write-Host "Reminder: Copy your official scrcpy release files into dist\bin\ next to PokeChampsLauncher.exe."
