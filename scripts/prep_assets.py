#!/usr/bin/env python3
"""Auto-rig Free Fire character PNGs (Head + Body with neck pivot) and prepare day/night cafe plates."""
import json
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "assets"
OUT = ROOT / "web" / "assets"
OUT.mkdir(parents=True, exist_ok=True)


def prep_backgrounds():
    """Slightly crop bottom-right corner watermark off bg_cafe_empty.jpg & create moody night plate."""
    bg = Image.open(SRC / "bg_cafe_empty.jpg").convert("RGB")
    w, h = bg.size
    # Tiny 6% crop on bottom/right removes corner sparkle while staying aligned cleanly
    # Actually keep exact framing for character/table registration and simply heal the bottom-right sparkle!
    arr = np.array(bg, dtype=np.float32)

    # Patch tiny bottom-right sparkle (~90x90 region in corner) with nearby sidewalk texture
    sx0, sx1 = int(w * 0.90), int(w * 0.985)
    sy0, sy1 = int(h * 0.935), int(h * 0.985)
    patch_src = arr[sy0:sy1, sx0 - (sx1 - sx0):sx0].copy()
    # Softly blend patch over sparkle corner
    mask_h, mask_w = sy1 - sy0, sx1 - sx0
    yy, xx = np.mgrid[0:mask_h, 0:mask_w]
    edge = np.minimum(np.minimum(xx, mask_w - 1 - xx), np.minimum(yy, mask_h - 1 - yy)) / 10.0
    edge = np.clip(edge, 0.0, 1.0)[:, :, None]
    arr[sy0:sy1, sx0:sx1] = arr[sy0:sy1, sx0:sx1] * (1.0 - edge) + patch_src * edge

    day = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode="RGB")
    day.save(OUT / "bg_day.jpg", quality=92)

    # Create twilight/night cafe plate: darken sky deeply to moody indigo-blue, keep warm cafe glow
    r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
    # Detect bright blue/cyan sky pixels mostly in top 58% of frame
    yy_full = np.linspace(0, 1, h)[:, None]
    sky_zone = np.clip((0.62 - yy_full) / 0.25, 0.0, 1.0)
    is_sky = np.clip(((b - r * 0.85) + (g - r * 0.95) * 0.35 + (r + g + b) / 6.0 - 40.0) / 80.0, 0.0, 1.0) * sky_zone

    night = arr.copy()
    # Base night grade (cool slate indigo shadows)
    night[:, :, 0] *= 0.42
    night[:, :, 1] *= 0.46
    night[:, :, 2] *= 0.62

    # Push sky even deeper navy-blue night (#0d1528 range)
    night[:, :, 0] = night[:, :, 0] * (1.0 - is_sky * 0.72) + 12.0 * is_sky * 0.72
    night[:, :, 1] = night[:, :, 1] * (1.0 - is_sky * 0.68) + 20.0 * is_sky * 0.68
    night[:, :, 2] = night[:, :, 2] * (1.0 - is_sky * 0.52) + 42.0 * is_sky * 0.52

    # Keep warm subtle cafe interior glow on right side
    xx_full = np.linspace(0, 1, w)[None, :]
    cafe_warm = np.exp(-(((xx_full - 0.84) / 0.19) ** 2 + ((yy_full - 0.48) / 0.16) ** 2))
    night[:, :, 0] += cafe_warm * 56.0
    night[:, :, 1] += cafe_warm * 34.0
    night[:, :, 2] += cafe_warm * 8.0

    Image.fromarray(np.clip(night, 0, 255).astype(np.uint8), mode="RGB").save(OUT / "bg_night.jpg", quality=92)
    print("Prepared bg_day.jpg & bg_night.jpg", (w, h))


def prep_table():
    img = Image.open(SRC / "table_chairs.png").convert("RGBA")
    img.save(OUT / "table_chairs.png")
    print("Copied table_chairs.png", img.size)


