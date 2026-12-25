#!/usr/bin/env python3
"""Generate public/chihuahua-3d/arboles.{bin,json} for GPU-instanced 3D Chihuahua trees."""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import shapely
from shapely import STRtree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    BBOX,
    CENTRO_BBOX,
    EARTH_RADIUS_M,
    PLAZA_DE_ARMAS_SQUARE_COORDS,
    PUBLIC_DIR,
    SCRATCH_DIR,
    ensure_dirs,
    lat_to_merc_y,
    load_hero_exclusion_polygons,
    load_rendered_water_polygons,
    lon_to_merc_x,
)

def plaza_block_to_wgs84(dx_from_kiosk: float, dz_from_kiosk: float) -> tuple[float, float]:
    """Convert offsets relative to Plaza de Armas kiosk in the 43-deg block frame to [lon, lat]."""
    kx, kz = 85.59, 3.67
    x = kx + dx_from_kiosk
    z = kz + dz_from_kiosk
    angle = math.radians(43.0)
    east_m = x * math.cos(angle) + z * math.sin(angle)
    south_m = z * math.cos(angle) - x * math.sin(angle)
    return (-106.0773685 + east_m / 97780.0, 28.635933 - south_m / 110830.0)

BLDG_PARQUET = SCRATCH_DIR / "buildings.parquet"
SEG_PARQUET = SCRATCH_DIR / "segments.parquet"
LU_PARQUET = SCRATCH_DIR / "land_use.parquet"
WATER_PARQUET = SCRATCH_DIR / "water.parquet"


def sample_polygon_points(poly: shapely.Polygon, spacing_deg: float, rng: np.random.Generator, cap: int = 800) -> list[tuple[float, float]]:
    minx, miny, maxx, maxy = poly.bounds
    if maxx <= minx or maxy <= miny:
        return []
    xs = np.arange(minx + spacing_deg * 0.4, maxx, spacing_deg)
    ys = np.arange(miny + spacing_deg * 0.4, maxy, spacing_deg)
    if len(xs) == 0 or len(ys) == 0:
        return []
    gx, gy = np.meshgrid(xs, ys)
    pts_x = gx.ravel() + rng.uniform(-spacing_deg * 0.35, spacing_deg * 0.35, gx.size)
    pts_y = gy.ravel() + rng.uniform(-spacing_deg * 0.35, spacing_deg * 0.35, gy.size)
    if len(pts_x) > cap * 3:
        idx = rng.choice(len(pts_x), size=cap * 3, replace=False)
        pts_x, pts_y = pts_x[idx], pts_y[idx]
    shapely.prepare(poly)
    mask = shapely.contains_xy(poly, pts_x, pts_y)
    pts_x, pts_y = pts_x[mask], pts_y[mask]
    if len(pts_x) > cap:
        idx = rng.choice(len(pts_x), size=cap, replace=False)
        pts_x, pts_y = pts_x[idx], pts_y[idx]
    return list(zip(pts_x.tolist(), pts_y.tolist()))


