"""Embedded frameless WebView2 side panel for https://damage-calc.com/."""

from __future__ import annotations

import base64
import io
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image, ImageGrab, ImageOps

from app.ocr_scanner import run_windows_korean_ocr

from app.paths import get_app_dir
from app.win32_helper import (
    click_and_paste_in_window,
    click_relative_in_window,
    close_window,
    find_window_by_title,
    get_virtual_screen_bounds,
    get_window_rect,
    make_tool_window,
    set_window_bounds_visible,
    set_window_opacity,
    set_window_visible,
)

CALC_URL = "https://damage-calc.com/"
CALC_WINDOW_TITLE = "Pokemon Champions Damage Calc"
DEFAULT_CALC_WIDTH = 470
MIN_CALC_WIDTH = 360
CALC_GAP_PX = 0
OPACITY_STEPS = (100, 90, 78)

# Fixed CSS-pixel coordinates inside https://damage-calc.com/ (Material 3 layout)
# Compact mode (간단 모드)
COMPACT_ATTACKER_SLOT_CSS = (0.35, 118.0)   # (x_ratio, y_css_px)
COMPACT_DEFENDER_SLOT_CSS = (0.35, 368.0)   # (x_ratio, y_css_px)

# Expanded mode (확장 모드)
EXPANDED_TAB_Y_CSS = 80.0
EXPANDED_ATTACKER_TAB_X_RATIO = 0.125
EXPANDED_DEFENDER_TAB_X_RATIO = 0.375
EXPANDED_DAMAGE_TAB_X_RATIO = 0.625
EXPANDED_POKEMON_SLOT_CSS = (0.45, 172.0)   # (x_ratio, y_css_px)

# Bottom navigation bar ('계산기' tab)
BOTTOM_NAV_CALC_X_RATIO = 0.115
BOTTOM_NAV_BOTTOM_OFFSET_CSS = 32.0

# Search modal (Pokémon Grid/List & Move List)
SEARCH_FIRST_RESULT_CSS = (62.0, 118.0)
MOVE_SEARCH_FIRST_RESULT_CSS = (120.0, 92.0)
SEARCH_CLOSE_BTN_RIGHT_OFFSET_CSS = 34.0
SEARCH_CLOSE_BTN_Y_CSS = 48.0
MOVE_SLOT_X_CSS = 90.0
MOVE_SLOT_FIRST_OFFSET_CSS = 68.0
MOVE_SLOT_ROW_STEP_CSS = 38.0
STATUS_MOVES_CHECKBOX_RIGHT_OFFSET_CSS = 95.0

# Built-in '샘플 저장' / '불러오기' buttons on 공격측
EXPANDED_SAMPLE_SAVE_RIGHT_OFFSET_CSS = 140.0
EXPANDED_SAMPLE_LOAD_RIGHT_OFFSET_CSS = 95.0
EXPANDED_SAMPLE_BTN_Y_CSS = 128.0
COMPACT_SAMPLE_SAVE_RIGHT_OFFSET_CSS = 140.0
COMPACT_SAMPLE_LOAD_RIGHT_OFFSET_CSS = 95.0
COMPACT_SAMPLE_BTN_Y_CSS = 85.0
SAMPLE_LOAD_SEARCH_CSS = (140.0, 115.0)
SAMPLE_LOAD_FIRST_ROW_CSS = (160.0, 212.0)


def _cdp_call(
    browser: object,
    method: str,
    params: dict | None = None,
    *,
    timeout: float = 4.0,
) -> tuple[str | None, str | None]:
    """Invoke CoreWebView2.CallDevToolsProtocolMethodAsync on the WinForms UI thread."""
    import System  # type: ignore[import-not-found]

    done = threading.Event()
    result: list[str | None] = [None, None]
    params_json = json.dumps(params or {})

    def _ui() -> None:
        try:
            task = browser.webview.CoreWebView2.CallDevToolsProtocolMethodAsync(
                method, params_json
            )
            awaiter = task.GetAwaiter()

            def _on_done() -> None:
                try:
                    result[0] = awaiter.GetResult()
                except Exception as exc:
                    result[1] = str(exc)
                finally:
                    done.set()

            awaiter.OnCompleted(System.Action(_on_done))
        except Exception as exc:
            result[1] = str(exc)
            done.set()

    try:
        browser.BeginInvoke(System.Action(_ui))
    except Exception as exc:
        return (None, str(exc))

    if not done.wait(timeout=timeout):
        return (None, "TIMEOUT")
    return (result[0], result[1])


def _cdp_click(browser: object, x_css: float, y_css: float) -> None:
    """Dispatch a browser-trusted click inside WebView2 without moving the OS cursor."""
    _cdp_call(
        browser,
        "Input.dispatchMouseEvent",
        {"type": "mouseMoved", "x": float(x_css), "y": float(y_css), "button": "none", "clickCount": 0},
    )
    _cdp_call(
        browser,
        "Input.dispatchMouseEvent",
        {"type": "mousePressed", "x": float(x_css), "y": float(y_css), "button": "left", "clickCount": 1},
    )
    _cdp_call(
        browser,
        "Input.dispatchMouseEvent",
        {"type": "mouseReleased", "x": float(x_css), "y": float(y_css), "button": "left", "clickCount": 1},
    )


