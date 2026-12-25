#!/usr/bin/env python3
"""Build public/chihuahua-3d/relieve.pmtiles (z8-12 bare-earth DTM Terrarium WebP)."""
from __future__ import annotations

import io
import json
import math
import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

import mercantile
import numpy as np
from PIL import Image
from pmtiles.tile import Compression, TileType, zxy_to_tileid
from pmtiles.writer import Writer
import pyarrow.parquet as pq
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from scipy import ndimage
from shapely.geometry import shape

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BBOX, PUBLIC_DIR, REPO_ROOT, SCRATCH_DIR, ensure_dirs

TERRARIUM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
CACHE_DIR = SCRATCH_DIR / "terrarium"
BUILDINGS_PARQUET = SCRATCH_DIR / "buildings.parquet"
INEGI_DTM_TIF = SCRATCH_DIR / "inegi_dtm_2m.tif"
MAX_Z = int(os.environ.get("CHIHUAHUA_RELIEF_MAX_Z", "12"))
ORIGIN_SHIFT_3857 = 20037508.342789244
M_PER_LON = 111320.0 * math.cos(math.radians(28.636))
M_PER_LAT = 110830.0


def download_tile(z: int, x: int, y: int) -> tuple[int, int, int, bytes]:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached = CACHE_DIR / f"{z}_{x}_{y}.png"
    if cached.exists():
        return z, x, y, cached.read_bytes()
    url = TERRARIUM_URL.format(z=z, x=x, y=y)
    req = urllib.request.Request(url, headers={"User-Agent": "OdiseaChihuahuaAtlas/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    cached.write_bytes(data)
    return z, x, y, data


def decode_terrarium_bytes(png_bytes: bytes) -> np.ndarray:
    img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    arr = np.asarray(img, dtype=np.int64)
    return (arr[:, :, 0] * 256.0 + arr[:, :, 1] + arr[:, :, 2] / 256.0) - 32768.0


def encode_quantized_terrarium_webp(elev: np.ndarray) -> bytes:
    """Re-encode Terrarium elevation (meters) quantized to 1/16 m as lossless WebP."""
    q = np.round((elev + 32768.0) * 16.0).astype(np.int64) * 16
    q = np.clip(q, 0, (256 * 256 * 256) - 1)
    rgb = np.stack([(q >> 16) & 255, (q >> 8) & 255, q & 255], axis=-1).astype(np.uint8)
    out = io.BytesIO()
    Image.fromarray(rgb, mode="RGB").save(out, format="WEBP", lossless=True, quality=100, method=6)
    return out.getvalue()


def bilinear_sample(
    grid: np.ndarray, x0: int, y0: int, lon: float, lat: float, zoom: int = MAX_Z
) -> float:
    n_tiles = float(2**zoom)
    fx = (lon + 180.0) / 360.0 * n_tiles
    sl = math.sin(math.radians(lat))
    fy = (0.5 - math.log((1.0 + sl) / (1.0 - sl)) / (4.0 * math.pi)) * n_tiles
    gx = (fx - x0) * 256.0 - 0.5
    gy = (fy - y0) * 256.0 - 0.5
    h, w = grid.shape
    ix = max(0, min(w - 2, int(math.floor(gx))))
    iy = max(0, min(h - 2, int(math.floor(gy))))
    u = max(0.0, min(1.0, gx - ix))
    v = max(0.0, min(1.0, gy - iy))
    h0 = grid[iy, ix] * (1.0 - u) + grid[iy, ix + 1] * u
    h1 = grid[iy + 1, ix] * (1.0 - u) + grid[iy + 1, ix + 1] * u
    return float(h0 * (1.0 - v) + h1 * v)


def build_urban_weight_mask(
    raw_mosaic: np.ndarray,
    x0: int,
    y0: int,
    zoom: int = MAX_Z,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rasterize urban building centroids onto mosaic and return (urban_core, urban_dil, urban_w)."""
    h, w = raw_mosaic.shape
    if not BUILDINGS_PARQUET.exists():
        print(f"WARN: {BUILDINGS_PARQUET} not found; skipping bare-earth urban DTM filter")
        empty = np.zeros((h, w), dtype=bool)
        return empty, empty, np.zeros((h, w), dtype=np.float64)

    table = pq.read_table(BUILDINGS_PARQUET, columns=["bbox"])
    bbox_col = table["bbox"].combine_chunks()
    clon = 0.5 * (bbox_col.field("xmin").to_numpy() + bbox_col.field("xmax").to_numpy())
    clat = 0.5 * (bbox_col.field("ymin").to_numpy() + bbox_col.field("ymax").to_numpy())

    n_tiles = float(2**zoom)
    mx = (clon + 180.0) / 360.0 * n_tiles
    sin_lat = np.sin(np.radians(clat))
    my = (0.5 - np.log((1.0 + sin_lat) / (1.0 - sin_lat)) / (4.0 * math.pi)) * n_tiles
    px = np.floor((mx - x0) * 256.0).astype(np.int64)
    py = np.floor((my - y0) * 256.0).astype(np.int64)
    valid = (px >= 0) & (px < w) & (py >= 0) & (py < h)

    bldg_count = np.zeros((h, w), dtype=np.float64)
    np.add.at(bldg_count, (py[valid], px[valid]), 1.0)

    scale = 2 ** (zoom - 12)
    urban_core = bldg_count > 0
    urban_dil = ndimage.binary_dilation(urban_core, iterations=max(2, 2 * scale))
    urban_w = np.clip(
        ndimage.gaussian_filter(urban_dil.astype(np.float64), sigma=2.2 * scale) * 1.35,
        0.0,
        1.0,
    )
    urban_w = np.where((~urban_dil) & (raw_mosaic > 1650.0), 0.0, urban_w)
    return urban_core, urban_dil, urban_w


def load_inegi_dtm_on_mosaic(
    h: int,
    w: int,
    x0: int,
    y0: int,
    zoom: int,
    raw_mosaic: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Reproject INEGI 2m bare-earth MDT onto EPSG:3857 mosaic and compute 600m feather weights."""
    if not INEGI_DTM_TIF.exists():
        print(f"WARN: {INEGI_DTM_TIF} not found; using Terrarium-only fallback")
        empty = np.zeros((h, w), dtype=bool)
        return np.zeros((h, w), dtype=np.float64), np.zeros((h, w), dtype=np.float64), empty

    n_tiles = float(2**zoom)
    res_m = (2.0 * ORIGIN_SHIFT_3857) / (n_tiles * 256.0)
    left = -ORIGIN_SHIFT_3857 + x0 * 256.0 * res_m
    top = ORIGIN_SHIFT_3857 - y0 * 256.0 * res_m
    dst_transform = from_origin(left, top, res_m, res_m)

    inegi_grid = np.full((h, w), np.nan, dtype=np.float32)
    with rasterio.open(INEGI_DTM_TIF) as src:
        reproject(
            source=rasterio.band(src, 1),
            destination=inegi_grid,
            src_transform=src.transform,
            src_crs=src.crs,
            src_nodata=src.nodata if src.nodata is not None else np.nan,
            dst_transform=dst_transform,
            dst_crs="EPSG:3857",
            dst_nodata=np.nan,
            resampling=Resampling.average,
        )

    valid = np.isfinite(inegi_grid) & (inegi_grid > 500.0) & (inegi_grid < 4000.0)
    cov_pct = 100.0 * float(np.mean(valid))
    if not np.any(valid):
        print("WARN: INEGI MDT mosaic produced no valid pixels; falling back to Terrarium")
        return np.zeros((h, w), dtype=np.float64), np.zeros((h, w), dtype=np.float64), valid

    # Convert EPSG:3857 pixel size to ground meters at Chihuahua latitude for 600 m cosine feathering
    px_ground_m = res_m * math.cos(math.radians(28.636))
    dist_m = ndimage.distance_transform_edt(valid) * px_ground_m
    band = (dist_m >= 500.0) & (dist_m <= 1200.0) & valid
    if np.any(band):
        seam_diffs = inegi_grid[band].astype(np.float64) - raw_mosaic[band]
        print(
            f"INEGI MDT coverage: {cov_pct:.1f}% | 500-1200m border seam vs Terrarium: "
            f"median={np.median(seam_diffs):+.2f}m, p95_abs={np.percentile(np.abs(seam_diffs), 95):.2f}m"
        )
    else:
        print(f"INEGI MDT coverage: {cov_pct:.1f}%")

    u = np.clip(dist_m / 600.0, 0.0, 1.0)
    inegi_w = np.where(valid, 0.5 * (1.0 - np.cos(math.pi * u)), 0.0)
    return np.where(valid, inegi_grid.astype(np.float64), raw_mosaic), inegi_w, valid


def build_clean_mosaic(
    max_raw: dict[tuple[int, int], bytes],
    zoom: int = MAX_Z,
) -> tuple[
    int,
    int,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    list[tuple[str, float, float, list[tuple[float, float]]]],
]:
    xs = sorted({x for x, _ in max_raw})
    ys = sorted({y for _, y in max_raw})
    x0, y0 = xs[0], ys[0]
    h, w = len(ys) * 256, len(xs) * 256
    raw_mosaic = np.zeros((h, w), dtype=np.float64)
    for (tx, ty), png_bytes in max_raw.items():
        r0, c0 = (ty - y0) * 256, (tx - x0) * 256
        raw_mosaic[r0 : r0 + 256, c0 : c0 + 256] = decode_terrarium_bytes(png_bytes)

    scale = 2 ** (zoom - 12)
    urban_core, urban_dil, urban_w = build_urban_weight_mask(raw_mosaic, x0, y0, zoom)

    trend = ndimage.gaussian_filter(raw_mosaic, sigma=3.5 * scale)
    res1 = raw_mosaic - trend
    res_floor = ndimage.percentile_filter(res1, percentile=35, size=max(5, 5 * scale))
    res_despiked = np.clip(np.minimum(res1, res_floor + 0.5), -2.2, None)
    bare1 = trend + ndimage.gaussian_filter(res_despiked, sigma=2.0 * scale)
    trend2 = ndimage.gaussian_filter(bare1, sigma=3.0 * scale)
    bare_urban = trend2 + ndimage.gaussian_filter(
        np.clip(bare1 - trend2, -2.5, 1.0), sigma=1.6 * scale
    )
    terrarium_dtm = urban_w * bare_urban + (1.0 - urban_w) * raw_mosaic

    inegi_grid, inegi_w, inegi_valid = load_inegi_dtm_on_mosaic(h, w, x0, y0, zoom, raw_mosaic)
    dtm = inegi_w * inegi_grid + (1.0 - inegi_w) * terrarium_dtm

    # 3 civic terraces + automatic per-landmark flat pads (sampled dynamically from fused DTM)
    t1_elev = round(bilinear_sample(dtm, x0, y0, -106.07640, 28.63638, zoom), 2)
    t2_elev = round(bilinear_sample(dtm, x0, y0, -106.07255, 28.63950, zoom), 2)
    t3_lon = 0.5 * (-106.08602705 + -106.0847323)
    t3_lat = 0.5 * (28.65378055 + 28.65318335)
    t3_elev = round(bilinear_sample(dtm, x0, y0, t3_lon, t3_lat, zoom), 2)
    print(f"Civic terrace anchors: Plaza de Armas={t1_elev:.2f}m, Plaza Mayor={t2_elev:.2f}m, Deportiva={t3_elev:.2f}m")

    terraces: list[tuple[str, float, float, float, float, float]] = [
        ("Terrace 1 (Plaza de Armas)", -106.07640, 28.63638, t1_elev, 185.0, 290.0),
        ("Terrace 2 (Plaza Mayor)", -106.07255, 28.63950, t2_elev, 235.0, 340.0),
        ("Terrace 3 (Ciudad Deportiva)", t3_lon, t3_lat, t3_elev, 165.0, 265.0),
    ]

    landmarks_info: list[tuple[str, float, float, list[tuple[float, float]]]] = [
        (
            "catedral-metropolitana",
            -106.0773685,
            28.635933,
            [
                (-106.07765, 28.63615),
                (-106.07708, 28.63570),
                (-106.07760, 28.63570),
                (-106.07710, 28.63615),
            ],
        )
    ]

    manifest_path = REPO_ROOT / "lib" / "maps" / "landmarks-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for key, entry in sorted(manifest.get("landmarks", {}).items()):
        if not key.startswith("chihuahua-"):
            continue
        lon = float(entry["longitude"])
        lat = float(entry["latitude"])
        fp = entry.get("footprint", {}).get("geometry")
        coords: list[tuple[float, float]] = []
        if fp:
            g = shape(fp)
            if g.geom_type == "Polygon":
                coords = [(float(c[0]), float(c[1])) for c in g.exterior.coords]
            elif g.geom_type == "MultiPolygon":
                for p in g.geoms:
                    coords.extend([(float(c[0]), float(c[1])) for c in p.exterior.coords])
        rad = max(
            (math.hypot((c[0] - lon) * M_PER_LON, (c[1] - lat) * M_PER_LAT) for c in coords),
            default=20.0,
        )
        landmarks_info.append((entry["slug"], lon, lat, coords))

        in_major = False
        for _, tl, tla, _, rin, _ in terraces[:3]:
            d = math.hypot((lon - tl) * M_PER_LON, (lat - tla) * M_PER_LAT)
            if d + rad + 38.0 <= rin:
                in_major = True
                break
        if not in_major:
            target_e = bilinear_sample(dtm, x0, y0, lon, lat, zoom)
            pad_rin = max(44.0, rad + 38.0)
            for _, tl, tla, _, rin, _ in terraces[:3]:
                d = math.hypot((lon - tl) * M_PER_LON, (lat - tla) * M_PER_LAT)
                if d < rin + pad_rin:
                    pad_rin = max(rad + 36.0, d - rin - 4.0)
            pad_rout = pad_rin + 95.0
            terraces.append((entry["slug"], lon, lat, target_e, pad_rin, pad_rout))

    n_tiles = float(2**zoom)
    cols = np.arange(w, dtype=np.float64) + 0.5
    rows = np.arange(h, dtype=np.float64) + 0.5
    lon_grid = ((x0 + cols / 256.0) / n_tiles) * 360.0 - 180.0
    lat_grid = np.degrees(
        2.0 * np.arctan(np.exp(np.pi * (1.0 - 2.0 * (y0 + rows / 256.0) / n_tiles))) - np.pi / 2.0
    )

    p_num = np.zeros((h, w), dtype=np.float64)
    p_den = np.zeros((h, w), dtype=np.float64)
    w_max = np.zeros((h, w), dtype=np.float64)
    for _, t_lon, t_lat, t_elev, r_in, r_out in terraces:
        dlon = (r_out + 100.0) / M_PER_LON
        dlat = (r_out + 100.0) / M_PER_LAT
        c_idx = np.where((lon_grid >= t_lon - dlon) & (lon_grid <= t_lon + dlon))[0]
        r_idx = np.where((lat_grid >= t_lat - dlat) & (lat_grid <= t_lat + dlat))[0]
        if len(c_idx) == 0 or len(r_idx) == 0:
            continue
        dx = (lon_grid[c_idx][None, :] - t_lon) * M_PER_LON
        dy = (lat_grid[r_idx][:, None] - t_lat) * M_PER_LAT
        d = np.hypot(dx, dy)
        u = np.clip((d - r_in) / (r_out - r_in), 0.0, 1.0)
        wt = np.where(d <= r_in, 1.0, np.where(d >= r_out, 0.0, 0.5 * (1.0 + np.cos(math.pi * u))))
        p = (wt * wt) / (1.0 - wt + 1e-6)
        sl = (slice(r_idx[0], r_idx[-1] + 1), slice(c_idx[0], c_idx[-1] + 1))
        p_num[sl] += p * t_elev
        p_den[sl] += p
        w_max[sl] = np.maximum(w_max[sl], wt)

    pad_elev = np.where(p_den > 1e-9, p_num / np.maximum(p_den, 1e-9), dtm)
    final_mosaic = w_max * pad_elev + (1.0 - w_max) * dtm
    return x0, y0, raw_mosaic, final_mosaic, urban_core, urban_dil, inegi_valid, landmarks_info


def downsample_from_mosaic(
    z: int,
    tx: int,
    ty: int,
    png_bytes: bytes,
    final_mosaic: np.ndarray,
    x0: int,
    y0: int,
    max_z: int = MAX_Z,
) -> np.ndarray:
    """Slice exact max-zoom tile or downsample covered blocks directly from cleaned mosaic."""
    if z == max_z:
        r0, c0 = (ty - y0) * 256, (tx - x0) * 256
        return final_mosaic[r0 : r0 + 256, c0 : c0 + 256]

    elev = decode_terrarium_bytes(png_bytes)
    scale = 2 ** (max_z - z)
    hm, wm = final_mosaic.shape

    rm_start = ty * 256 * scale - y0 * 256
    cm_start = tx * 256 * scale - x0 * 256

    c_lo = max(0, math.ceil(-cm_start / scale))
    c_hi = min(256, math.floor((wm - cm_start) / scale))
    r_lo = max(0, math.ceil(-rm_start / scale))
    r_hi = min(256, math.floor((hm - rm_start) / scale))

    if c_hi > c_lo and r_hi > r_lo:
        sr0 = rm_start + r_lo * scale
        sr1 = rm_start + r_hi * scale
        sc0 = cm_start + c_lo * scale
        sc1 = cm_start + c_hi * scale
        sub = final_mosaic[sr0:sr1, sc0:sc1]
        elev[r_lo:r_hi, c_lo:c_hi] = sub.reshape(
            r_hi - r_lo, scale, c_hi - c_lo, scale
        ).mean(axis=(1, 3))
    return elev


def print_diagnostics(
    raw_mosaic: np.ndarray,
    final_mosaic: np.ndarray,
    urban_core: np.ndarray,
    urban_dil: np.ndarray,
    inegi_valid: np.ndarray,
    x0: int,
    y0: int,
    zoom: int,
    landmarks_info: list[tuple[str, float, float, list[tuple[float, float]]]],
) -> None:
    def roughness(grid: np.ndarray) -> tuple[float, float]:
        if not np.any(urban_core):
            return 0.0, 0.0
        sm = ndimage.gaussian_filter(grid, sigma=2.0)
        diff = np.abs(grid - sm)[urban_core]
        return float(np.percentile(diff, 95)), float(np.max(diff))

    p95_b, max_b = roughness(raw_mosaic)
    p95_a, max_a = roughness(final_mosaic)
    mtn_mask = (raw_mosaic > 1650.0) & (~urban_dil) & (~inegi_valid)
    mtn_diff = float(np.max(np.abs(final_mosaic[mtn_mask] - raw_mosaic[mtn_mask]))) if np.any(mtn_mask) else 0.0

    max_spr = 0.0
    max_spr_name = ""
    for slug, lon, lat, coords in landmarks_info:
        pts = [(lon, lat)] + coords
        vals = [bilinear_sample(final_mosaic, x0, y0, p[0], p[1], zoom) for p in pts]
        spr = max(vals) - min(vals)
        if spr > max_spr:
            max_spr = spr
            max_spr_name = slug

    print(f"Urban roughness (p95 / max): BEFORE = {p95_b:.2f}m / {max_b:.2f}m | AFTER = {p95_a:.2f}m / {max_a:.2f}m")
    print(f"Outer uninhabited mountains (>1650m, outside INEGI) max abs diff: {mtn_diff:.6f}m")
    print(f"Max landmark footprint spread ({len(landmarks_info)} landmarks): {max_spr:.4f}m ({max_spr_name})")


def main() -> None:
    ensure_dirs()
    # Pad bounds slightly so distant valley peaks never drop off at tile edges
    padded = (BBOX[0] - 0.04, BBOX[1] - 0.04, BBOX[2] + 0.04, BBOX[3] + 0.04)
    tiles = []
    for z in range(8, MAX_Z + 1):
        for t in mercantile.tiles(*padded, zooms=[z]):
            tiles.append((t.z, t.x, t.y))

    print(f"Downloading & processing {len(tiles)} Terrarium tiles (z8-z{MAX_Z})...")
    with ThreadPoolExecutor(max_workers=8) as pool:
        raw_tiles = list(pool.map(lambda zxy: download_tile(*zxy), tiles))

    max_raw = {(x, y): data for z, x, y, data in raw_tiles if z == MAX_Z}
    x0, y0, raw_mosaic, final_mosaic, urban_core, urban_dil, inegi_valid, landmarks_info = build_clean_mosaic(
        max_raw, MAX_Z
    )
    print_diagnostics(
        raw_mosaic, final_mosaic, urban_core, urban_dil, inegi_valid, x0, y0, MAX_Z, landmarks_info
    )

    def process_tile(item: tuple[int, int, int, bytes]) -> tuple[int, bytes]:
        z, x, y, png_bytes = item
        elev = downsample_from_mosaic(z, x, y, png_bytes, final_mosaic, x0, y0, MAX_Z)
        return zxy_to_tileid(z, x, y), encode_quantized_terrarium_webp(elev)

    with ThreadPoolExecutor(max_workers=8) as pool:
        entries = list(pool.map(process_tile, raw_tiles))

    entries.sort(key=lambda item: item[0])
    out_path = PUBLIC_DIR / "relieve.pmtiles"
    with out_path.open("wb") as f:
        writer = Writer(f)
        for tid, data in entries:
            writer.write_tile(tid, data)
        header = {
            "tile_type": TileType.WEBP,
            "tile_compression": Compression.NONE,
            "min_lon_e7": int(round(padded[0] * 1e7)),
            "min_lat_e7": int(round(padded[1] * 1e7)),
            "max_lon_e7": int(round(padded[2] * 1e7)),
            "max_lat_e7": int(round(padded[3] * 1e7)),
            "center_zoom": MAX_Z,
            "center_lon_e7": int(round(-106.0773685 * 1e7)),
            "center_lat_e7": int(round(28.635933 * 1e7)),
        }
        metadata = {
            "name": "Relieve de Chihuahua",
            "encoding": "terrarium",
            "type": "baselayer",
            "format": "webp",
            "attribution": "INEGI MDE 1.5 m y 5 m Terreno · Terrain Tiles © Mapzen, Copernicus DEM GLO-30",
        }
        writer.finalize(header, metadata)

    print(f"Wrote {out_path} ({out_path.stat().st_size / 1024:.1f} KB, {len(entries)} tiles, z8-z{MAX_Z})")


if __name__ == "__main__":
    main()
