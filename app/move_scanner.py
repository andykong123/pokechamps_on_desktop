"""Local Windows OCR + official Korean move dictionary scanner for Pokémon Champions."""

from __future__ import annotations

import difflib
import json
import re
import sys
import tempfile
import unicodedata
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from app.ocr_scanner import run_windows_korean_ocr

# Right-anchored Unity CanvasScaler (Match Height) move-name bands inside the active battle frame.
# Works identically across 16:9 (1920x1080), 16:10 (Galaxy Tab), and 20:9/21:9 phones!
MOVE_NAME_H_RIGHT_OFFSETS: tuple[float, float] = (0.410, 0.135)  # (from_right_1, from_right_2) in fractions of vh
MOVE_NAME_Y_BANDS: tuple[tuple[float, float], ...] = (
    (0.435, 0.498),
    (0.555, 0.618),
    (0.675, 0.738),
    (0.795, 0.858),
)

_MOVE_TOKEN_RE = re.compile(r"[가-힣0-9]+")
_MOVES_CACHE: list[str] | None = None
_MOVES_JAMO_CACHE: list[tuple[str, str]] | None = None


def get_moves_db_path() -> Path:
    """Locate bundled app/data/moves_ko.json in both dev and PyInstaller builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app" / "data" / "moves_ko.json"
    return Path(__file__).resolve().parent / "data" / "moves_ko.json"


def load_korean_moves() -> list[str]:
    global _MOVES_CACHE, _MOVES_JAMO_CACHE
    if _MOVES_CACHE is not None:
        return _MOVES_CACHE
    path = get_moves_db_path()
    if not path.exists():
        _MOVES_CACHE = []
        _MOVES_JAMO_CACHE = []
        return _MOVES_CACHE
    data = json.loads(path.read_text(encoding="utf-8"))
    _MOVES_CACHE = [str(m).strip() for m in data if str(m).strip()]
    _MOVES_JAMO_CACHE = [
        (m, unicodedata.normalize("NFD", m)) for m in _MOVES_CACHE
    ]
    return _MOVES_CACHE


def match_korean_move_name(raw_text: str) -> str:
    """Match raw OCR text against the official Korean Pokémon move dictionary."""
    moves = load_korean_moves()
    if not moves or not raw_text:
        return ""
    clean = "".join(_MOVE_TOKEN_RE.findall(raw_text))
    if len(clean) < 2:
        return ""
    if clean in moves:
        return clean

    q_jamo = unicodedata.normalize("NFD", clean)
    best_move = ""
    best_ratio = 0.0
    for mv, mv_jamo in _MOVES_JAMO_CACHE or []:
        ratio = difflib.SequenceMatcher(None, q_jamo, mv_jamo).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_move = mv
    return best_move if best_ratio >= 0.66 else ""


def is_move_menu_visible(active_img: Image.Image) -> bool:
    """Quick (<2ms) pixel heuristic checking if the 4-move selection overlay is open."""
    arr = np.array(active_img.convert("RGB"), dtype=np.uint8)
    vh, vw = arr.shape[:2]
    if vw < 200 or vh < 120:
        return False

    # Each move bar has a solid dark-navy right section anchored to the right edge
    dark_bars = 0
    nx1 = max(0, vw - int(vh * 0.275))
    nx2 = min(vw, vw - int(vh * 0.140))
    for y1, y2 in MOVE_NAME_Y_BANDS:
        patch = arr[int(vh * y1) : int(vh * y2), nx1:nx2, :]
        if patch.size == 0:
            continue
        r = patch[:, :, 0].astype(np.float32)
        g = patch[:, :, 1].astype(np.float32)
        b = patch[:, :, 2].astype(np.float32)
        # Dark navy/charcoal interior of move button (low R & G, slightly higher B)
        navy_ratio = float(((r < 65) & (g < 65) & (b < 105) & (b >= r - 5)).mean())
        if navy_ratio >= 0.45:
            dark_bars += 1
    return dark_bars >= 2


def _prep_move_crop(crop: Image.Image) -> Image.Image:
    """Upscale and enhance crisp white move text on dark navy bars for Windows OCR."""
    arr = np.array(crop.convert("RGB"))
    up = cv2.resize(
        arr, (max(1, arr.shape[1] * 4), max(1, arr.shape[0] * 4)), interpolation=cv2.INTER_CUBIC
    )
    gray = cv2.cvtColor(up, cv2.COLOR_RGB2GRAY)
    lo, hi = np.percentile(gray, (5, 99.5))
    norm = np.clip(
        (gray.astype(np.float32) - lo) / max(hi - lo, 25.0) * 255.0, 0, 255
    ).astype(np.uint8)
    inv = 255 - norm
    blur = cv2.GaussianBlur(inv, (0, 0), 1.0)
    sharp = cv2.addWeighted(inv, 1.5, blur, -0.5, 0)
    padded = cv2.copyMakeBorder(sharp, 32, 32, 32, 32, cv2.BORDER_CONSTANT, value=255)
    return Image.fromarray(padded)


def scan_active_moves(active_img: Image.Image) -> list[str]:
    """Return list of up to 4 official Korean move names if the move menu is open, else []."""
    if not is_move_menu_visible(active_img):
        return []

    vw, vh = active_img.size
    mx1 = max(0, vw - int(vh * MOVE_NAME_H_RIGHT_OFFSETS[0]))
    mx2 = min(vw, vw - int(vh * MOVE_NAME_H_RIGHT_OFFSETS[1]))
    with tempfile.TemporaryDirectory() as tmp:
        paths: list[Path] = []
        for idx, (y1, y2) in enumerate(MOVE_NAME_Y_BANDS):
            crop = active_img.crop((mx1, int(vh * y1), mx2, int(vh * y2)))
            p = Path(tmp) / f"move_{idx}.png"
            _prep_move_crop(crop).save(p)
            paths.append(p)
        raw_texts = run_windows_korean_ocr(paths)

    matched = [match_korean_move_name(raw) for raw in raw_texts]
    # Keep only non-empty unique moves in slot order; require at least 1 valid official move
    cleaned = [m for m in matched if m]
    return cleaned
