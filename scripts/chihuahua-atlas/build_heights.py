#!/usr/bin/env python3
"""Measure Chihuahua building heights from INEGI MDE (1.5 m & 5 m) and Google Open Buildings 2.5D."""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ.setdefault("GDAL_HTTP_MAX_RETRY", "6")
os.environ.setdefault("GDAL_HTTP_RETRY_DELAY", "2")
os.environ.setdefault("CPL_VSIL_CURL_CHUNK_SIZE", "1048576")

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from pyproj import Transformer
import rasterio
from rasterio.features import rasterize
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject
from rasterio.windows import from_bounds
from scipy.ndimage import median_filter
import shapely
from shapely import STRtree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BBOX, SCRATCH_DIR, ensure_dirs

INEGI_BASE = (
    "https://www.inegi.org.mx/contenidos/productos/prod_serv/contenidos/espanol/"
    "bvinegi/productos/geografia/imagen_cartografica/1_10_000/lidar/"
)

# Exact 1.5 m GeoTIFF pairs covering central/south Chihuahua city + Cerro Grande
INEGI_1_5M_SHEETS: dict[str, tuple[str, str]] = {
    "H13C66E1": ("1_5m/Superficie/889463846024_t.zip", "1_5m/terreno/889463849407_t.zip"),
    "H13C66E2": ("1_5m/Superficie/889463846031_t.zip", "1_5m/terreno/889463849414_t.zip"),
    "H13C66E3": ("1_5m/Superficie/889463846048_t.zip", "1_5m/terreno/889463849421_t.zip"),
    "H13C66E4": ("1_5m/Superficie/889463846055_t.zip", "1_5m/terreno/889463849438_t.zip"),
    "H13C66F1": ("1_5m/Superficie/889463846062_t.zip", "1_5m/terreno/889463849445_t.zip"),
    "H13C66F2": ("1_5m/Superficie/889463846079_t.zip", "1_5m/terreno/889463849452_t.zip"),
    "H13C66F3": ("1_5m/Superficie/889463846086_t.zip", "1_5m/terreno/889463849469_t.zip"),
    "H13C66F4": ("1_5m/Superficie/889463846093_t.zip", "1_5m/terreno/889463849476_t.zip"),
    "H13C67D1": ("1_5m/Superficie/794551104002_t.zip", "1_5m/Terreno/794551104460_t.zip"),
    "H13C67D3": ("1_5m/Superficie/794551104026_t.zip", "1_5m/Terreno/794551104484_t.zip"),
}

# Exact 5 m BIL pairs covering Centro Histórico, Distrito 1, Periférico, and North Chihuahua
INEGI_5M_SHEETS: dict[str, tuple[str, str]] = {
    "H13C66A2": ("superficie_ASCII/889463562382_b.zip", "Terreno_ASCII/889463589815_b.zip"),
    "H13C66A4": ("superficie_ASCII/889463562405_b.zip", "Terreno_ASCII/889463589839_b.zip"),
    "H13C66B1": ("Superficie_ASCII/889463159940_b.zip", "Terreno_ASCII/889463170983_b.zip"),
    "H13C66B2": ("Superficie_ASCII/889463159957_b.zip", "Terreno_ASCII/889463170990_b.zip"),
    "H13C66B3": ("Superficie_ASCII/889463159964_b.zip", "Terreno_ASCII/889463171003_b.zip"),
    "H13C66B4": ("Superficie_ASCII/889463159971_b.zip", "Terreno_ASCII/889463171010_b.zip"),
    "H13C66C1": ("Superficie_ASCII/889463159988_b.zip", "Terreno_ASCII/889463171027_b.zip"),
    "H13C66C2": ("Superficie_ASCII/889463159995_b.zip", "Terreno_ASCII/889463171034_b.zip"),
    "H13C66C3": ("Superficie_ASCII/889463160007_b.zip", "Terreno_ASCII/889463171041_b.zip"),
    "H13C66C4": ("Superficie_ASCII/889463160014_b.zip", "Terreno_ASCII/889463171058_b.zip"),
    "H13C67A1": ("Superficie_ASCII/889463160021_b.zip", "Terreno_ASCII/889463171065_b.zip"),
    "H13C67A3": ("Superficie_ASCII/889463160045_b.zip", "Terreno_ASCII/889463171089_b.zip"),
    "H13C56D4": ("superficie_ASCII/889463562085_b.zip", "Terreno_ASCII/889463589518_b.zip"),
    "H13C56E3": ("Superficie_ASCII/889463159889_b.zip", "Terreno_ASCII/889463170921_b.zip"),
    "H13C56E4": ("Superficie_ASCII/889463159896_b.zip", "Terreno_ASCII/889463170938_b.zip"),
    "H13C56F3": ("Superficie_ASCII/889463159926_b.zip", "Terreno_ASCII/889463170969_b.zip"),
    "H13C56F4": ("Superficie_ASCII/889463159933_b.zip", "Terreno_ASCII/889463170976_b.zip"),
    "H13C57D3": ("superficie_ASCII/889463525189_b.zip", "Terreno_ASCII/889463524441_b.zip"),
}

