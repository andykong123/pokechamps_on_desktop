"""Local Windows 11 Korean OCR scanner for Pokémon Champions battle nameplates."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageGrab, ImageOps

# Normalized [x1, y1, x2, y2] ratios relative to the scrcpy window rect
DEFAULT_OPPONENT_ROI: list[float] = [0.835, 0.095, 0.960, 0.160]
DEFAULT_PLAYER_ROI: list[float] = [0.050, 0.855, 0.175, 0.915]

_HANGUL_TOKEN_RE = re.compile(r"[가-힣]+")

_PS_OCR_SCRIPT = r"""
param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Paths)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Globalization, ContentType=WindowsRuntime] | Out-Null

$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]

function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}

$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('ko'))
if ($null -eq $engine) {
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
}

$results = @()
foreach ($p in $Paths) {
    $text = ''
    if ($null -ne $engine -and (Test-Path -LiteralPath $p)) {
        $fs = [System.IO.File]::OpenRead($p)
        try {
            $stream = [System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($fs)
            $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
            $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
            $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
            if ($null -ne $res) { $text = $res.Text }
        } finally {
            $fs.Dispose()
        }
    }
    $results += $text
}
ConvertTo-Json -InputObject $results -Compress
"""


def clean_ocr_pokemon_name(raw_text: str) -> str:
    """Extract clean Korean Pokémon name text from raw OCR output."""
    tokens = _HANGUL_TOKEN_RE.findall(raw_text or "")
    if not tokens:
        return ""
    # Join adjacent Korean fragments (Windows OCR sometimes splits Hangul syllables with spaces)
    joined = "".join(tokens)
    return joined[:12]


def _preprocess_nameplate(crop: Image.Image) -> Image.Image:
    """Enhance white game text on colored nameplate bars for Windows OCR."""
    gray = crop.convert("L")
    upscaled = gray.resize(
        (max(1, gray.width * 3), max(1, gray.height * 3)),
        Image.Resampling.BICUBIC,
    )
    contrasted = ImageOps.autocontrast(upscaled, cutoff=2)
    inverted = ImageOps.invert(contrasted)
    return ImageOps.expand(inverted, border=24, fill=255)


def roi_to_screen_bbox(
    window_rect: tuple[int, int, int, int], roi: list[float]
) -> tuple[int, int, int, int]:
    """Convert normalized [x1, y1, x2, y2] ROI to physical screen (x1, y1, x2, y2)."""
    left, top, width, height = window_rect
    x1 = left + int(round(width * max(0.0, min(1.0, roi[0]))))
    y1 = top + int(round(height * max(0.0, min(1.0, roi[1]))))
    x2 = left + int(round(width * max(0.0, min(1.0, roi[2]))))
    y2 = top + int(round(height * max(0.0, min(1.0, roi[3]))))
    if x2 <= x1 + 4:
        x2 = x1 + 8
    if y2 <= y1 + 4:
        y2 = y1 + 8
    return (x1, y1, x2, y2)


def run_windows_korean_ocr(image_paths: list[Path]) -> list[str]:
    """Run Windows 11 built-in WinRT Korean OCR on a batch of PNG image paths."""
    if sys.platform != "win32" or not image_paths:
        return ["" for _ in image_paths]

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".ps1", encoding="utf-8", delete=False
    ) as tf:
        tf.write(_PS_OCR_SCRIPT)
        script_path = Path(tf.name)

    try:
        cmd = [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
            *[str(p) for p in image_paths],
        ]
        completed = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        raw = (completed.stdout or "").strip()
        if not raw:
            return ["" for _ in image_paths]
        parsed = json.loads(raw)
        if isinstance(parsed, str):
            return [parsed]
        if isinstance(parsed, list):
            return [str(x or "") for x in parsed]
        return ["" for _ in image_paths]
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        return ["" for _ in image_paths]
    finally:
        try:
            script_path.unlink(missing_ok=True)
        except OSError:
            pass


def scan_battle_pokemon_names(
    window_rect: tuple[int, int, int, int],
    *,
    opponent_roi: list[float],
    player_roi: list[float],
) -> tuple[str, str]:
    """Capture both ROIs from the scrcpy window and return (opponent_name, player_name)."""
    opp_bbox = roi_to_screen_bbox(window_rect, opponent_roi)
    plr_bbox = roi_to_screen_bbox(window_rect, player_roi)

    with tempfile.TemporaryDirectory() as tmp:
        opp_path = Path(tmp) / "opp.png"
        plr_path = Path(tmp) / "plr.png"

        opp_img = ImageGrab.grab(bbox=opp_bbox, all_screens=True)
        plr_img = ImageGrab.grab(bbox=plr_bbox, all_screens=True)

        _preprocess_nameplate(opp_img).save(opp_path)
        _preprocess_nameplate(plr_img).save(plr_path)

        raw_results = run_windows_korean_ocr([opp_path, plr_path])

    opp_name = clean_ocr_pokemon_name(raw_results[0] if len(raw_results) > 0 else "")
    plr_name = clean_ocr_pokemon_name(raw_results[1] if len(raw_results) > 1 else "")
    return (opp_name, plr_name)