def _cdp_escape(browser: object) -> None:
    """Dispatch Escape inside WebView2 without touching the OS keyboard."""
    for ev_type in ("keyDown", "keyUp"):
        _cdp_call(
            browser,
            "Input.dispatchKeyEvent",
            {"type": ev_type, "key": "Escape", "code": "Escape", "windowsVirtualKeyCode": 27},
        )


def _cdp_wheel(browser: object, x_css: float, y_css: float, delta_y: float) -> None:
    """Dispatch a mouseWheel scroll event inside WebView2 without moving the OS cursor."""
    _cdp_call(
        browser,
        "Input.dispatchMouseEvent",
        {
            "type": "mouseWheel",
            "x": float(x_css),
            "y": float(y_css),
            "deltaX": 0.0,
            "deltaY": float(delta_y),
        },
    )


def _cdp_find_moves_header_y_css(browser: object, win: object) -> tuple[float | None, bool]:
    """Locate the crimson '기술' header Y (CSS px) and whether '변화기 보기' is already checked."""
    out, _ = _cdp_call(browser, "Page.captureScreenshot", {"format": "png"}, timeout=4.0)
    if not out:
        return (None, True)
    try:
        raw = base64.b64decode(json.loads(out)["data"])
        arr = np.array(Image.open(io.BytesIO(raw)).convert("RGB"))
        dpr = float(win.evaluate_js("window.devicePixelRatio || 1") or 1.0)
        y0 = int(120 * dpr)
        y1 = max(y0 + 10, arr.shape[0] - int(80 * dpr))
        x0 = int(8 * dpr)
        x1 = min(arr.shape[1], int(55 * dpr))
        sub = arr[y0:y1, x0:x1, :]
        red = (sub[:, :, 0] > 180) & (sub[:, :, 1] < 95) & (sub[:, :, 2] < 95)
        ys = np.where(red.any(axis=1))[0]
        if len(ys) < 3:
            return (None, True)
        header_y_css = (y0 + float(ys[-1])) / dpr - 6.0

        # Check '변화기 보기' checkbox square on the right of the '기술' row
        w_css = arr.shape[1] / dpr
        bx0 = max(0, int((w_css - STATUS_MOVES_CHECKBOX_RIGHT_OFFSET_CSS - 7.0) * dpr))
        bx1 = min(arr.shape[1], int((w_css - STATUS_MOVES_CHECKBOX_RIGHT_OFFSET_CSS + 7.0) * dpr))
        by0 = max(0, int((header_y_css - 7.0) * dpr))
        by1 = min(arr.shape[0], int((header_y_css + 7.0) * dpr))
        box_gray = arr[by0:by1, bx0:bx1, :].mean(axis=2)
        dark_ratio = float((box_gray < 100).mean()) if box_gray.size > 0 else 0.0
        # Unchecked has only thin border (~0.15 dark); checked is solid black fill (~0.55+ dark)
        is_checked = dark_ratio >= 0.32
        return (header_y_css, is_checked)
    except Exception:
        return (None, True)


def _normalize_calc_label(text: str) -> str:
    """Normalize a Pokémon or move label from damage-calc.com for equality checks."""
    if not text:
        return ""
    base = text.split("(", 1)[0]
    return re.sub(r"\s+", "", base).strip()


def _cdp_eval_js(browser: object, expr: str, *, timeout: float = 4.0) -> object:
    """Evaluate a JS expression in WebView2 via CDP Runtime.evaluate and return its value."""
    res, err = _cdp_call(
        browser,
        "Runtime.evaluate",
        {"expression": expr, "returnByValue": True, "awaitPromise": True},
        timeout=timeout,
    )
    if err or not res:
        return None
    try:
        data = json.loads(res)
        return data.get("result", {}).get("value")
    except Exception:
        return None


def _decode_flutter_pref_json(raw: object) -> dict | None:
    """Decode a Flutter web shared_preferences JSON string (often double-JSON-encoded)."""
    if not isinstance(raw, str) or not raw:
        return None
    try:
        first = json.loads(raw)
        if isinstance(first, str):
            second = json.loads(first)
            return second if isinstance(second, dict) else None
        return first if isinstance(first, dict) else None
    except Exception:
        return None


def _read_calc_session(browser: object) -> dict | None:
    """Read live attacker/defender state from damage-calc.com's localStorage."""
    raw = _cdp_eval_js(browser, "localStorage.getItem('flutter.calcSessionV1')")
    return _decode_flutter_pref_json(raw)


def _read_saved_samples(browser: object) -> list[dict]:
    """Read saved Pokémon samples from damage-calc.com's localStorage."""
    raw = _cdp_eval_js(browser, "localStorage.getItem('flutter.pokemon_samples')")
    data = _decode_flutter_pref_json(raw)
    if not data:
        return []
    samples = data.get("samples")
    return samples if isinstance(samples, list) else []