GOOGLE_MANIFEST_URL = (
    "https://storage.googleapis.com/open-buildings-temporal-data/v1/manifests/"
    "87_EPSG_32613_2023_06_30.json"
)
UTM_CRS = "EPSG:32613"
RES_M = 2.0
CELL_M = 500.0
MIN_H_M = 2.2
MIN_PRESENCE = 0.45
TREE_GAP_M = 5.0
LARGE_ROOF_M2 = 300.0
TOWER_MEDIAN_M2 = 2000.0

RAW_BUILDINGS_PARQUET = SCRATCH_DIR / "buildings.parquet"
INEGI_CACHE_DIR = SCRATCH_DIR / "inegi"
INEGI_DTM_TIF = SCRATCH_DIR / "inegi_dtm_2m.tif"
INEGI_NDSM_TIF = SCRATCH_DIR / "inegi_ndsm_2m.tif"
GOOGLE_25D_TIF = SCRATCH_DIR / "google_heights_2023_2m.tif"
OUT_HEIGHTS_PARQUET = SCRATCH_DIR / "building_heights.parquet"


def ensure_buildings_parquet() -> None:
    if RAW_BUILDINGS_PARQUET.exists() and RAW_BUILDINGS_PARQUET.stat().st_size > 1_000_000:
        print(f"Using cached {RAW_BUILDINGS_PARQUET}")
        return
    bbox_arg = ",".join(str(v) for v in BBOX)
    print(f"Downloading Overture buildings for {bbox_arg}...")
    overture_bin = shutil.which("overturemaps")
    if overture_bin:
        cmd = [overture_bin]
    else:
        cmd = ["uvx", "--from", "overturemaps", "overturemaps"]
    subprocess.run(
        cmd + ["download", f"--bbox={bbox_arg}", "-f", "geoparquet", "--type=building", "-o", str(RAW_BUILDINGS_PARQUET)],
        check=True,
    )


def compute_utm_grid() -> tuple[float, float, float, float, int, int, rasterio.Affine]:
    to_utm = Transformer.from_crs("EPSG:4326", UTM_CRS, always_xy=True).transform
    w, s, e, n = BBOX
    corners = [to_utm(x, y) for x in (w, e) for y in (s, n)]
    pad = 600.0
    x0 = math.floor((min(c[0] for c in corners) - pad) / 4.0) * 4.0
    y0 = math.floor((min(c[1] for c in corners) - pad) / 4.0) * 4.0
    x1 = math.ceil((max(c[0] for c in corners) + pad) / 4.0) * 4.0
    y1 = math.ceil((max(c[1] for c in corners) + pad) / 4.0) * 4.0
    width = int(round((x1 - x0) / RES_M))
    height = int(round((y1 - y0) / RES_M))
    return x0, y0, x1, y1, width, height, from_origin(x0, y1, RES_M, RES_M)