def split_character_head_body(src_name: str, prefix: str, head_x_frac: tuple[float, float], search_y_frac: tuple[float, float], fallback_neck_y: float):
    """Split pre-aligned RGBA character into head.png + body.png using automatic neck-pinch detection."""
    img = Image.open(SRC / src_name).convert("RGBA")
    arr = np.array(img, dtype=np.uint8)
    h, w, _ = arr.shape
    alpha = arr[:, :, 3]

    # Restrict horizontally around the character's head region to ignore arms/cups
    x0 = int(w * head_x_frac[0])
    x1 = int(w * head_x_frac[1])

    # Find top of head
    top_ys = np.where(alpha[:, x0:x1].max(axis=1) > 40)[0]
    head_top = int(top_ys[0]) if len(top_ys) else int(h * 0.38)

    # Scan candidate neck rows and find the minimum alpha width (true neck pinch)
    y_lo = max(head_top + int(h * 0.04), int(h * search_y_frac[0]))
    y_hi = int(h * search_y_frac[1])

    best_y = int(h * fallback_neck_y)
    best_width = 10**9
    for y in range(y_lo, y_hi):
        row = alpha[y, x0:x1] > 80
        width = int(row.sum())
        if width > 18 and width < best_width:
            best_width = width
            best_y = y

    # Find horizontal center of neck at best_y
    neck_xs = np.where(alpha[best_y, x0:x1] > 80)[0] + x0
    neck_cx = int(neck_xs.mean()) if len(neck_xs) else (x0 + x1) // 2

    # Slightly generous curved head mask so chin/jawline & headphones/ears stay 100% intact
    # Head mask extends slightly below neck row inside a narrow ellipse/neck column
    cut_y = best_y
    feather = 6

    head_mask = np.zeros((h, w), dtype=np.float32)
    # Above cut_y inside head horizontal zone -> 1.0
    yy, xx = np.mgrid[0:h, 0:w]
    in_head_x = (xx >= x0) & (xx <= x1)
    # Smoothly fade near bottom of neck so chin/neck rotates seamlessly over body collar
    head_keep = np.clip((cut_y + 16 - yy) / (feather * 2.5), 0.0, 1.0)
    # Also fade slightly horizontally outside head box just in case
    x_fade_l = np.clip((xx - x0) / 14.0, 0.0, 1.0)
    x_fade_r = np.clip((x1 - xx) / 14.0, 0.0, 1.0)
    head_mask = head_keep * x_fade_l * x_fade_r

    # Create head.png (same full 1125x2000 canvas or cropped with exact rig coords)
    head_arr = arr.copy()
    head_arr[:, :, 3] = np.clip(alpha.astype(np.float32) * head_mask, 0, 255).astype(np.uint8)
    head_img = Image.fromarray(head_arr, mode="RGBA")

    # Save body.png keeping a gentle neck stub behind the head so tilting NEVER reveals a gap!
    body_arr = arr.copy()
    # Remove only pixels cleanly ABOVE cut_y - 4 in the head box (keep neck stub behind jaw!)
    clear_above = np.clip((yy - (cut_y - 8)) / (feather * 2.5), 0.0, 1.0)
    body_mask = np.where(in_head_x, clear_above, 1.0)
    body_arr[:, :, 3] = np.clip(alpha.astype(np.float32) * body_mask, 0, 255).astype(np.uint8)
    body_img = Image.fromarray(body_arr, mode="RGBA")

    # Crop head tightly around its visible pixels (with padding) for crisp Three.js pivot group
    h_bbox = head_img.getbbox()
    if not h_bbox:
        raise RuntimeError(f"Empty head bbox for {prefix}")
    pad = 12
    hx0, hy0 = max(0, h_bbox[0] - pad), max(0, h_bbox[1] - pad)
    hx1, hy1 = min(w, h_bbox[2] + pad), min(h, h_bbox[3] + pad)
    head_crop = head_img.crop((hx0, hy0, hx1, hy1))

    body_img.save(OUT / f"{prefix}_body.png")
    head_crop.save(OUT / f"{prefix}_head.png")

    # Export exact normalized rig coordinates (origin top-left [0..1])
    rig = {
        "canvasW": w,
        "canvasH": h,
        "headBox": [hx0, hy0, hx1, hy1],
        "neckPivotPx": [neck_cx, cut_y + 4],
        "neckWidthPx": int(best_width),
    }
    print(f"Rigged {prefix}: neck=({neck_cx}, {cut_y}) width={best_width}px headBox={rig['headBox']}")
    return rig


if __name__ == "__main__":
    prep_backgrounds()
    prep_table()
    # ff_hero sits on RIGHT chair: head around x=[0.55..0.73], neck pinch around y=[0.46..0.52]
    hero_rig = split_character_head_body(
        "ff_hero.png",
        "ff_hero",
        head_x_frac=(0.54, 0.74),
        search_y_frac=(0.455, 0.515),
        fallback_neck_y=0.485,
    )
    # friend sits on LEFT chair: head around x=[0.21..0.38], neck pinch around y=[0.48..0.54]
    friend_rig = split_character_head_body(
        "friend.png",
        "friend",
        head_x_frac=(0.20, 0.39),
        search_y_frac=(0.485, 0.545),
        fallback_neck_y=0.510,
    )
    (OUT / "rigs.json").write_text(json.dumps({"ff_hero": hero_rig, "friend": friend_rig}, indent=2))
    print("Saved web/assets/rigs.json")