def find_saved_sample_for_pokemon(samples: list[dict], korean_name: str) -> dict | None:
    """Return the newest saved sample matching korean_name (by state.pokemonNameKo or name)."""
    target = _normalize_calc_label(korean_name)
    if not target:
        return None
    matched: dict | None = None
    for sample in samples:
        if not isinstance(sample, dict):
            continue
        state = sample.get("state")
        st_ko = (
            _normalize_calc_label(str(state.get("pokemonNameKo", "")))
            if isinstance(state, dict)
            else ""
        )
        s_name = _normalize_calc_label(str(sample.get("name", "")))
        if st_ko == target or s_name == target:
            matched = sample
    return matched


def _attacker_matches_sample(cur_attacker: dict | None, sample: dict) -> bool:
    """Return True if the live attacker state already matches the saved sample build."""
    if not isinstance(cur_attacker, dict):
        return False
    saved_state = sample.get("state")
    if not isinstance(saved_state, dict):
        return False
    for key in ("pokemonNameKo", "selectedAbility", "selectedItem", "ev", "nature", "moves"):
        if cur_attacker.get(key) != saved_state.get(key):
            return False
    return True


def _dedupe_saved_samples_in_storage(browser: object, target_ko: str) -> None:
    """Keep only the newest saved sample per Pokémon in localStorage for tidy persistence."""
    target = _normalize_calc_label(target_ko)
    if not target:
        return
    raw = _cdp_eval_js(browser, "localStorage.getItem('flutter.pokemon_samples')")
    data = _decode_flutter_pref_json(raw)
    if not data or not isinstance(data.get("samples"), list):
        return
    samples = data["samples"]
    match_indices = []
    for idx, sample in enumerate(samples):
        if not isinstance(sample, dict):
            continue
        state = sample.get("state")
        st_ko = (
            _normalize_calc_label(str(state.get("pokemonNameKo", "")))
            if isinstance(state, dict)
            else ""
        )
        s_name = _normalize_calc_label(str(sample.get("name", "")))
        if st_ko == target or s_name == target:
            match_indices.append(idx)
    if len(match_indices) <= 1:
        return
    # Keep only the last (newest) matching entry
    drop = set(match_indices[:-1])
    data["samples"] = [s for i, s in enumerate(samples) if i not in drop]
    encoded = json.dumps(json.dumps(data, ensure_ascii=False), ensure_ascii=False)
    _cdp_eval_js(
        browser,
        f"localStorage.setItem('flutter.pokemon_samples', {json.dumps(encoded)})",
    )


def _cdp_save_current_attacker(browser: object, win: object) -> tuple[bool, str]:
    """Save the current attacker build via damage-calc.com's built-in '샘플 저장'."""
    try:
        dims = win.evaluate_js("[window.innerWidth, window.innerHeight]")
        w_css = float(dims[0]) if dims and dims[0] else float(DEFAULT_CALC_WIDTH)
        h_css = float(dims[1]) if dims and dims[1] else 760.0
    except Exception:
        w_css = float(DEFAULT_CALC_WIDTH)
        h_css = 760.0

    session = _read_calc_session(browser)
    attacker_state = session.get("attacker") if isinstance(session, dict) else None
    ko_name = (
        str(attacker_state.get("pokemonNameKo", "")).strip()
        if isinstance(attacker_state, dict)
        else ""
    )

    # Ensure bottom nav is on '계산기'
    _cdp_click(browser, w_css * BOTTOM_NAV_CALC_X_RATIO, max(60.0, h_css - BOTTOM_NAV_BOTTOM_OFFSET_CSS))
    time.sleep(0.22)

    expanded = _cdp_is_expanded_mode(browser, win)
    if expanded:
        _cdp_click(browser, w_css * EXPANDED_ATTACKER_TAB_X_RATIO, EXPANDED_TAB_Y_CSS)
        time.sleep(0.25)
        for _ in range(3):
            _cdp_wheel(browser, w_css * 0.5, h_css * 0.45, -300.0)
            time.sleep(0.03)
        time.sleep(0.10)
        save_x = max(20.0, w_css - EXPANDED_SAMPLE_SAVE_RIGHT_OFFSET_CSS)
        save_y = EXPANDED_SAMPLE_BTN_Y_CSS
    else:
        save_x = max(20.0, w_css - COMPACT_SAMPLE_SAVE_RIGHT_OFFSET_CSS)
        save_y = COMPACT_SAMPLE_BTN_Y_CSS

    _cdp_click(browser, save_x, save_y)
    time.sleep(0.45)

    # Click '저장' in the centered Material 3 dialog
    confirm_x = min(w_css - 24.0, w_css * 0.5 + 112.0)
    confirm_y = min(h_css - 24.0, h_css * 0.5 + 104.0)
    _cdp_click(browser, confirm_x, confirm_y)
    time.sleep(0.45)

    if ko_name:
        _dedupe_saved_samples_in_storage(browser, ko_name)
    return (True, ko_name or "포켓몬")


