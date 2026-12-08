"""100% local OpenCV chroma-keyed SQDIFF + edge hybrid template matcher."""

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
# inside the active (letterbox-stripped) Pokémon Champions battle video frame:
OPPONENT_ICON_ROI: tuple[float, float, float, float] = (0.798, 0.052, 0.868, 0.175)
PLAYER_ICON_ROI: tuple[float, float, float, float] = (0.010, 0.830, 0.080, 0.952)

_MATCH_SCALES = (0.85, 1.0, 1.18, 1.35)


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


def detect_active_video_rect(
    pane_rect: tuple[int, int, int, int],
) -> tuple[tuple[int, int, int, int], Image.Image]:
    """Capture pane_rect, strip uniform solid-color letterbox bars, and return (active_rect, full_img)."""
    left, top, width, height = pane_rect
    full_img = ImageGrab.grab(
        bbox=(left, top, left + width, top + height), all_screens=True
    ).convert("RGB")
    arr = np.array(full_img, dtype=np.float32)

    row_std = arr.std(axis=(1, 2))
    col_std = arr.std(axis=(0, 2))
    rows = np.where(row_std > 6.0)[0]
    cols = np.where(col_std > 6.0)[0]

    if len(rows) < 60 or len(cols) < 100:
        return (pane_rect, full_img)

    vx1, vx2 = int(cols[0]), int(cols[-1]) + 1
    vy1, vy2 = int(rows[0]), int(rows[-1]) + 1
    active_rect = (left + vx1, top + vy1, vx2 - vx1, vy2 - vy1)
    active_img = full_img.crop((vx1, vy1, vx2, vy2))
    return (active_rect, active_img)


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


def _prep_query(crop: Image.Image, *, side: str) -> tuple[np.ndarray, np.ndarray]:
    """Chroma-key out HUD card background and normalize height to 48px."""
    rgb = np.array(crop.convert("RGB"), dtype=np.uint8)
    r = rgb[:, :, 0].astype(np.int32)
    g = rgb[:, :, 1].astype(np.int32)
    b = rgb[:, :, 2].astype(np.int32)
    if side == "opponent":
        bg = (r > 150) & (g < 110) & (b > 70) & ((r - g) > 70)
    else:
        bg = (b > 165) & ((b - r) > 35) & ((b - g) > 35)
    rgb[bg] = 0

    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    h, w = bgr.shape[:2]
    nh = 48
    nw = max(32, int(round(w * nh / max(h, 1))))
    resized = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    return (resized, _compute_edge_map(resized))


class PokemonIconMatcher:
    """Matches HP-bar Pokémon icons using chroma-keyed SQDIFF + Sobel edge hybrid matching."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._db_path = db_path or get_icon_db_path()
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
            pid = int(item["id"])
            name = str(item["name"])
            for field in ("t", "ts"):
                b64_val = item.get(field)
                if not b64_val:
                    continue
                raw = base64.b64decode(b64_val)
                rgba = np.frombuffer(raw, dtype=np.uint8).reshape((size, size, 4))
                alpha = rgba[:, :, 3]
                mask = np.where(alpha > 80, np.uint8(255), np.uint8(0))
                if int(mask.sum()) < 255 * 20:
                    continue

                bgr = cv2.cvtColor(rgba[:, :, :3], cv2.COLOR_RGB2BGR)
                bgr_masked = cv2.bitwise_and(bgr, bgr, mask=mask)
                edge = _compute_edge_map(bgr_masked)

                bgr_flip = cv2.flip(bgr, 1)
                edge_flip = cv2.flip(edge, 1)
                mask_flip = cv2.flip(mask, 1)
                self._entries.append(
                    (
                        pid,
                        name,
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

        q_bgr, q_edge = _prep_query(crop, side=side)
        qh, qw = q_bgr.shape[:2]

        best_by_name: dict[str, IconMatch] = {}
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

                    res_sq = cv2.matchTemplate(
                        q_bgr, sbgr, cv2.TM_SQDIFF_NORMED, mask=smask
                    )
                    min_sq, _, _, _ = cv2.minMaxLoc(res_sq)

                    res_e = cv2.matchTemplate(
                        q_edge, sedge, cv2.TM_CCOEFF_NORMED, mask=smask
                    )
                    _, e_val, _, _ = cv2.minMaxLoc(res_e)

                    if not (np.isfinite(min_sq) and np.isfinite(e_val)):
                        continue

                    color_sim = 1.0 - float(min_sq)
                    combined = 0.88 * color_sim + 0.12 * float(e_val)
                    if combined > best_score:
                        best_score = combined

            if best_score > -1.0:
                prev = best_by_name.get(name)
                if prev is None or best_score > prev.score:
                    best_by_name[name] = IconMatch(
                        species_id=pid, korean_name=name, score=best_score
                    )

        scored = sorted(best_by_name.values(), key=lambda m: m.score, reverse=True)
        return scored[:top_k]

    def scan_active_video(
        self, active_img: Image.Image, *, top_k: int = 3
    ) -> tuple[list[IconMatch], list[IconMatch]]:
        """Match opponent (top-right) & player (bottom-left) icons from a letterbox-stripped frame."""
        vw, vh = active_img.size
        opp_crop = active_img.crop(
            (
                int(vw * OPPONENT_ICON_ROI[0]),
                int(vh * OPPONENT_ICON_ROI[1]),
                int(vw * OPPONENT_ICON_ROI[2]),
                int(vh * OPPONENT_ICON_ROI[3]),
            )
        )
        plr_crop = active_img.crop(
            (
                int(vw * PLAYER_ICON_ROI[0]),
                int(vh * PLAYER_ICON_ROI[1]),
                int(vw * PLAYER_ICON_ROI[2]),
                int(vh * PLAYER_ICON_ROI[3]),
            )
        )
        return (
            self.match_image(opp_crop, side="opponent", top_k=top_k),
            self.match_image(plr_crop, side="player", top_k=top_k),
        )
