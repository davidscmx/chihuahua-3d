#!/usr/bin/env python3
"""Render crisp Plaza de Armas + Catedral atrium floor texture to public/chihuahua-3d/plaza-de-armas-ground.png."""
from __future__ import annotations

import json
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import PUBLIC_DIR, REPO_ROOT, ensure_dirs

BLOCK_JSON = REPO_ROOT / "scripts" / "design" / "chihuahua-plaza" / "block.json"

# Block-space bounds enclosing Catedral atrium (way/700976260) and Plaza de Armas (way/700974776)
LEFT_M = -44.0
TOP_M = -30.0
WIDTH_M = 158.0
DEPTH_M = 66.0
FINAL_PPM = 10
HI_SCALE = 2
PPM = FINAL_PPM * HI_SCALE

ANGLE_RAD = math.radians(43.0)


def block_to_wgs84(x: float, z: float) -> list[float]:
    """Match scripts/design/chihuahua-plaza/export.mjs 43-deg block-to-WGS84 transform."""
    east_m = x * math.cos(ANGLE_RAD) + z * math.sin(ANGLE_RAD)
    south_m = z * math.cos(ANGLE_RAD) - x * math.sin(ANGLE_RAD)
    return [
        round(-106.0773685 + east_m / 97780.0, 8),
        round(28.635933 - south_m / 110830.0, 8),
    ]


def to_px(x: float, z: float) -> tuple[float, float]:
    return ((x - LEFT_M) * PPM, (z - TOP_M) * PPM)


def quad_pts(p0: tuple[float, float], p1: tuple[float, float], p2: tuple[float, float], steps: int = 16) -> list[tuple[float, float]]:
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        pts.append((
            mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0],
            mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1],
        ))
    return pts


def cubic_pts(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    steps: int = 20,
) -> list[tuple[float, float]]:
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        mt = 1.0 - t
        mt2 = mt * mt
        t2 = t * t
        pts.append((
            mt2 * mt * p0[0] + 3 * mt2 * t * p1[0] + 3 * mt * t2 * p2[0] + t2 * t * p3[0],
            mt2 * mt * p0[1] + 3 * mt2 * t * p1[1] + 3 * mt * t2 * p2[1] + t2 * t * p3[1],
        ))
    return pts


def transform_garden_pts(
    pts: list[tuple[float, float]],
    kiosk_x: float,
    kiosk_z: float,
    quadrant: int,
) -> list[tuple[float, float]]:
    a = quadrant * math.pi / 2.0
    ca, sa = math.cos(a), math.sin(a)
    out = []
    for lx, ly in pts:
        rx = lx * ca - ly * sa
        ry = lx * sa + ly * ca
        bx = kiosk_x + 0.91 * rx
        bz = kiosk_z + 1.02 * ry
        out.append(to_px(bx, bz))
    return out


def corner_bed_local() -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = [(2.5, -19.0), (18.7, -19.0)]
    pts.extend(quad_pts(pts[-1], (19.2, -19.0), (19.2, -18.5)))
    pts.append((19.2, -2.8))
    pts.extend(quad_pts(pts[-1], (19.0, -2.1), (18.5, -2.9)))
    pts.extend(cubic_pts(pts[-1], (15.6, -8.4), (11.7, -10.1), (9.2, -10.1)))
    pts.extend(cubic_pts(pts[-1], (8.0, -14.0), (5.6, -17.0), (2.5, -18.6)))
    return pts


def petal_bed_local() -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = [(0.0, -16.6)]
    pts.extend(cubic_pts(pts[-1], (2.8, -15.3), (4.7, -12.2), (4.6, -9.7)))
    pts.extend(quad_pts(pts[-1], (4.5, -8.6), (3.4, -8.9)))
    pts.extend(quad_pts(pts[-1], (0.0, -10.0), (-3.5, -8.9)))
    pts.extend(quad_pts(pts[-1], (-4.8, -8.6), (-4.6, -10.0)))
    pts.extend(cubic_pts(pts[-1], (-4.1, -13.0), (-2.4, -15.4), (0.0, -16.6)))
    return pts