def _cdp_load_saved_sample(
    browser: object,
    win: object,
    sample_name: str,
    expected_ko: str,
    w_css: float,
    *,
    expanded: bool,
) -> bool:
    """Open '불러오기', search for sample_name, and click the matching saved build."""
    load_x = max(
        20.0,
        w_css - (EXPANDED_SAMPLE_LOAD_RIGHT_OFFSET_CSS if expanded else COMPACT_SAMPLE_LOAD_RIGHT_OFFSET_CSS),
    )
    load_y = EXPANDED_SAMPLE_BTN_Y_CSS if expanded else COMPACT_SAMPLE_BTN_Y_CSS
    _cdp_click(browser, load_x, load_y)
    time.sleep(0.45)

    # Focus '샘플 검색' box and type the saved sample name
    _cdp_click(browser, *SAMPLE_LOAD_SEARCH_CSS)
    time.sleep(0.20)
    _cdp_call(browser, "Input.insertText", {"text": sample_name})
    time.sleep(0.35)

    # Click the first matching sample row under '파티 없음'
    _cdp_click(browser, *SAMPLE_LOAD_FIRST_ROW_CSS)
    time.sleep(0.35)

    _cdp_dismiss_modal_if_open(browser, win, w_css)

    # Verify the loaded attacker matches expected_ko
    after = _read_calc_session(browser)
    after_atk = after.get("attacker") if isinstance(after, dict) else None
    loaded_ko = (
        _normalize_calc_label(str(after_atk.get("pokemonNameKo", "")))
        if isinstance(after_atk, dict)
        else ""
    )
    return loaded_ko == _normalize_calc_label(expected_ko)


def _cdp_ocr_regions(
    browser: object,
    win: object,
    css_boxes: list[tuple[float, float, float, float]],
) -> list[str]:
    """Capture one CDP screenshot and batch-OCR multiple CSS-pixel boxes via Windows OCR."""
    if not css_boxes:
        return []
    out, _ = _cdp_call(browser, "Page.captureScreenshot", {"format": "png"}, timeout=4.0)
    if not out:
        return ["" for _ in css_boxes]
    try:
        raw = base64.b64decode(json.loads(out)["data"])
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        dpr = float(win.evaluate_js("window.devicePixelRatio || 1") or 1.0)
        iw, ih = img.size
        with tempfile.TemporaryDirectory() as tmp:
            paths: list[Path] = []
            for idx, (x1, y1, x2, y2) in enumerate(css_boxes):
                px1 = max(0, min(iw - 2, int(x1 * dpr)))
                py1 = max(0, min(ih - 2, int(y1 * dpr)))
                px2 = max(px1 + 2, min(iw, int(x2 * dpr)))
                py2 = max(py1 + 2, min(ih, int(y2 * dpr)))
                crop = img.crop((px1, py1, px2, py2))
                up = crop.resize(
                    (crop.width * 2, crop.height * 2), Image.Resampling.BICUBIC
                )
                p = Path(tmp) / f"slot_{idx}.png"
                ImageOps.expand(up, border=20, fill=(255, 255, 255)).save(p)
                paths.append(p)
            return run_windows_korean_ocr(paths)
    except Exception:
        return ["" for _ in css_boxes]


def _cdp_select_move_at(
    browser: object, win: object, x_css: float, y_css: float, move_name: str, width_css: float
) -> bool:
    """Click a move input row, inject Korean move name via CDP, and select top result."""
    clean = move_name.strip()
    if not clean:
        return False

    _cdp_click(browser, x_css, y_css)
    time.sleep(0.32)
    if not _cdp_has_focused_input(win):
        _cdp_click(browser, x_css, y_css)
        time.sleep(0.32)
    if not _cdp_has_focused_input(win):
        return False

    _cdp_call(browser, "Input.insertText", {"text": clean})
    time.sleep(0.35)
    _cdp_click(browser, *MOVE_SEARCH_FIRST_RESULT_CSS)
    time.sleep(0.28)

    # If '검색 결과 없음' left the modal open (e.g. status move like 방어), close × and move on
    _cdp_dismiss_modal_if_open(browser, win, width_css)
    return True


def _cdp_has_focused_input(win: object) -> bool:
    """Return True only when Flutter's search modal input is actively focused."""
    try:
        return bool(
            win.evaluate_js(
                "(() => { const a = document.activeElement; "
                "return !!(a && (a.tagName === 'INPUT' || a.tagName === 'TEXTAREA')); })()"
            )
        )
    except Exception:
        return False


def _cdp_is_search_modal_open(browser: object, win: object) -> bool:
    """Detect whether the search modal backdrop scrim is currently visible (RGB ~115 vs ~250)."""
    out, _ = _cdp_call(browser, "Page.captureScreenshot", {"format": "png"}, timeout=4.0)
    if not out:
        return False
    try:
        raw = base64.b64decode(json.loads(out)["data"])
        arr = np.array(Image.open(io.BytesIO(raw)).convert("RGB"))
        dpr = float(win.evaluate_js("window.devicePixelRatio || 1") or 1.0)
        y1, y2 = int(4 * dpr), max(int(14 * dpr), int(4 * dpr) + 4)
        x1, x2 = int(4 * dpr), max(int(14 * dpr), int(4 * dpr) + 4)
        patch = arr[y1:y2, x1:x2, :]
        return float(patch.mean()) < 185.0
    except Exception:
        return False