def download_file(url: str, dest: Path) -> Path:
    if dest.exists() and dest.stat().st_size > 10_000:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(".part")
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "OdiseaChihuahuaAtlas/2.0"})
            with urllib.request.urlopen(req, timeout=120) as resp, part.open("wb") as f:
                shutil.copyfileobj(resp, f)
            part.rename(dest)
            return dest
        except Exception:
            if attempt == 3:
                raise
    return dest


def extract_raster_file(zip_path: Path) -> Path:
    """Extract conjunto_de_datos raster & sidecars cleanly (normalizing Windows backslashes)."""
    ext_dir = INEGI_CACHE_DIR / "extracted" / zip_path.stem
    if ext_dir.exists():
        for cand in ext_dir.rglob("*"):
            if cand.suffix.lower() in (".tif", ".bil"):
                return cand

    ext_dir.mkdir(parents=True, exist_ok=True)
    raster_path: Path | None = None
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            norm = info.filename.replace("\\", "/")
            if norm.endswith("/") or "/conjunto_de_datos/" not in f"/{norm.lower()}":
                continue
            rel = norm.rsplit("/conjunto_de_datos/", 1)[-1] if "/conjunto_de_datos/" in f"/{norm.lower()}" else Path(norm).name
            rel = Path(norm).name
            out_path = (ext_dir / rel).resolve()
            if not str(out_path).startswith(str(ext_dir.resolve())):
                continue
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src_f, out_path.open("wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)
            if out_path.suffix.lower() in (".tif", ".bil"):
                raster_path = out_path

    if raster_path is None:
        raise RuntimeError(f"No .tif/.bil member found inside {zip_path}")
    return raster_path


def mosaic_inegi(x0: float, y0: float, x1: float, y1: float, width: int, height: int, dst_transform) -> tuple[np.ndarray, np.ndarray]:
    if INEGI_DTM_TIF.exists() and INEGI_NDSM_TIF.exists():
        print("Using cached INEGI DTM/nDSM 2 m rasters...")
        with rasterio.open(INEGI_DTM_TIF) as ds_dtm, rasterio.open(INEGI_NDSM_TIF) as ds_ndsm:
            return ds_dtm.read(1), ds_ndsm.read(1)

    all_urls = []
    for rel_ms, rel_mt in list(INEGI_5M_SHEETS.values()) + list(INEGI_1_5M_SHEETS.values()):
        all_urls.append((INEGI_BASE + rel_ms, INEGI_CACHE_DIR / Path(rel_ms).name))
        all_urls.append((INEGI_BASE + rel_mt, INEGI_CACHE_DIR / Path(rel_mt).name))

    print(f"Downloading {len(all_urls)} INEGI MDE archives (1.5 m & 5 m Superficie/Terreno)...")
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda item: download_file(*item), all_urls))

    dtm = np.full((height, width), np.nan, dtype=np.float32)
    dsm = np.full((height, width), np.nan, dtype=np.float32)

    def paint_layer(sheets: dict[str, tuple[str, str]], label: str) -> None:
        print(f"Reprojecting {len(sheets)} {label} sheet pairs onto {RES_M} m UTM 13N grid...")
        for sheet, (rel_ms, rel_mt) in sheets.items():
            for rel, target in ((rel_ms, dsm), (rel_mt, dtm)):
                zpath = INEGI_CACHE_DIR / Path(rel).name
                rpath = extract_raster_file(zpath)
                open_kw = {"driver": "EHdr"} if rpath.suffix.lower() == ".bil" else {}
                with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="FALSE"), rasterio.open(rpath, **open_kw) as src:
                    src_crs = src.crs or rasterio.CRS.from_string(UTM_CRS)
                    b = src.bounds
                    if not (350_000 <= b.left <= 445_000 and 3_120_000 <= b.bottom <= 3_220_000):
                        raise RuntimeError(f"Unexpected bounds {b} for {sheet} ({vsi})")
                    tmp = np.full((height, width), np.nan, dtype=np.float32)
                    src_nodata = src.nodata if src.nodata is not None else -9999.0
                    reproject(
                        source=rasterio.band(src, 1),
                        destination=tmp,
                        src_transform=src.transform,
                        src_crs=src_crs,
                        src_nodata=src_nodata,
                        dst_transform=dst_transform,
                        dst_crs=UTM_CRS,
                        dst_nodata=np.nan,
                        resampling=Resampling.bilinear,
                    )
                    valid = np.isfinite(tmp) & (tmp > 500.0) & (tmp < 4000.0)
                    target[valid] = tmp[valid]

    paint_layer(INEGI_5M_SHEETS, "5 m")
    paint_layer(INEGI_1_5M_SHEETS, "1.5 m")

    valid_both = np.isfinite(dsm) & np.isfinite(dtm) & (dsm > 500.0) & (dtm > 500.0)
    ndsm = np.where(valid_both, np.clip(dsm - dtm, 0.0, 200.0), np.nan).astype(np.float32)

    valid_pct = 100.0 * float(np.mean(valid_both))
    print(f"INEGI 2 m grid ready ({width}x{height} px): valid Superficie+Terreno coverage = {valid_pct:.2f}%")

    profile = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": 1,
        "dtype": "float32",
        "crs": UTM_CRS,
        "transform": dst_transform,
        "nodata": np.nan,
        "compress": "deflate",
        "predictor": 3,
        "tiled": True,
    }
    with rasterio.open(INEGI_DTM_TIF, "w", **profile) as dst:
        dst.write(dtm, 1)
    with rasterio.open(INEGI_NDSM_TIF, "w", **profile) as dst:
        dst.write(ndsm, 1)
    return dtm, ndsm


