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

# Unity CanvasScaler (Match Height) corner-anchored HUD offsets (in fractions of active video HEIGHT).
# Works identically across 16:9 (1920x1080), 16:10 (Galaxy Tab), and 20:9/21:9 (Galaxy S26 Ultra)!
# Opponent HP icon is anchored to TOP-RIGHT; Player HP icon is anchored to BOTTOM-LEFT.
OPPONENT_ICON_H_OFFSET: tuple[float, float, float, float] = (0.435, 0.048, 0.265, 0.178)  # (from_right_1, y1, from_right_2, y2)
PLAYER_ICON_H_OFFSET: tuple[float, float, float, float] = (0.018, 0.828, 0.175, 0.954)    # (from_left_1, y1, from_left_2, y2)

# Legacy fallback ratios (kept for backward compatibility)
OPPONENT_ICON_ROI: tuple[float, float, float, float] = (0.798, 0.052, 0.868, 0.175)
PLAYER_ICON_ROI: tuple[float, float, float, float] = (0.010, 0.830, 0.080, 0.952)

_MATCH_SCALES = (0.95, 1.15, 1.35, 1.55)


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
    """Chroma-key out HUD card background & slanted border, then normalize height to 48px."""
    rgb = np.array(crop.convert("RGB"), dtype=np.uint8)
    h, w = rgb.shape[:2]
    r = rgb[:, :, 0].astype(np.int32)
    g = rgb[:, :, 1].astype(np.int32)
    b = rgb[:, :, 2].astype(np.int32)
    if side == "opponent":
        # Tight blue floor (b > 95) preserves red/orange Pokémon (e.g. 라우드본, 염무왕)
        # while still chroma-keying out the magenta HP-card background (b ~ 115-160).
        bg = (r > 155) & (g < 110) & (b > 95) & ((r - g) > 70)
        pink = (r > 160) & (b > 110) & ((r - g) > 45)
        for y in range(h):
            xs = np.where(pink[y, : int(w * 0.45)])[0]
            if len(xs) > 0:
                bg[y, : int(xs[0])] = True
    else:
        # Periwinkle/lavender player HP card always has very high (B - G) (~75-110), even when
        # red/orange arena fire bleeds through the semi-transparent card. Requiring (b - g) > 62
        # & g < 170 cleanly removes the entire card while preserving 파라블레이즈, 이로치 돌핀맨 & 꿀꺽몬!
        bg = (
            (r > 95)
            & (g > 95)
            & (g < 170)
            & (b > 180)
            & (np.abs(r - g) <= 32)
            & ((b - r) > 35)
            & ((b - g) > 55)
        )
        # Lime-green HUD border has high green, low blue, and g >= r - 20.
        lime = (g > 155) & ((g - b) > 55) & ((r - g) < 20)
        # 1) Top border: find the FIRST lime pixel near the top edge (y < 20%) and mask above it + border thickness
        for x in range(w):
            ys = np.where(lime[: int(h * 0.20), x])[0]
            if len(ys) > 0:
                bg[: min(h, int(ys[0]) + 4), x] = True
            else:
                bg[: int(h * 0.14), x] = True
        # 2) Left slanted border: find the FIRST lime pixel from the left (x < 35%) — NEVER xs[-1],
        #    so green/yellow Pokémon (나무킹, 마기라스, 레지에레키, 라이츄, 가디안) are never sliced!
        for y in range(h):
            xs = np.where(lime[y, : int(w * 0.35)])[0]
            if len(xs) > 0:
                bg[y, : min(w, int(xs[0]) + 4)] = True
        # 3) Bottom-right green HP bar frame (only far bottom-right corner)
        for x in range(int(w * 0.65), w):
            ys = np.where(lime[int(h * 0.60) :, x])[0]
            if len(ys) > 0:
                bg[int(h * 0.60) + int(ys[0]) :, x] = True
        # 4) White nickname text on the far right side (never delete white Pokémon in the icon center!)
        white = (r > 210) & (g > 210) & (b > 210)
        bg[: int(h * 0.60), int(w * 0.72) :] |= white[: int(h * 0.60), int(w * 0.72) :]
    rgb[bg] = 0

    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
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
        # Pre-resized & pre-masked scale/flip variants for ~2.5x faster matching
        self._scaled_variants: list[
            tuple[int, str, list[tuple[int, int, np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]]]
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

                # Tight-crop transparent margins so wide/flat Pokémon (e.g. 라우드본)
                # can align flush with the bottom of the 48px query at higher scales.
                ys, xs = np.where(mask > 128)
                y1, y2 = int(ys.min()), int(ys.max()) + 1
                x1, x2 = int(xs.min()), int(xs.max()) + 1
                rgba_tight = rgba[y1:y2, x1:x2]
                mask = mask[y1:y2, x1:x2]

                bgr = cv2.cvtColor(rgba_tight[:, :, :3], cv2.COLOR_RGB2BGR)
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
                variants: list[tuple[int, int, np.ndarray, np.ndarray, np.ndarray, np.ndarray, float]] = []
                for scale in _MATCH_SCALES:
                    th = max(8, int(round(bgr.shape[0] * scale)))
                    tw = max(6, int(round(bgr.shape[1] * scale)))
                    for tbgr, tedge, tmask in ((bgr, edge, mask), (bgr_flip, edge_flip, mask_flip)):
                        if scale != 1.0:
                            sbgr = cv2.resize(tbgr, (tw, th), interpolation=cv2.INTER_AREA)
                            sedge = cv2.resize(tedge, (tw, th), interpolation=cv2.INTER_AREA)
                            smask = cv2.resize(tmask, (tw, th), interpolation=cv2.INTER_NEAREST)
                        else:
                            sbgr, sedge, smask = tbgr, tedge, tmask
                        sbgr_m = cv2.bitwise_and(sbgr, sbgr, mask=smask)
                        fg = smask > 128
                        t_fg = sbgr_m[fg].astype(np.float32)
                        t_fg_sq = float((t_fg**2).sum())
                        variants.append((tw, th, sbgr_m, sedge, fg, t_fg, t_fg_sq))
                self._scaled_variants.append((pid, name, variants))
        return len(self._entries) > 0

    def match_image(
        self, crop: Image.Image, *, side: str = "opponent", top_k: int = 3
    ) -> list[IconMatch]:
        if not self.ensure_loaded():
            return []

        q_bgr, q_edge = _prep_query(crop, side=side)
        qh, qw = q_bgr.shape[:2]
        q_fg = q_bgr.sum(axis=2) > 45
        q_fg_total = max(1, int(q_fg.sum()))

        best_by_name: dict[str, IconMatch] = {}
        for pid, name, variants in self._scaled_variants:
            best_score = -1.0
            for tw, th, sbgr_m, sedge, fg, t_fg, t_fg_sq in variants:
                if th >= qh or tw >= qw:
                    continue

                res_full = cv2.matchTemplate(q_bgr, sbgr_m, cv2.TM_SQDIFF_NORMED)
                min_full, _, min_loc, _ = cv2.minMaxLoc(res_full)
                if not np.isfinite(min_full):
                    continue

                lx, ly = min_loc
                patch_bgr = q_bgr[ly : ly + th, lx : lx + tw]
                patch_e = q_edge[ly : ly + th, lx : lx + tw]

                p_fg = patch_bgr[fg].astype(np.float32)
                denom = float(np.sqrt(float((p_fg**2).sum()) * t_fg_sq)) + 1e-6
                fg_sim = max(
                    0.0, 1.0 - float(((p_fg - t_fg) ** 2).sum()) / (2.0 * denom)
                )

                res_e = cv2.matchTemplate(patch_e, sedge, cv2.TM_CCOEFF_NORMED)
                e_val = float(res_e[0, 0]) if np.isfinite(res_e[0, 0]) else 0.0

                full_sim = 1.0 - float(min_full)
                # Reward templates that cover the actual foreground silhouette without leaving spill
                coverage = int(q_fg[ly : ly + th, lx : lx + tw].sum()) / q_fg_total
                combined = (
                    0.40 * full_sim
                    + 0.30 * fg_sim
                    + 0.15 * e_val
                    + 0.15 * coverage
                )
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
        """Match opponent (top-right) & player (bottom-left) icons using height-anchored Unity ROIs."""
        vw, vh = active_img.size
        opp_x1 = max(0, vw - int(vh * OPPONENT_ICON_H_OFFSET[0]))
        opp_y1 = max(0, int(vh * OPPONENT_ICON_H_OFFSET[1]))
        opp_x2 = min(vw, vw - int(vh * OPPONENT_ICON_H_OFFSET[2]))
        opp_y2 = min(vh, int(vh * OPPONENT_ICON_H_OFFSET[3]))

        plr_x1 = max(0, int(vh * PLAYER_ICON_H_OFFSET[0]))
        plr_y1 = max(0, int(vh * PLAYER_ICON_H_OFFSET[1]))
        plr_x2 = min(vw, int(vh * PLAYER_ICON_H_OFFSET[2]))
        plr_y2 = min(vh, int(vh * PLAYER_ICON_H_OFFSET[3]))

        opp_crop = active_img.crop((opp_x1, opp_y1, opp_x2, opp_y2))
        plr_crop = active_img.crop((plr_x1, plr_y1, plr_x2, plr_y2))
        return (
            self.match_image(opp_crop, side="opponent", top_k=top_k),
            self.match_image(plr_crop, side="player", top_k=top_k),
        )