def _cdp_dismiss_modal_if_open(browser: object, win: object, width_css: float) -> None:
    """If the search modal scrim is still visible (e.g. '검색 결과 없음'), click its × button."""
    if not _cdp_is_search_modal_open(browser, win):
        return
    _cdp_click(
        browser,
        max(20.0, width_css - SEARCH_CLOSE_BTN_RIGHT_OFFSET_CSS),
        SEARCH_CLOSE_BTN_Y_CSS,
    )
    time.sleep(0.22)
    if _cdp_is_search_modal_open(browser, win):
        _cdp_escape(browser)
        time.sleep(0.18)


def _cdp_is_expanded_mode(browser: object, win: object) -> bool:
    """Detect Expanded (4-tab) vs Compact mode via CDP screenshot (DPI-independent)."""
    out, _ = _cdp_call(browser, "Page.captureScreenshot", {"format": "png"}, timeout=4.0)
    if not out:
        return True
    try:
        raw = base64.b64decode(json.loads(out)["data"])
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        arr = np.array(img)
        dpr = float(win.evaluate_js("window.devicePixelRatio || 1") or 1.0)
        # In Compact mode, crimson '공격측' sits at y_css=62..98, x_css=8..95.
        # In Expanded mode, that band is the neutral gray 4-tab bar.
        y1 = max(0, int(62 * dpr))
        y2 = min(arr.shape[0], int(102 * dpr))
        x1 = max(0, int(8 * dpr))
        x2 = min(arr.shape[1], int(100 * dpr))
        strip = arr[y1:y2, x1:x2, :]
        red_pixels = (strip[:, :, 0] > 165) & (strip[:, :, 1] < 105) & (strip[:, :, 2] < 105)
        is_compact = int(red_pixels.sum()) >= 6
        return not is_compact
    except Exception:
        return True


def _cdp_select_pokemon_at(
    browser: object, win: object, x_css: float, y_css: float, name: str, width_css: float
) -> bool:
    """Click a Pokémon slot, inject Korean text via CDP Input.insertText, and pick top result."""
    clean = name.strip()
    if not clean:
        return False

    # Open the search modal (retry once if Flutter tab animation was still settling)
    _cdp_click(browser, x_css, y_css)
    time.sleep(0.35)
    if not _cdp_has_focused_input(win):
        _cdp_click(browser, x_css, y_css)
        time.sleep(0.35)
    if not _cdp_has_focused_input(win):
        return False

    # Inject Korean text directly via CDP (zero OS clipboard usage!)
    _cdp_call(browser, "Input.insertText", {"text": clean})
    time.sleep(0.38)

    # Click the first result card/row (works in both Grid view and List view)
    _cdp_click(browser, *SEARCH_FIRST_RESULT_CSS)
    time.sleep(0.32)

    # If the modal scrim is STILL open (e.g. 0 search results), cleanly click its × button
    _cdp_dismiss_modal_if_open(browser, win, width_css)
    return True


