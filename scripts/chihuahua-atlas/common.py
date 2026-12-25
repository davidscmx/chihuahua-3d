"""Shared constants and exclusion helpers for the Chihuahua 3D Atlas pipeline."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Iterable

REPO_ROOT = Path(__file__).resolve().parents[2]
PUBLIC_DIR = REPO_ROOT / "public" / "chihuahua-3d"
SCRATCH_DIR = Path("/tmp/chihuahua-atlas-cache")

# Full Chihuahua valley: Centro Histórico, Cerro Grande, Cerro del Coronel,
# Sierra Nombre de Dios, Presa El Rejón, Presa Chihuahua, Puerta de Chihuahua.
BBOX = (-106.22, 28.54, -105.94, 28.79)  # west, south, east, north
ORIGIN = (-106.0773685, 28.635933)  # Catedral Metropolitana de Chihuahua
CENTRO_BBOX = (-106.086, 28.628, -106.066, 28.647)

# Full Plaza de Armas civic square polygon (covers kiosks/pergolas & excludes Overture false positives)
PLAZA_DE_ARMAS_SQUARE_COORDS = (
    (-106.07713, 28.63646),
    (-106.07673, 28.63679),
    (-106.07631, 28.63640),
    (-106.07671, 28.63604),
    (-106.07713, 28.63646),
)

# Catedral atrium polygon adjacent to Plaza de Armas (from OSM way/700976260)
CATEDRAL_ATRIUM_COORDS = (
    (-106.0772704, 28.6363061),
    (-106.0771058, 28.6362968),
    (-106.0770573, 28.6362445),
    (-106.0769522, 28.6361018),
    (-106.0773780, 28.6357050),
    (-106.0776620, 28.6359720),
    (-106.0772704, 28.6363061),
)

EARTH_RADIUS_M = 6378137.0


def lon_to_merc_x(lon: float) -> float:
    return math.radians(lon) * EARTH_RADIUS_M


def lat_to_merc_y(lat: float) -> float:
    return math.log(math.tan(math.pi / 4.0 + math.radians(lat) / 2.0)) * EARTH_RADIUS_M


def merc_x_to_lon(x: float) -> float:
    return math.degrees(x / EARTH_RADIUS_M)


def merc_y_to_lat(y: float) -> float:
    return math.degrees(2.0 * math.atan(math.exp(y / EARTH_RADIUS_M)) - math.pi / 2.0)


def load_hero_exclusion_polygons():
    """Load polygons for hero 3D GLBs so procedural city buildings never z-fight them."""
    import shapely
    from shapely.geometry import shape

    geoms = []
    cathedral_fp = REPO_ROOT / "public" / "map-models" / "chihuahua" / "footprint.json"
    if cathedral_fp.exists():
        data = json.loads(cathedral_fp.read_text(encoding="utf-8"))
        for feat in data.get("features", [data]):
            g = feat.get("geometry")
            if g:
                geoms.append(shape(g).buffer(0.00003))

    manifest_path = REPO_ROOT / "lib" / "maps" / "landmarks-manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for key, entry in manifest.get("landmarks", {}).items():
            if not key.startswith("chihuahua-"):
                continue
            fp = entry.get("footprint")
            g = fp.get("geometry") if isinstance(fp, dict) else None
            if g:
                geoms.append(shape(g).buffer(0.000025))

    # Exclude entire Plaza de Armas open square (kiosk + 4 stray Overture pergola/stall boxes)
    geoms.append(shapely.Polygon(PLAZA_DE_ARMAS_SQUARE_COORDS))

    # Plaza Mayor stray Overture pergola/wall slivers inside open esplanade paving
    for clear_box in [
        (-106.07246, 28.64006, -106.07205, 28.64070),
        (-106.07246, 28.640275, -106.07172, 28.64070),
        (-106.07288, 28.63960, -106.07264, 28.63984),
    ]:
        geoms.append(shapely.box(*clear_box))

    return geoms


def load_rendered_water_polygons(water_parquet: Path | None = None):
    """Load surface river, reservoir, pond, and lake polygons rendered into base.pmtiles."""
    import pyarrow.parquet as pq
    import shapely

    path = water_parquet or (SCRATCH_DIR / "water.parquet")
    if not path.exists():
        return []

    wat_t = pq.read_table(path, columns=["geometry", "subtype", "class", "level"])
    wat_geoms = shapely.from_wkb(wat_t["geometry"].to_pylist())
    wat_subtypes = wat_t["subtype"].to_pylist()
    wat_classes = wat_t["class"].to_pylist()
    wat_levels = wat_t["level"].to_pylist()

    clip_box = shapely.box(*BBOX)
    shapely.prepare(clip_box)

    polys = []
    for g, subtype, wclass, level in zip(wat_geoms, wat_subtypes, wat_classes, wat_levels):
        if g is None or g.is_empty:
            continue
        if level is not None and level < 0:
            continue
        st = str(subtype or "").lower()
        cl = str(wclass or "").lower()
        if cl == "swimming_pool":
            continue
        if g.geom_type in ("LineString", "MultiLineString"):
            if st != "river":
                continue
            g = g.buffer(0.00008)
        elif st not in ("water", "reservoir", "pond", "lake", "physical", "river"):
            continue

        if not g.is_valid:
            g = shapely.make_valid(g)
        g = g.intersection(clip_box)
        if g.is_empty:
            continue
        for poly in (list(g.geoms) if g.geom_type == "MultiPolygon" else [g]):
            if poly.geom_type == "Polygon" and not poly.is_empty:
                polys.append((poly, st or "water"))
    return polys


def ensure_dirs() -> None:
    PUBLIC_DIR.mkdir(parents=True, exist_ok=True)
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