def fetch_google_25d(x0: float, y0: float, x1: float, y1: float, width: int, height: int, dst_transform) -> tuple[np.ndarray, np.ndarray]:
    if GOOGLE_25D_TIF.exists():
        print("Using cached Google Open Buildings 2.5D 2 m raster...")
        with rasterio.open(GOOGLE_25D_TIF) as ds:
            return ds.read(1), ds.read(2)

    manifest_path = SCRATCH_DIR / "google_manifest_32613_2023.json"
    download_file(GOOGLE_MANIFEST_URL, manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    prefix = manifest["uriPrefix"].replace("gs://", "/vsicurl/https://storage.googleapis.com/")

    tiles = []
    for ts in manifest.get("tilesets", []):
        for s in ts.get("sources", []):
            a, d = s["affineTransform"], s["dimensions"]
            tx0, ty1 = a["translateX"], a["translateY"]
            tx1 = tx0 + a["scaleX"] * d["width"]
            ty0 = ty1 + a["scaleY"] * d["height"]
            if tx1 > x0 and tx0 < x1 and ty1 > y0 and ty0 < y1:
                tiles.append(prefix + s["uris"][0])

    print(f"Streaming {len(tiles)} Google Open Buildings 2.5D tiles at {RES_M} m...")
    g_h = np.full((height, width), np.nan, dtype=np.float32)
    g_p = np.full((height, width), np.nan, dtype=np.float32)

    def read_one_tile(url: str):
        with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
            with rasterio.open(url) as probe:
                ov = probe.overviews(1) or []
                # Pick exact 2.0 m overview (factor 4 from 0.5 m native resolution) when available
                open_kw = {"OVERVIEW_LEVEL": ov.index(4)} if 4 in ov else {}
            with rasterio.open(url, **open_kw) as src:
                bands = {desc: idx + 1 for idx, desc in enumerate(src.descriptions or []) if desc}
                bh_idx = bands.get("building_height", 2)
                bp_idx = bands.get("building_presence", 3)
                ix0 = max(x0, src.bounds.left)
                ix1 = min(x1, src.bounds.right)
                iy0 = max(y0, src.bounds.bottom)
                iy1 = min(y1, src.bounds.top)
                if ix1 <= ix0 or iy1 <= iy0:
                    return None
                c0 = max(0, int(math.floor((ix0 - x0) / RES_M)))
                c1 = min(width, int(math.ceil((ix1 - x0) / RES_M)))
                r0 = max(0, int(math.floor((y1 - iy1) / RES_M)))
                r1 = min(height, int(math.ceil((y1 - iy0) / RES_M)))
                if c1 <= c0 or r1 <= r0:
                    return None
                wx0 = x0 + c0 * RES_M
                wx1 = x0 + c1 * RES_M
                wy1 = y1 - r0 * RES_M
                wy0 = y1 - r1 * RES_M
                win = from_bounds(wx0, wy0, wx1, wy1, src.transform)
                out_sh = (r1 - r0, c1 - c0)
                h_tile = src.read(bh_idx, window=win, out_shape=out_sh, boundless=True, fill_value=np.nan, resampling=Resampling.bilinear)
                p_tile = src.read(bp_idx, window=win, out_shape=out_sh, boundless=True, fill_value=np.nan, resampling=Resampling.bilinear)
                return r0, r1, c0, c1, h_tile, p_tile

    with ThreadPoolExecutor(max_workers=4) as pool:
        for res in pool.map(read_one_tile, tiles):
            if res is None:
                continue
            r0, r1, c0, c1, h_tile, p_tile = res
            ok = np.isfinite(p_tile) & (p_tile >= 0.0) & np.isfinite(h_tile) & (h_tile >= 0.0)
            sub_h = g_h[r0:r1, c0:c1]
            sub_p = g_p[r0:r1, c0:c1]
            replace = ok & (~np.isfinite(sub_p) | (p_tile > sub_p))
            sub_h[replace] = h_tile[replace]
            sub_p[replace] = p_tile[replace]

    profile = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": 2,
        "dtype": "float32",
        "crs": UTM_CRS,
        "transform": dst_transform,
        "nodata": np.nan,
        "compress": "deflate",
        "predictor": 3,
        "tiled": True,
    }
    with rasterio.open(GOOGLE_25D_TIF, "w", **profile) as dst:
        dst.write(g_h, 1)
        dst.write(g_p, 2)
    print(f"Google 2.5D valid pixel coverage (p >= 0.45): {100.0 * float(np.mean(np.nan_to_num(g_p) >= MIN_PRESENCE)):.2f}%")
    return g_h, g_p