def _cdp_fill_pokemon(
    browser: object,
    win: object,
    *,
    attacker: str = "",
    defender: str = "",
    moves: list[str] | None = None,
    go_to_damage_tab: bool = True,
) -> None:
    """Fill attacker, optional 4 moves, & defender directly inside WebView2 via CDP."""
    try:
        dims = win.evaluate_js("[window.innerWidth, window.innerHeight]")
        w_css = float(dims[0]) if dims and dims[0] else float(DEFAULT_CALC_WIDTH)
        h_css = float(dims[1]) if dims and dims[1] else 760.0
    except Exception:
        w_css = float(DEFAULT_CALC_WIDTH)
        h_css = 760.0

    # 0) Ensure bottom navigation bar is on the '계산기' tab (in case user was on 도감/파티)
    _cdp_click(browser, w_css * BOTTOM_NAV_CALC_X_RATIO, max(60.0, h_css - BOTTOM_NAV_BOTTOM_OFFSET_CSS))
    time.sleep(0.25)

    expanded = _cdp_is_expanded_mode(browser, win)
    clean_moves = [m.strip() for m in (moves or []) if m and m.strip()][:4]

    session = _read_calc_session(browser)
    cur_atk_state = session.get("attacker") if isinstance(session, dict) else None
    cur_def_state = session.get("defender") if isinstance(session, dict) else None
    saved_samples = _read_saved_samples(browser) if attacker else []
    saved_atk_sample = (
        find_saved_sample_for_pokemon(saved_samples, attacker) if attacker else None
    )

    if expanded:
        if attacker or clean_moves:
            _cdp_click(browser, w_css * EXPANDED_ATTACKER_TAB_X_RATIO, EXPANDED_TAB_Y_CSS)
            time.sleep(0.28)
            # Scroll to top first in case 공격측 was left scrolled down previously
            for _ in range(3):
                _cdp_wheel(browser, w_css * 0.5, h_css * 0.45, -300.0)
                time.sleep(0.04)
            time.sleep(0.12)

            loaded_from_sample = False
            if attacker and saved_atk_sample is not None:
                if _attacker_matches_sample(cur_atk_state, saved_atk_sample):
                    loaded_from_sample = True
                else:
                    sample_label = str(saved_atk_sample.get("name", "")).strip() or attacker
                    loaded_from_sample = _cdp_load_saved_sample(
                        browser,
                        win,
                        sample_label,
                        attacker,
                        w_css,
                        expanded=True,
                    )

            if attacker and not loaded_from_sample:
                cur_atk = (
                    _normalize_calc_label(str(cur_atk_state.get("pokemonNameKo", "")))
                    if isinstance(cur_atk_state, dict)
                    else ""
                )
                if not cur_atk:
                    cur_atk_list = _cdp_ocr_regions(
                        browser, win, [(72.0, 152.0, max(180.0, w_css - 60.0), 192.0)]
                    )
                    cur_atk = _normalize_calc_label(cur_atk_list[0] if cur_atk_list else "")
                if cur_atk != _normalize_calc_label(attacker):
                    _cdp_select_pokemon_at(
                        browser,
                        win,
                        w_css * EXPANDED_POKEMON_SLOT_CSS[0],
                        EXPANDED_POKEMON_SLOT_CSS[1],
                        attacker,
                        w_css,
                    )
            if clean_moves and not loaded_from_sample:
                for _ in range(4):
                    _cdp_wheel(browser, w_css * 0.5, h_css * 0.5, 220.0)
                    time.sleep(0.06)
                time.sleep(0.28)
                header_y, status_checked = _cdp_find_moves_header_y_css(browser, win)
                if header_y is not None:
                    move_boxes = [
                        (
                            10.0,
                            header_y + 50.0 + idx * MOVE_SLOT_ROW_STEP_CSS,
                            max(180.0, w_css * 0.50),
                            header_y + 82.0 + idx * MOVE_SLOT_ROW_STEP_CSS,
                        )
                        for idx in range(len(clean_moves))
                    ]
                    cur_moves = _cdp_ocr_regions(browser, win, move_boxes)
                    moves_to_fill = [
                        (idx, mv)
                        for idx, mv in enumerate(clean_moves)
                        if _normalize_calc_label(cur_moves[idx] if idx < len(cur_moves) else "")
                        != _normalize_calc_label(mv)
                    ]
                    if moves_to_fill:
                        # Ensure '변화기 보기' is checked before searching moves
                        if not status_checked:
                            _cdp_click(
                                browser,
                                max(20.0, w_css - STATUS_MOVES_CHECKBOX_RIGHT_OFFSET_CSS),
                                header_y,
                            )
                            time.sleep(0.20)
                        for idx, mv in moves_to_fill:
                            slot_y = header_y + MOVE_SLOT_FIRST_OFFSET_CSS + idx * MOVE_SLOT_ROW_STEP_CSS
                            if slot_y < h_css - 68.0:
                                _cdp_select_move_at(browser, win, MOVE_SLOT_X_CSS, slot_y, mv, w_css)
                # Scroll 공격측 back up cleanly
                for _ in range(4):
                    _cdp_wheel(browser, w_css * 0.5, h_css * 0.45, -260.0)
                    time.sleep(0.04)
        if defender:
            _cdp_click(browser, w_css * EXPANDED_DEFENDER_TAB_X_RATIO, EXPANDED_TAB_Y_CSS)
            time.sleep(0.30)
            cur_def = (
                _normalize_calc_label(str(cur_def_state.get("pokemonNameKo", "")))
                if isinstance(cur_def_state, dict)
                else ""
            )
            if not cur_def:
                cur_def_list = _cdp_ocr_regions(
                    browser, win, [(72.0, 152.0, max(180.0, w_css - 60.0), 192.0)]
                )
                cur_def = _normalize_calc_label(cur_def_list[0] if cur_def_list else "")
            if cur_def != _normalize_calc_label(defender):
                _cdp_select_pokemon_at(
                    browser,
                    win,
                    w_css * EXPANDED_POKEMON_SLOT_CSS[0],
                    EXPANDED_POKEMON_SLOT_CSS[1],
                    defender,
                    w_css,
                )
        if go_to_damage_tab and (attacker or defender or clean_moves):
            _cdp_click(browser, w_css * EXPANDED_DAMAGE_TAB_X_RATIO, EXPANDED_TAB_Y_CSS)
        return

    # Compact mode
    if defender:
        _cdp_select_pokemon_at(
            browser, win, w_css * COMPACT_DEFENDER_SLOT_CSS[0], COMPACT_DEFENDER_SLOT_CSS[1], defender, w_css
        )
    if attacker:
        loaded_compact = False
        if saved_atk_sample is not None:
            if _attacker_matches_sample(cur_atk_state, saved_atk_sample):
                loaded_compact = True
            else:
                sample_label = str(saved_atk_sample.get("name", "")).strip() or attacker
                loaded_compact = _cdp_load_saved_sample(
                    browser,
                    win,
                    sample_label,
                    attacker,
                    w_css,
                    expanded=False,
                )
        if not loaded_compact:
            _cdp_select_pokemon_at(
                browser, win, w_css * COMPACT_ATTACKER_SLOT_CSS[0], COMPACT_ATTACKER_SLOT_CSS[1], attacker, w_css
            )


