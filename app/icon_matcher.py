"""100% local OpenCV color + edge hybrid template matcher (supports normal & Shiny Pokémon)."""

from __future__ import annotations

import base64
import gzip
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageGrab

# Fixed relative [x1, y1, x2, y2] ratios for the HP-bar Pokémon portrait badges
# inside the Pokémon Champions 16:9 battle viewport:
OPPONENT_ICON_ROI: tuple[float, float, float, float] = (0.798, 0.052, 0.868, 0.175)
PLAYER_ICON_ROI: tuple[float, float, float, float] = (0.010, 0.830, 0.080, 0.952)

_MATCH_SCALES = (0.72, 0.85, 1.0)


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


def _compute_edge_map(bgr: np.ndarray) -> np.ndarray:
    """Compute color-invariant Sobel gradient magnitude map (handles Shiny recolors)."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    mag = cv2.magnitude(gx, gy)
    mx = float(mag.max())
    if mx > 1e-6:
        mag = (mag / mx) * 255.0
    return mag.astype(np.uint8)


def _prep_query(crop: Image.Image) -> tuple[np.ndarray, np.ndarray]:
    """Normalize query crop to a fixed ~48px BGR + edge map."""
    rgb = np.array(crop.convert("RGB"), dtype=np.uint8)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    h, w = bgr.shape[:2]
    target = 48
    scale = target / float(max(h, w, 1))
    nh = max(24, int(round(h * scale)))
    nw = max(24, int(round(w * scale)))
    resized = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    return (resized, _compute_edge_map(resized))


class PokemonIconMatcher:
    """Matches HP-bar Pokémon icons using color + edge hybrid OpenCV template matching."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path or get_icon_db_path()
        # (id, name, bgr, edge, mask, bgr_flip, edge_flip, mask_flip)
        self._entries: list[
            tuple[
                int,
                str,
                np.ndarray,
                np.ndarray,
                np.ndarray,
                np.ndarray,
                np.ndarray,
                np.ndarray,
            ]
        ] = []
        self._loaded = False

    def ensure_loaded(self) -> bool:
        if self._loaded:
            return len(self._entries) > 0
        self._loaded = True
        if not self._db_path.exists():
            return False
        with gzip.open(self._db_path, "rb") as gz:
            data = json.loads(gz.read().decode("utf-8"))

        size = int(data.get("size", 28))
        for item in data.get("pokemon", []):
            raw = base64.b64decode(item["t"])
            rgba = np.frombuffer(raw, dtype=np.uint8).reshape((size, size, 4))
            alpha = rgba[:, :, 3]
            mask = np.where(alpha > 80, np.uint8(255), np.uint8(0))
            if int(mask.sum()) < 255 * 20:
                continue

            bgr = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_RGB2BGR)
            # Zero out transparent background so Sobel captures exact silhouette contour
            bgr_masked = cv2.bitwise_and(bgr, bgr, mask=mask)
            edge = _compute_edge_map(bgr_masked)

            bgr_flip = cv2.flip(bgr, 1)
            edge_flip = cv2.flip(edge, 1)
            mask_flip = cv2.flip(mask, 1)
            self._entries.append(
                (
                    int(item["id"]),
                    str(item["name"]),
                    bgr,
                    edge,
                    mask,
                    bgr_flip,
                    edge_flip,
                    mask_flip,
                )
            )
        return len(self._entries) > 0

    def match_image(
        self, crop: Image.Image, *, side: str = "opponent", top_k: int = 3
    ) -> list[IconMatch]:
        if not self.ensure_loaded():
            return []

        q_bgr, q_edge = _prep_query(crop)
        qh, qw = q_bgr.shape[:2]

        scored: list[IconMatch] = []
        for pid, name, bgr, edge, mask, bgr_f, edge_f, mask_f in self._entries:
            best_score = -1.0
            for scale in _MATCH_SCALES:
                th = max(12, int(round(bgr.shape[0] * scale)))
                tw = max(12, int(round(bgr.shape[1] * scale)))
                if th >= qh or tw >= qw:
                    continue
                for tbgr, tedge, tmask in ((bgr, edge, mask), (bgr_f, edge_f, mask_f)):
                    if scale != 1.0:
                        sbgr = cv2.resize(tbgr, (tw, th), interpolation=cv2.INTER_AREA)
                        sedge = cv2.resize(tedge, (tw, th), interpolation=cv2.INTER_AREA)
                        smask = cv2.resize(tmask, (tw, th), interpolation=cv2.INTER_NEAREST)
                    else:
                        sbgr, sedge, smask = tbgr, tedge, tmask

                    res_c = cv2.matchTemplate(
                        q_bgr, sbgr, cv2.TM_CCOEFF_NORMED, mask=smask
                    )
                    _, c_val, _, _ = cv2.minMaxLoc(res_c)

                    res_e = cv2.matchTemplate(
                        q_edge, sedge, cv2.TM_CCOEFF_NORMED, mask=smask
                    )
                    _, e_val, _, _ = cv2.minMaxLoc(res_e)

                    if not (np.isfinite(c_val) and np.isfinite(e_val)):
                        continue

                    # Normal Pokémon benefit from color+edge; Shiny Pokémon stay strong via edge
                    combined = max(0.75 * float(c_val) + 0.25 * float(e_val), 0.78 * float(e_val))
                    if combined > best_score:
                        best_score = combined

            if best_score > -1.0:
                scored.append(IconMatch(species_id=pid, korean_name=name, score=best_score))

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