def main() -> None:
    ensure_dirs()
    rng = np.random.default_rng(1709)  # Chihuahua founding year 1709 seed

    # Load exclusion obstacles: buildings, roads, water, hero landmarks
    b_t = pq.read_table(BLDG_PARQUET, columns=["geometry"])
    b_geoms = [g for g in shapely.from_wkb(b_t["geometry"].to_pylist()) if g is not None and not g.is_empty]
    s_t = pq.read_table(SEG_PARQUET, columns=["geometry", "subtype", "class"])
    s_geoms = []
    for g, st, cl in zip(shapely.from_wkb(s_t["geometry"].to_pylist()), s_t["subtype"].to_pylist(), s_t["class"].to_pylist()):
        if g is None or g.is_empty or st != "road":
            continue
        pad = 0.00010 if cl in ("motorway", "trunk", "primary") else 0.000055
        s_geoms.append((g, pad, cl))

    w_geoms = [poly for poly, _ in load_rendered_water_polygons(WATER_PARQUET)]

    hero_excl = load_hero_exclusion_polygons()
    plaza_de_armas_poly = shapely.Polygon(PLAZA_DE_ARMAS_SQUARE_COORDS).buffer(0.00001)
    obstacles = [g.buffer(0.000015) for g in b_geoms] + [g.buffer(pad) for g, pad, _ in s_geoms] + w_geoms + hero_excl
    obs_tree = STRtree(obstacles)

    candidates: list[tuple[float, float, float, int]] = []  # lon, lat, height_m, variant
    curated_plaza_trees: list[tuple[float, float, float, int]] = []

    # 1. Explicit curated historic plaza & park groves
    # Place Plaza de Armas trees strictly inside its 4 baroque corner garden beds (zero trees on walkways/kiosk/benches)
    for sx, sy in ((-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)):
        bed_spots = [
            (sx * 12.2, sy * 12.6, 8.2, 2 if sy < 0 else 0),
            (sx * 14.8, sy * 8.2, 6.8, 1),
            (sx * 8.8, sy * 14.9, 6.6, 0 if sx > 0 else 2),
        ]
        for dx, dz, h, var in bed_spots:
            lon, lat = plaza_block_to_wgs84(dx, dz)
            curated_plaza_trees.append((lon, lat, h, var))

    curated_groves = [
        # Parque Lerdo alameda
        (shapely.box(-106.0734, 28.6301, -106.0715, 28.6321), 0.00013, 240, True),
        # Plaza Hidalgo perimeter
        (shapely.box(-106.0732, 28.6383, -106.0725, 28.6390), 0.00011, 80, True),
        # Parque El Palomar slopes
        (shapely.box(-106.0840, 28.6406, -106.0812, 28.6426), 0.00016, 280, True),
        # Presa El Rejón malecón shoreline loop
        (shapely.box(-106.1350, 28.6100, -106.1210, 28.6180), 0.00026, 420, False),
    ]
    for grove_poly, spacing, cap, in_historic in curated_groves:
        for lon, lat in sample_polygon_points(grove_poly, spacing, rng, cap=cap):
            h = float(rng.uniform(5.8, 12.2))
            roll = float(rng.random())
            var = 3 if (in_historic and roll < 0.14) else 2 if roll < 0.36 else int(rng.integers(0, 2))
            candidates.append((lon, lat, h, var))

    # 2. Urban parks, gardens, alamedas (Overture land_use)
    lu_t = pq.read_table(LU_PARQUET, columns=["geometry", "subtype", "class"])
    lu_geoms = shapely.from_wkb(lu_t["geometry"].to_pylist())
    lu_sub = lu_t["subtype"].to_pylist()
    lu_cls = lu_t["class"].to_pylist()
    cw, cs, ce, cn = CENTRO_BBOX
    clip_box = shapely.box(*BBOX)
    shapely.prepare(clip_box)
    for g, st, cl in zip(lu_geoms, lu_sub, lu_cls):
        if g is None or g.is_empty:
            continue
        stc, clc = str(st or "").lower(), str(cl or "").lower()
        if stc not in ("park", "recreation") and clc not in ("park", "garden", "recreation_ground", "grass"):
            continue
        if not g.is_valid:
            g = shapely.make_valid(g)
        g = g.intersection(clip_box)
        if g.is_empty:
            continue
        spacing = 0.00014 if (cw <= g.centroid.x <= ce and cs <= g.centroid.y <= cn) else 0.00024
        for poly in (list(g.geoms) if g.geom_type == "MultiPolygon" else [g]):
            if poly.geom_type != "Polygon" or poly.is_empty:
                continue
            for lon, lat in sample_polygon_points(poly, spacing, rng, cap=500):
                h = float(rng.uniform(5.2, 11.8))
                var = 2 if rng.random() < 0.22 else int(rng.integers(0, 2))
                candidates.append((lon, lat, h, var))

    # 3. Boulevard & avenida sidewalk trees computed via true perpendicular unit normal
    for g, pad, cl in s_geoms:
        if cl not in ("primary", "secondary", "tertiary"):
            continue
        length = g.length
        if length < 1e-5:
            continue
        step = 0.00019 if cl == "primary" else 0.00026
        n_steps = min(160, max(2, int(length / step)))
        offset = pad + 0.000038
        for k in range(1, n_steps):
            t_cur = k / n_steps
            pt = g.interpolate(t_cur, normalized=True)
            if cl == "tertiary" and not (cw <= pt.x <= ce and cs <= pt.y <= cn):
                continue
            p0 = g.interpolate(max(0.0, t_cur - 0.01), normalized=True)
            p1 = g.interpolate(min(1.0, t_cur + 0.01), normalized=True)
            dx = p1.x - p0.x
            dy = p1.y - p0.y
            seg_len = math.hypot(dx, dy)
            if seg_len < 1e-9:
                continue
            nx = -dy / seg_len
            ny = dx / seg_len
            side = 1.0 if (k % 2 == 0) else -1.0
            lon = pt.x + side * nx * offset
            lat = pt.y + side * ny * offset
            h = float(rng.uniform(4.8, 9.8))
            in_centro = (cw <= lon <= ce and cs <= lat <= cn)
            roll = float(rng.random())
            if in_centro and roll < 0.14:
                var = 3
            elif in_centro and roll < 0.42:
                var = 2
            else:
                var = int(rng.integers(0, 3))
            candidates.append((lon, lat, h, var))

    # Filter out any generic tree landing inside an obstacle or Plaza de Armas square
    bw, bs, be, bn = BBOX
    kept: list[tuple[float, float, float, int]] = list(curated_plaza_trees)
    pts = shapely.points([c[0] for c in candidates], [c[1] for c in candidates])
    hits = obs_tree.query(pts, predicate="intersects")
    blocked_idx = set(hits[0].tolist()) if len(hits) else set()
    shapely.prepare(plaza_de_armas_poly)
    for idx, (lon, lat, h, var) in enumerate(candidates):
        if idx in blocked_idx:
            continue
        if shapely.contains_xy(plaza_de_armas_poly, lon, lat):
            continue
        if not (bw <= lon <= be and bs <= lat <= bn):
            continue
        kept.append((lon, lat, h, var))

    # Pack into Tampico-compatible binary tile format:
    # 6 bytes little-endian per tree: <u2 x_in_tile, <u2 y_in_tile, u1 height_dm*2 (m*5), u1 variant
    n_zoom = 2 ** 14
    xs_m = np.array([lon_to_merc_x(t[0]) for t in kept], dtype=np.float64)
    ys_m = np.array([lat_to_merc_y(t[1]) for t in kept], dtype=np.float64)
    hs = np.array([t[2] for t in kept], dtype=np.float64)
    vars_arr = np.array([t[3] for t in kept], dtype=np.uint8)

    u = (xs_m / (math.pi * EARTH_RADIUS_M) + 1.0) * 0.5 * n_zoom
    v = (1.0 - ys_m / (math.pi * EARTH_RADIUS_M)) * 0.5 * n_zoom
    tx = u.astype(np.int64)
    ty = v.astype(np.int64)

    order = np.lexsort((-(hs + rng.uniform(0, 3, len(hs))), ty, tx))
    tx, ty, u, v, hs, vars_arr = tx[order], ty[order], u[order], v[order], hs[order], vars_arr[order]

    rec = np.zeros(len(tx), dtype=[("x", "<u2"), ("y", "<u2"), ("h", "u1"), ("v", "u1")])
    rec["x"] = np.clip((u - tx) * 65535.0, 0, 65535).astype(np.uint16)
    rec["y"] = np.clip((v - ty) * 65535.0, 0, 65535).astype(np.uint16)
    rec["h"] = np.clip(np.rint(hs * 5.0), 15, 255).astype(np.uint8)
    rec["v"] = vars_arr

    keys, starts, counts = np.unique(tx * 100000 + ty, return_index=True, return_counts=True)
    bin_path = PUBLIC_DIR / "arboles.bin"
    json_path = PUBLIC_DIR / "arboles.json"
    rec.tofile(bin_path)
    index = {f"14/{int(k // 100000)}/{int(k % 100000)}": [int(s) * 6, int(c)] for k, s, c in zip(keys, starts, counts)}
    json_path.write_text(json.dumps(index, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {bin_path} ({bin_path.stat().st_size / 1024:.1f} KB, {len(rec)} trees across {len(index)} z14 tiles)")


if __name__ == "__main__":
    main()