def run_calc_overlay_process() -> None:
    """Entry point for the child frameless WebView2 process (`--calc-overlay`)."""
    import webview

    storage_dir = get_app_dir() / ".calc_webview2"
    storage_dir.mkdir(parents=True, exist_ok=True)

    win = webview.create_window(
        CALC_WINDOW_TITLE,
        CALC_URL,
        width=DEFAULT_CALC_WIDTH,
        height=760,
        min_size=(MIN_CALC_WIDTH, 400),
        on_top=False,
        frameless=True,
        easy_drag=False,
        resizable=True,
        background_color="#0F172A",
    )

    def _stdin_command_loop(window: object) -> None:
        """Listen for JSON IPC commands from the parent launcher and execute via WebView2 CDP."""
        browser = None
        for _ in range(40):
            try:
                browser = window.gui.BrowserView.instances.get(window.uid)
                if browser is not None:
                    break
            except Exception:
                pass
            time.sleep(0.25)

        if browser is None or sys.stdin is None:
            return

        reader = (
            io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
            if hasattr(sys.stdin, "buffer")
            else sys.stdin
        )
        for raw_line in reader:
            line = raw_line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("cmd") == "fill":
                try:
                    raw_moves = msg.get("moves")
                    moves_list = [str(m) for m in raw_moves] if isinstance(raw_moves, list) else []
                    _cdp_fill_pokemon(
                        browser,
                        window,
                        attacker=str(msg.get("attacker", "")),
                        defender=str(msg.get("defender", "")),
                        moves=moves_list,
                        go_to_damage_tab=bool(msg.get("go_to_damage", True)),
                    )
                except Exception:
                    pass
            elif msg.get("cmd") == "save_attacker":
                try:
                    ok, saved_name = _cdp_save_current_attacker(browser, window)
                    sys.stdout.write(
                        json.dumps({"event": "saved", "ok": ok, "name": saved_name}, ensure_ascii=False)
                        + "\n"
                    )
                    sys.stdout.flush()
                except Exception:
                    sys.stdout.write(
                        json.dumps({"event": "saved", "ok": False, "name": ""}, ensure_ascii=False)
                        + "\n"
                    )
                    sys.stdout.flush()

    webview.start(
        _stdin_command_loop,
        win,
        gui="edgechromium",
        private_mode=False,
        storage_path=str(storage_dir),
    )


def _build_overlay_launch_cmd() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--calc-overlay"]
    main_script = Path(__file__).resolve().parent.parent / "main.py"
    return [sys.executable, str(main_script), "--calc-overlay"]