def estimate_footprint_shifts(
    ndsm: np.ndarray,
    geoms_utm: np.ndarray,
    x0: float,
    y1: float,
    grid_transform,
) -> tuple[np.ndarray, np.ndarray]:
    """Find best ±4 m horizontal shift per 500 m cell aligning Overture footprints to INEGI roofs."""
    height, width = ndsm.shape
    clipped = np.where(np.isfinite(ndsm), np.clip(ndsm, 0.0, 8.0), np.nan).astype(np.float32)

    print("Rasterizing footprints to calibrate 500 m INEGI horizontal alignment...")
    mask = rasterize(
        ((g, 1) for g in geoms_utm if g is not None and not g.is_empty),
        out_shape=(height, width),
        transform=grid_transform,
        fill=0,
        dtype=np.uint8,
    ).astype(bool)

    cell_px = int(round(CELL_M / RES_M))
    rows = -(-height // cell_px)
    cols = -(-width // cell_px)
    best_dx = np.zeros((rows, cols), dtype=np.int16)
    best_dy = np.zeros((rows, cols), dtype=np.int16)

    for r in range(rows):
        r0, r1 = r * cell_px, min(height, (r + 1) * cell_px)
        for c in range(cols):
            c0, c1 = c * cell_px, min(width, (c + 1) * cell_px)
            m = mask[r0:r1, c0:c1]
            z = clipped[r0:r1, c0:c1]
            valid = np.isfinite(z)
            if m.mean() < 0.04 or valid.mean() < 0.5 or min(m.shape) < 50:
                continue
            best_score = -1e9
            best_pair = (0, 0)
            h_c, w_c = m.shape
            for dy in range(-2, 3):
                sy0, sy1 = max(0, dy), h_c + min(0, dy)
                my0, my1 = max(0, -dy), h_c + min(0, -dy)
                for dx in range(-2, 3):
                    sx0, sx1 = max(0, dx), w_c + min(0, dx)
                    mx0, mx1 = max(0, -dx), w_c + min(0, -dx)
                    sub_z = z[sy0:sy1, sx0:sx1]
                    sub_v = valid[sy0:sy1, sx0:sx1]
                    inside = m[my0:my1, mx0:mx1] & sub_v
                    outside = (~m[my0:my1, mx0:mx1]) & sub_v
                    if inside.sum() < 20 or outside.sum() < 20:
                        continue
                    score = float(sub_z[inside].mean() - sub_z[outside].mean())
                    if score > best_score:
                        best_score = score
                        best_pair = (dx, dy)
            best_dx[r, c], best_dy[r, c] = best_pair

    smooth_dx = np.rint(median_filter(best_dx.astype(np.float32), size=3, mode="nearest")).astype(np.int16)
    smooth_dy = np.rint(median_filter(best_dy.astype(np.float32), size=3, mode="nearest")).astype(np.int16)
    return smooth_dx, smooth_dy


def chunk_percentiles(
    geom_list: list[shapely.Geometry],
    areas_m2: np.ndarray,
    val_grid: np.ndarray,
    win_transform,
    pct_default: float = 75.0,
) -> np.ndarray:
    """Compute vectorized per-polygon percentile on a chunk raster."""
    n = len(geom_list)
    out = np.full(n, np.nan, dtype=np.float32)
    if n == 0:
        return out
    ids = rasterize(
        ((g, i + 1) for i, g in enumerate(geom_list)),
        out_shape=val_grid.shape,
        transform=win_transform,
        fill=0,
        dtype=np.int32,
    )
    ok = (ids > 0) & np.isfinite(val_grid)
    if not np.any(ok):
        return out
    poly_idx = ids[ok] - 1
    vals = val_grid[ok]
    order = np.lexsort((vals, poly_idx))
    poly_idx = poly_idx[order]
    vals = vals[order]
    counts = np.bincount(poly_idx, minlength=n)
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
    enough = counts >= 2
    pcts = np.where(areas_m2 > TOWER_MEDIAN_M2, 50.0, pct_default)
    k_idx = starts[enough] + np.rint((counts[enough] - 1) * pcts[enough] / 100.0).astype(np.int64)
    out[enough] = vals[k_idx]
    return out


def extract_building_rasters(
    geoms_utm: np.ndarray,
    areas_m2: np.ndarray,
    ndsm: np.ndarray,
    g_h: np.ndarray,
    g_p: np.ndarray,
    dx_cells: np.ndarray,
    dy_cells: np.ndarray,
    x0: float,
    y1: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n_bldg = len(geoms_utm)
    inegi_vals = np.full(n_bldg, np.nan, dtype=np.float32)
    goog_h_vals = np.full(n_bldg, np.nan, dtype=np.float32)
    goog_p_vals = np.full(n_bldg, np.nan, dtype=np.float32)

    valid_geom = np.array([g is not None and not g.is_empty for g in geoms_utm], dtype=bool)
    centroids = np.zeros((n_bldg, 2), dtype=np.float64)
    centroids[valid_geom] = shapely.get_coordinates(shapely.centroid(geoms_utm[valid_geom]))

    cell_px = int(round(CELL_M / RES_M))
    rows_c, cols_c = dx_cells.shape
    cx_idx = np.clip(((centroids[:, 0] - x0) // CELL_M).astype(np.int32), 0, cols_c - 1)
    cy_idx = np.clip(((y1 - centroids[:, 1]) // CELL_M).astype(np.int32), 0, rows_c - 1)
    b_dx_m = dx_cells[cy_idx, cx_idx].astype(np.float64) * RES_M
    b_dy_m = -dy_cells[cy_idx, cx_idx].astype(np.float64) * RES_M

    # Group by the ~25 unique (dx_m, dy_m) offsets so geometry shifting is fast & vectorized
    shifted_geoms = geoms_utm.copy()
    pairs = set(zip(b_dx_m.tolist(), b_dy_m.tolist()))
    for dx_m, dy_m in pairs:
        if dx_m == 0.0 and dy_m == 0.0:
            continue
        sel = valid_geom & (b_dx_m == dx_m) & (b_dy_m == dy_m)
        if np.any(sel):
            shifted_geoms[sel] = shapely.transform(
                geoms_utm[sel], lambda pts, ox=dx_m, oy=dy_m: pts + np.array([ox, oy])
            )

    height, width = ndsm.shape
    tile_px = 2000  # 4 km x 4 km chunks
    pad_px = 24
    print("Extracting per-building percentiles from INEGI nDSM and Google 2.5D...")
    for r0 in range(0, height, tile_px):
        r1 = min(height, r0 + tile_px)
        wr0, wr1 = max(0, r0 - pad_px), min(height, r1 + pad_px)
        for c0 in range(0, width, tile_px):
            c1 = min(width, c0 + tile_px)
            wc0, wc1 = max(0, c0 - pad_px), min(width, c1 + pad_px)

            bx0 = x0 + c0 * RES_M
            bx1 = x0 + c1 * RES_M
            by1 = y1 - r0 * RES_M
            by0 = y1 - r1 * RES_M
            in_tile = (
                valid_geom
                & (centroids[:, 0] >= bx0)
                & (centroids[:, 0] < bx1)
                & (centroids[:, 1] > by0)
                & (centroids[:, 1] <= by1)
            )
            idx = np.flatnonzero(in_tile)
            if len(idx) == 0:
                continue

            wx0 = x0 + wc0 * RES_M
            wy1 = y1 - wr0 * RES_M
            w_tr = from_origin(wx0, wy1, RES_M, RES_M)
            sub_areas = areas_m2[idx]

            inegi_vals[idx] = chunk_percentiles(
                shifted_geoms[idx].tolist(), sub_areas, ndsm[wr0:wr1, wc0:wc1], w_tr, 75.0
            )
            goog_h_vals[idx] = chunk_percentiles(
                geoms_utm[idx].tolist(), sub_areas, g_h[wr0:wr1, wc0:wc1], w_tr, 75.0
            )
            goog_p_vals[idx] = chunk_percentiles(
                geoms_utm[idx].tolist(), sub_areas, g_p[wr0:wr1, wc0:wc1], w_tr, 50.0
            )

    return inegi_vals, goog_h_vals, goog_p_vals


def main() -> None:
    ensure_dirs()
    ensure_buildings_parquet()
    x0, y0, x1, y1, width, height, grid_transform = compute_utm_grid()

    _, ndsm = mosaic_inegi(x0, y0, x1, y1, width, height, grid_transform)
    g_h, g_p = fetch_google_25d(x0, y0, x1, y1, width, height, grid_transform)

    table = pq.read_table(RAW_BUILDINGS_PARQUET, columns=["id", "geometry", "height", "num_floors"])
    ids = table["id"].to_pylist()
    raw_heights = table["height"].to_pylist()
    raw_floors = table["num_floors"].to_pylist()
    geoms_wgs = shapely.from_wkb(table["geometry"].to_pylist())

    to_utm = Transformer.from_crs("EPSG:4326", UTM_CRS, always_xy=True).transform
    geoms_utm = shapely.transform(geoms_wgs, lambda pts: np.column_stack(to_utm(pts[:, 0], pts[:, 1])))
    areas_m2 = shapely.area(geoms_utm)

    dx_cells, dy_cells = estimate_footprint_shifts(ndsm, geoms_utm, x0, y1, grid_transform)
    inegi_vals, goog_h_vals, goog_p_vals = extract_building_rasters(
        geoms_utm, areas_m2, ndsm, g_h, g_p, dx_cells, dy_cells, x0, y1
    )

    out_ids: list[str] = []
    out_heights: list[float] = []
    out_sources: list[str] = []
    counts: Counter[str] = Counter()
    both_diffs: list[float] = []
    top_towers: list[tuple[float, str, float, float]] = []

    centroids_wgs = shapely.get_coordinates(shapely.centroid(geoms_wgs))

    for i in range(len(ids)):
        bid = str(ids[i] or i)
        area = float(areas_m2[i])
        ih = float(inegi_vals[i]) if np.isfinite(inegi_vals[i]) else None
        gh = float(goog_h_vals[i]) if np.isfinite(goog_h_vals[i]) else None
        gp = float(goog_p_vals[i]) if np.isfinite(goog_p_vals[i]) else None
        raw_h = raw_heights[i]
        flr = raw_floors[i]

        g_seen = gp is not None and gp >= MIN_PRESENCE and gh is not None and gh >= MIN_H_M
        if ih is not None and ih >= MIN_H_M and g_seen:
            both_diffs.append(abs(ih - gh))

        osm_h = None
        osm_src = None
        if raw_h is not None and math.isfinite(raw_h) and raw_h >= MIN_H_M:
            osm_h = float(raw_h)
            osm_src = "measured"
        elif flr is not None and math.isfinite(flr) and flr >= 1:
            osm_h = float(flr) * 3.25
            osm_src = "floors"

        resolved_h = None
        resolved_src = None

        if osm_h is not None:
            # Override only if BOTH remote sensors clearly show a taller tower on stale OSM tags
            if (
                ih is not None
                and gh is not None
                and gp is not None
                and gp >= 0.55
                and ih >= 10.0
                and gh >= 10.0
                and ih > 1.8 * osm_h
                and gh > 1.8 * osm_h
                and min(ih, gh) > osm_h + 6.0
            ):
                resolved_h = 0.5 * (ih + gh)
                resolved_src = "inegi"
            else:
                resolved_h = osm_h
                resolved_src = osm_src
        else:
            # Post-2016 new high-rises visible in Google 2023 but absent from older INEGI strips
            if gp is not None and gp >= 0.60 and gh is not None and gh >= 8.0 and (ih is None or ih < 3.5):
                resolved_h = gh
                resolved_src = "google"
            elif ih is not None and ih >= MIN_H_M:
                if g_seen and area < LARGE_ROOF_M2 and (ih - gh) > TREE_GAP_M:
                    # Tree canopy overhang over small residential footprint
                    resolved_h = gh
                    resolved_src = "google"
                elif area < 100.0 and ih > 18.0 and (gh is None or gh < 10.0):
                    # Guard tiny-footprint height bleed next to tall neighboring towers
                    if g_seen:
                        resolved_h = gh
                        resolved_src = "google"
                else:
                    resolved_h = ih
                    resolved_src = "inegi"
            elif g_seen:
                resolved_h = gh
                resolved_src = "google"

        if resolved_h is not None and resolved_src is not None:
            snapped = round(max(2.5, min(160.0, resolved_h)) * 2.0) / 2.0
            out_ids.append(bid)
            out_heights.append(float(snapped))
            out_sources.append(resolved_src)
            counts[resolved_src] += 1
            if snapped >= 35.0:
                top_towers.append((snapped, resolved_src, float(centroids_wgs[i, 0]), float(centroids_wgs[i, 1])))
        else:
            counts["estimated"] += 1

    out_table = pa.table(
        {
            "id": pa.array(out_ids, type=pa.string()),
            "measured_h": pa.array(out_heights, type=pa.float32()),
            "height_source": pa.array(out_sources, type=pa.string()),
        }
    )
    pq.write_table(out_table, OUT_HEIGHTS_PARQUET, compression="zstd")

    total = len(ids)
    resolved = len(out_ids)
    print("\n=== Chihuahua Building Height Extraction Summary ===")
    print(f"Total raw footprints: {total:,}")
    print(f"Resolved real heights: {resolved:,} ({100.0 * resolved / max(1, total):.1f}%)")
    for k in ("inegi", "google", "measured", "floors", "estimated"):
        print(f"  {k:10s}: {counts[k]:,}")
    if both_diffs:
        arr = np.array(both_diffs)
        print(f"INEGI vs Google cross-check ({len(arr):,} buildings): median diff = {np.median(arr):.2f} m, mean = {np.mean(arr):.2f} m")
    top_towers.sort(reverse=True)
    print("Top 15 tallest resolved buildings:")
    for h_val, src, lon, lat in top_towers[:15]:
        print(f"  {h_val:5.1f} m ({src:8s}) @ [{lon:.5f}, {lat:.5f}]")


if __name__ == "__main__":
    main()
