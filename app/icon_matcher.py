"""100% local Pokémon HP-bar icon recognizer (works regardless of custom nicknames)."""

from __future__ import annotations

import gzip
import json
import math
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageGrab

# Fixed relative [x1, y1, x2, y2] ratios for the HP-bar Pokémon portrait badges
# inside the Pokémon Champions 16:9 battle viewport:
#   - Opponent badge: top-right HUD (pink/magenta card behind opponent Pokémon)
#   - Player badge:   bottom-left HUD (periwinkle blue/purple card behind player Pokémon)
OPPONENT_ICON_ROI: tuple[float, float, float, float] = (0.808, 0.062, 0.862, 0.168)
PLAYER_ICON_ROI: tuple[float, float, float, float] = (0.018, 0.838, 0.072, 0.944)


@dataclass(frozen=True)
class IconMatch:
    species_id: int
    korean_name: str
    score: float


def get_icon_db_path() -> Path:
    """Locate bundled app/data/pokemon_icon_db.json.gz in both dev and PyInstaller builds."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "app" / "data" / "pokemon_icon_db.json.gz"
    return Path(__file__).resolve().parent / "data" / "pokemon_icon_db.json.gz"


def _is_hud_background_pixel(r: int, g: int, b: int, side: str) -> bool:
    """Chroma-key out the fixed Pokémon Champions HUD card background & outer border."""
    if side == "opponent":
        # Opponent HUD card has a vivid magenta-pink background (~RGB 215, 35, 130)
        if r > 155 and g < 105 and b > 75 and (r - g) > 75:
            return True
    elif side == "player":
        # Player HUD card has a vivid periwinkle blue-purple background (~RGB 125, 125, 240)
        if b > 175 and r > 80 and g > 80 and (b - r) > 40 and (b - g) > 40:
            return True
    return False


def extract_query_features(
    crop: Image.Image, *, side: str = "opponent"
) -> tuple[list[float], list[float]]:
    """Extract HUD-masked (hsv_hist, rgb_grid) from an in-game HP-bar icon crop."""
    rgb_img = crop.convert("RGB")
    w, h = rgb_img.size
    side_len = min(w, h)
    margin = int(side_len * 0.08)
    cx, cy = w // 2, h // 2
    half = max(4, (side_len // 2) - margin)
    square = rgb_img.crop((cx - half, cy - half, cx + half, cy + half))

    # Build foreground-masked 32x32 image
    small32 = square.resize((32, 32), Image.Resampling.BILINEAR)
    px32 = small32.load()
    fg_rgba = Image.new("RGBA", (32, 32), (32, 38, 56, 255))
    fg_px = fg_rgba.load()

    hist = [0.0] * 40
    for y in range(32):
        dy = (y - 15.5) / 15.5
        for x in range(32):
            dx = (x - 15.5) / 15.5
            if dx * dx + dy * dy > 0.90:
                continue
            r, g, b = px32[x, y]
            if _is_hud_background_pixel(r, g, b, side):
                continue
            fg_px[x, y] = (r, g, b, 255)

            rf, gf, bf = r / 255.0, g / 255.0, b / 255.0
            mx = max(rf, gf, bf)
            mn = min(rf, gf, bf)
            diff = mx - mn
            v = mx
            s = 0.0 if mx == 0.0 else diff / mx
            if s < 0.16:
                v_bin = min(3, int(v * 4.0))
                hist[36 + v_bin] += 1.0
            else:
                if diff == 0.0:
                    hue = 0.0
                elif mx == rf:
                    hue = ((gf - bf) / diff) % 6.0
                elif mx == gf:
                    hue = ((bf - rf) / diff) + 2.0
                else:
                    hue = ((rf - gf) / diff) + 4.0
                h_bin = min(11, int((hue / 6.0) * 12.0))
                s_bin = 0 if s < 0.45 else (1 if s < 0.75 else 2)
                hist[h_bin * 3 + s_bin] += 1.0

    h_norm = math.sqrt(sum(v * v for v in hist)) or 1.0
    hist_unit = [v / h_norm for v in hist]

    grid8 = fg_rgba.convert("RGB").resize((8, 8), Image.Resampling.BILINEAR)
    raw_rgb = [float(c) for rgb in grid8.get_flattened_data() for c in rgb]
    g_norm = math.sqrt(sum(v * v for v in raw_rgb)) or 1.0
    rgb_unit = [v / g_norm for v in raw_rgb]
    return (hist_unit, rgb_unit)


def _dot(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class PokemonIconMatcher:
    """Matches circular HP-bar Pokémon icons against the local Home 3D icon DB."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path or get_icon_db_path()
        self._entries: list[tuple[int, str, list[float], list[float], list[float]]] = []
        self._loaded = False

    def ensure_loaded(self) -> bool:
        if self._loaded:
            return len(self._entries) > 0
        self._loaded = True
        if not self._db_path.exists():
            return False
        with gzip.open(self._db_path, "rb") as gz:
            data = json.loads(gz.read().decode("utf-8"))
        for item in data.get("pokemon", []):
            h_raw = [float(v) for v in item["h"]]
            h_norm = math.sqrt(sum(v * v for v in h_raw)) or 1.0
            h_unit = [v / h_norm for v in h_raw]

            g_raw = [float(v) for v in item["g"]]
            g_norm = math.sqrt(sum(v * v for v in g_raw)) or 1.0
            g_unit = [v / g_norm for v in g_raw]

            gf_raw = [float(v) for v in item["gf"]]
            gf_norm = math.sqrt(sum(v * v for v in gf_raw)) or 1.0
            gf_unit = [v / gf_norm for v in gf_raw]

            self._entries.append(
                (int(item["id"]), str(item["name"]), h_unit, g_unit, gf_unit)
            )
        return len(self._entries) > 0

    def match_image(
        self, crop: Image.Image, *, side: str = "opponent", top_k: int = 3
    ) -> list[IconMatch]:
        if not self.ensure_loaded():
            return []
        q_hist, q_rgb = extract_query_features(crop, side=side)
        scored: list[IconMatch] = []
        for pid, name, h_unit, g_unit, gf_unit in self._entries:
            s_hist = _dot(q_hist, h_unit)
            s_rgb = max(_dot(q_rgb, g_unit), _dot(q_rgb, gf_unit))
            score = 0.65 * s_hist + 0.35 * s_rgb
            scored.append(IconMatch(species_id=pid, korean_name=name, score=score))
        scored.sort(key=lambda m: m.score, reverse=True)
        return scored[:top_k]

    def scan_game_window(
        self, game_rect: tuple[int, int, int, int], *, top_k: int = 3
    ) -> tuple[list[IconMatch], list[IconMatch]]:
        """Capture fixed opponent (top-right) & player (bottom-left) HP icons and match them."""
        left, top, width, height = game_rect
        opp_box = (
            left + int(width * OPPONENT_ICON_ROI[0]),
            top + int(height * OPPONENT_ICON_ROI[1]),
            left + int(width * OPPONENT_ICON_ROI[2]),
            top + int(height * OPPONENT_ICON_ROI[3]),
        )
        plr_box = (
            left + int(width * PLAYER_ICON_ROI[0]),
            top + int(height * PLAYER_ICON_ROI[1]),
            left + int(width * PLAYER_ICON_ROI[2]),
            top + int(height * PLAYER_ICON_ROI[3]),
        )
        opp_crop = ImageGrab.grab(bbox=opp_box, all_screens=True)
        plr_crop = ImageGrab.grab(bbox=plr_box, all_screens=True)
        return (
            self.match_image(opp_crop, side="opponent", top_k=top_k),
            self.match_image(plr_crop, side="player", top_k=top_k),
        )