class DamageCalcOverlay:
    """Manages a frameless WebView2 panel flush-docked to the scrcpy game window."""

    def __init__(
        self,
        on_log: Callable[[str], None] | None = None,
        on_save_result: Callable[[bool, str], None] | None = None,
    ) -> None:
        self._on_log = on_log
        self._on_save_result = on_save_result
        self._proc: subprocess.Popen[str] | None = None
        self._hwnd: int = 0
        self._visible: bool = False
        self._launched_at: float = 0.0
        self._last_target_rect: tuple[int, int, int, int] | None = None
        self._last_topmost: bool | None = None
        self._preferred_width: int = DEFAULT_CALC_WIDTH
        self._opacity_index: int = 0  # Default 100% solid seamless side panel

    @property
    def is_visible(self) -> bool:
        return self._visible

    @property
    def hwnd(self) -> int:
        return self._hwnd

    @property
    def opacity_percent(self) -> int:
        return OPACITY_STEPS[self._opacity_index]

    def _log(self, msg: str) -> None:
        if self._on_log:
            self._on_log(msg)

    def _is_process_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def toggle(self) -> bool:
        """Toggle panel visibility. Spawns WebView2 on first open; hides/shows instantly after."""
        if self._visible:
            self._visible = False
            if self._hwnd:
                set_window_visible(self._hwnd, False)
            self._log("[계산기] 패널 숨김 (상태 유지됨)")
            return False

        if self._is_process_alive() and self._hwnd:
            self._visible = True
            self._last_target_rect = None
            set_window_visible(self._hwnd, True)
            set_window_opacity(self._hwnd, self.opacity_percent)
            self._log("[계산기] 패널 다시 표시")
            return True

        return self._spawn()

    def _spawn(self) -> bool:
        cmd = _build_overlay_launch_cmd()
        self._log("[계산기] 일체형 WebView2 계산기 패널 실행 (https://damage-calc.com/)")
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=creationflags,
            )
            threading.Thread(
                target=self._watch_stdout,
                args=(self._proc,),
                daemon=True,
            ).start()
        except OSError as exc:
            self._log(f"[오류] WebView2 패널 실행 실패: {exc}")
            return False

        self._hwnd = 0
        self._visible = True
        self._launched_at = time.monotonic()
        self._last_target_rect = None
        self._last_topmost = None
        return True

    def cycle_opacity(self) -> int:
        """Cycle opacity (100% -> 90% -> 78%)."""
        self._opacity_index = (self._opacity_index + 1) % len(OPACITY_STEPS)
        pct = self.opacity_percent
        if self._hwnd and self._visible:
            set_window_opacity(self._hwnd, pct)
        self._log(f"[계산기] 패널 투명도: {pct}%")
        return pct

    def _watch_stdout(self, proc: subprocess.Popen[str]) -> None:
        """Read JSON event lines emitted by the WebView2 child process."""
        if proc.stdout is None:
            return
        try:
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if ev.get("event") == "saved" and self._on_save_result:
                    self._on_save_result(bool(ev.get("ok")), str(ev.get("name", "")))
        except OSError:
            pass

    def send_save_attacker_command(self) -> bool:
        """Ask the WebView2 child process to save the current attacker build via '샘플 저장'."""
        if not self._visible or not self._is_process_alive() or self._proc is None:
            return False
        if self._proc.stdin is None:
            return False
        try:
            self._proc.stdin.write(json.dumps({"cmd": "save_attacker"}) + "\n")
            self._proc.stdin.flush()
            return True
        except OSError:
            return False

    def send_fill_command(
        self,
        *,
        attacker: str = "",
        defender: str = "",
        moves: list[str] | None = None,
        go_to_damage_tab: bool = True,
    ) -> bool:
        """Send a zero-mouse, zero-clipboard CDP fill command to the WebView2 child process."""
        if not self._visible or not self._is_process_alive() or self._proc is None:
            return False
        if self._proc.stdin is None:
            return False
        payload = json.dumps(
            {
                "cmd": "fill",
                "attacker": attacker.strip(),
                "defender": defender.strip(),
                "moves": [m.strip() for m in (moves or []) if m and m.strip()][:4],
                "go_to_damage": go_to_damage_tab,
            },
            ensure_ascii=False,
        )
        try:
            self._proc.stdin.write(payload + "\n")
            self._proc.stdin.flush()
            return True
        except OSError:
            return False

    def set_temporarily_hidden(self, hidden: bool) -> None:
        """Temporarily hide/restore the calculator when the game window is minimized."""
        if not self._visible or not self._hwnd:
            return
        set_window_visible(self._hwnd, not hidden)
        if not hidden:
            self._last_target_rect = None

    def close(self) -> None:
        """Terminate the WebView2 panel child process cleanly."""
        self._visible = False
        self._last_target_rect = None
        self._last_topmost = None
        if self._hwnd:
            close_window(self._hwnd)
            self._hwnd = 0
        if self._proc is not None and self._proc.poll() is None:
            try:
                self._proc.terminate()
            except OSError:
                pass
        self._proc = None

    def sync_to_target(
        self,
        target_rect: tuple[int, int, int, int],
        *,
        topmost: bool = False,
    ) -> bool:
        """Dock flush (0px gap) beside target_rect or float inside-right when maximized."""
        if not self._visible:
            return False

        if not self._is_process_alive():
            self._hwnd = 0
            self._visible = False
            self._last_target_rect = None
            return False

        if not self._hwnd:
            found = find_window_by_title(CALC_WINDOW_TITLE)
            if found:
                self._hwnd = found
                make_tool_window(self._hwnd)
                set_window_opacity(self._hwnd, self.opacity_percent)
            else:
                if time.monotonic() - self._launched_at > 15.0:
                    self._visible = False
                    return False
                return True

        current_calc_rect = get_window_rect(self._hwnd, visible_frame=True)
        if current_calc_rect is None:
            self._hwnd = 0
            self._visible = False
            self._last_target_rect = None
            return False

        # Preserve manual width adjustments made by the user
        if self._last_target_rect == target_rect and self._last_topmost == topmost:
            if current_calc_rect[2] >= MIN_CALC_WIDTH:
                self._preferred_width = current_calc_rect[2]
            return True

        left, top, width, height = target_rect
        min_x, max_x = get_virtual_screen_bounds()
        calc_w = max(
            MIN_CALC_WIDTH, min(self._preferred_width, max(MIN_CALC_WIDTH, width - 80))
        )

        right_x = left + width + CALC_GAP_PX
        if right_x + calc_w <= max_x:
            # Flush with exact right edge of game window (0px gap, same top & height)
            calc_x = right_x
            calc_y = top
            calc_h = max(400, height)
        elif left - calc_w - CALC_GAP_PX >= min_x:
            # Flush with exact left edge of game window
            calc_x = left - calc_w - CALC_GAP_PX
            calc_y = top
            calc_h = max(400, height)
        else:
            # Maximized / full-width game window: dock flush inside right edge below title bar
            calc_x = left + width - calc_w
            calc_y = max(top + 36, 36)
            calc_h = max(400, height - 40)

        set_window_bounds_visible(
            self._hwnd,
            calc_x,
            calc_y,
            calc_w,
            calc_h,
            topmost=topmost,
        )
        set_window_opacity(self._hwnd, self.opacity_percent)
        self._last_target_rect = target_rect
        self._last_topmost = topmost
        return True