def fill_stone_slabs(
    w: int,
    h: int,
    base_rgb: tuple[int, int, int],
    mortar_rgb: tuple[int, int, int],
    jitter: int,
    slab_w_m: float,
    slab_h_m: float,
    seed: int,
) -> Image.Image:
    rng = random.Random(seed)
    img = Image.new("RGBA", (w, h), (*mortar_rgb, 255))
    draw = ImageDraw.Draw(img)
    sw = max(8, int(round(slab_w_m * PPM)))
    sh = max(6, int(round(slab_h_m * PPM)))
    gap = max(1, int(round(0.06 * PPM)))
    rows = h // sh + 2
    cols = w // sw + 3
    for row in range(rows):
        y0 = row * sh
        x_shift = -(sw // 2) if (row % 2 == 1) else 0
        for col in range(-1, cols):
            x0 = col * sw + x_shift
            d = rng.randint(-jitter, jitter)
            r = max(0, min(255, base_rgb[0] + d + rng.randint(-2, 2)))
            g = max(0, min(255, base_rgb[1] + d + rng.randint(-2, 2)))
            b = max(0, min(255, base_rgb[2] + d))
            draw.rectangle([x0 + gap, y0 + gap, x0 + sw - gap, y0 + sh - gap], fill=(r, g, b, 255))
    return img


def composite_masked(dst: Image.Image, src: Image.Image, mask_poly: list[tuple[float, float]]) -> None:
    mask = Image.new("L", dst.size, 0)
    ImageDraw.Draw(mask).polygon(mask_poly, fill=255)
    clipped = Image.new("RGBA", dst.size, (0, 0, 0, 0))
    clipped.paste(src, (0, 0), mask)
    dst.alpha_composite(clipped)


def main() -> None:
    ensure_dirs()
    data = json.loads(BLOCK_JSON.read_text(encoding="utf-8"))
    feats = {f["id"]: f for f in data["features"]}

    atrium_poly = [to_px(x, z) for x, z in feats[700976260]["path"]]
    plaza_poly = [to_px(x, z) for x, z in feats[700974776]["path"]]
    ring_raw = feats[700974770]["path"]
    ring_xs = [p[0] for p in ring_raw]
    ring_zs = [p[1] for p in ring_raw]
    kiosk_x = (min(ring_xs) + max(ring_xs)) * 0.5
    kiosk_z = (min(ring_zs) + max(ring_zs)) * 0.5
    ring_poly = [to_px(x, z) for x, z in ring_raw]

    w_hi = int(round(WIDTH_M * PPM))
    h_hi = int(round(DEPTH_M * PPM))
    out = Image.new("RGBA", (w_hi, h_hi), (0, 0, 0, 0))

    # 1. Catedral atrium warm rosy-cantera courtyard pavers
    atrium_tex = fill_stone_slabs(
        w_hi,
        h_hi,
        base_rgb=(223, 206, 182),
        mortar_rgb=(199, 180, 154),
        jitter=7,
        slab_w_m=1.5,
        slab_h_m=0.85,
        seed=1725,
    )
    composite_masked(out, atrium_tex, atrium_poly)
    draw_out = ImageDraw.Draw(out)
    draw_out.line([*atrium_poly, atrium_poly[0]], fill=(180, 158, 130, 255), width=max(2, int(0.32 * PPM)))

    # 2. Plaza de Armas cantera stone floor + radial walk + central bandstand apron
    plaza_layer = fill_stone_slabs(
        w_hi,
        h_hi,
        base_rgb=(192, 186, 174),
        mortar_rgb=(156, 150, 139),
        jitter=9,
        slab_w_m=1.6,
        slab_h_m=0.8,
        seed=1709,
    )
    draw_p = ImageDraw.Draw(plaza_layer)

    # Subtle radial diagonal stone runners toward plaza corners and cardinal gates
    kx_px, kz_px = to_px(kiosk_x, kiosk_z)
    for angle_deg in (0, 45, 90, 135, 180, 225, 270, 315):
        rad = math.radians(angle_deg)
        ex = kx_px + math.cos(rad) * 32.0 * PPM
        ey = kz_px + math.sin(rad) * 32.0 * PPM
        draw_p.line([(kx_px, kz_px), (ex, ey)], fill=(208, 200, 186, 255), width=max(2, int(2.6 * PPM)))

    # Central circular footway & stone octagon apron under kiosk
    draw_p.polygon(ring_poly, fill=(214, 204, 188, 255), outline=(154, 146, 134, 255))
    r_inner = 5.1 * PPM
    draw_p.ellipse(
        [kx_px - r_inner, kz_px - r_inner, kx_px + r_inner, kz_px + r_inner],
        fill=(206, 194, 174, 255),
        outline=(152, 142, 128, 255),
        width=max(2, int(0.22 * PPM)),
    )

    # 3. Baroque quatrefoil garden beds with lush dappled lawn and double cantera rims
    rng = random.Random(715076655)
    c_local = corner_bed_local()
    p_local = petal_bed_local()
    for q in range(4):
        for shape_pts in (transform_garden_pts(c_local, kiosk_x, kiosk_z, q), transform_garden_pts(p_local, kiosk_x, kiosk_z, q)):
            xs = [pt[0] for pt in shape_pts]
            ys = [pt[1] for pt in shape_pts]
            bx0, bx1 = max(0, int(min(xs)) - 2), min(w_hi, int(max(xs)) + 2)
            by0, by1 = max(0, int(min(ys)) - 2), min(h_hi, int(max(ys)) + 2)
            bed_img = Image.new("RGBA", (bx1 - bx0, by1 - by0), (112, 134, 78, 255))
            bed_draw = ImageDraw.Draw(bed_img)
            for j in range(360):
                ex = rng.uniform(0, bx1 - bx0)
                ey = rng.uniform(0, by1 - by0)
                rx = rng.uniform(0.18, 0.55) * PPM
                ry = rng.uniform(0.16, 0.48) * PPM
                col = (122, 144, 86, 255) if (j % 3) else (98, 120, 68, 255)
                bed_draw.ellipse([ex - rx, ey - ry, ex + rx, ey + ry], fill=col)

            bed_mask = Image.new("L", bed_img.size, 0)
            local_poly = [(pt[0] - bx0, pt[1] - by0) for pt in shape_pts]
            ImageDraw.Draw(bed_mask).polygon(local_poly, fill=255)
            plaza_layer.paste(bed_img, (bx0, by0), bed_mask)

            # Outer mortar shadow + crisp cream stone garden rim
            closed = [*shape_pts, shape_pts[0]]
            draw_p.line(closed, fill=(132, 129, 118, 255), width=max(2, int(0.46 * PPM)))
            draw_p.line(closed, fill=(215, 209, 196, 255), width=max(1, int(0.26 * PPM)))

    composite_masked(out, plaza_layer, plaza_poly)
    draw_out.line([*plaza_poly, plaza_poly[0]], fill=(143, 138, 126, 255), width=max(2, int(0.42 * PPM)))

    final_w = int(round(WIDTH_M * FINAL_PPM))
    final_h = int(round(DEPTH_M * FINAL_PPM))
    final_img = out.resize((final_w, final_h), Image.Resampling.LANCZOS)
    out_path = PUBLIC_DIR / "plaza-de-armas-ground.png"
    final_img.save(out_path, format="PNG", optimize=True)

    corners = [
        block_to_wgs84(LEFT_M, TOP_M),
        block_to_wgs84(LEFT_M + WIDTH_M, TOP_M),
        block_to_wgs84(LEFT_M + WIDTH_M, TOP_M + DEPTH_M),
        block_to_wgs84(LEFT_M, TOP_M + DEPTH_M),
    ]
    print(f"Wrote {out_path} ({out_path.stat().st_size / 1024:.1f} KB, {final_w}x{final_h})")
    print("PLAZA_GROUND_CORNERS [TL, TR, BR, BL]:", json.dumps(corners))


if __name__ == "__main__":
    main()
