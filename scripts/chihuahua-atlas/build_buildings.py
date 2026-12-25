#!/usr/bin/env python3
"""Download Chihuahua buildings (Overture Maps) and pack public/chihuahua-3d/edificios.pmtiles."""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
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
    PUBLIC_DIR,
    SCRATCH_DIR,
    ensure_dirs,
    load_hero_exclusion_polygons,
    load_rendered_water_polygons,
)

RAW_PARQUET = SCRATCH_DIR / "buildings.parquet"


def download_overture_buildings() -> None:
    if RAW_PARQUET.exists() and RAW_PARQUET.stat().st_size > 1_000_000:
        print(f"Using cached {RAW_PARQUET} ({RAW_PARQUET.stat().st_size / 1e6:.1f} MB)")
        return
    bbox_arg = ",".join(str(v) for v in BBOX)
    print(f"Downloading Overture buildings for {bbox_arg}...")
    subprocess.run(
        [
            "uvx",
            "--from",
            "overturemaps",
            "overturemaps",
            "download",
            f"--bbox={bbox_arg}",
            "-f",
            "geoparquet",
            "--type=building",
            "-o",
            str(RAW_PARQUET),
        ],
        check=True,
    )
    print(f"Downloaded {RAW_PARQUET.stat().st_size / 1e6:.1f} MB")


def classify_typology(subtype: str | None, bclass: str | None, h: float, in_centro: bool) -> int:
    text = f"{subtype or ''} {bclass or ''}".lower()
    if h >= 22.0:
        return 4  # tall modern / tower
    if any(k in text for k in ("industrial", "warehouse", "factory", "manufactur", "hangar")):
        return 2
    if any(k in text for k in ("civic", "public", "government", "school", "university", "hospital", "church", "cathedral", "museum", "religious", "transportation")):
        return 3
    if any(k in text for k in ("commercial", "retail", "office", "hotel", "supermarket", "mall")):
        return 1
    if in_centro:
        return 5  # historic / centro mixed-use colonial masonry
    return 0  # residential


def estimate_height(raw_h: float | None, floors: float | None, area_m2: float, subtype: str | None, bclass: str | None, in_centro: bool, seed_val: int) -> tuple[float, str]:
    if raw_h is not None and math.isfinite(raw_h) and raw_h >= 2.2:
        return round(min(180.0, float(raw_h)), 1), "measured"
    if floors is not None and math.isfinite(floors) and floors >= 1:
        return round(min(180.0, float(floors) * 3.25), 1), "floors"

    text = f"{subtype or ''} {bclass or ''}".lower()
    jitter = ((seed_val % 19) - 9) * 0.11
    if "industrial" in text or "warehouse" in text:
        base = 6.2 + min(4.5, math.sqrt(max(area_m2, 40.0)) * 0.09)
    elif any(k in text for k in ("commercial", "retail", "office", "hotel")):
        base = 5.0 + min(8.5, math.sqrt(max(area_m2, 40.0)) * 0.18)
    elif any(k in text for k in ("civic", "public", "school", "church", "hospital", "university")):
        base = 6.5 + min(7.0, math.sqrt(max(area_m2, 40.0)) * 0.16)
    elif in_centro:
        base = 5.2 + min(5.8, math.sqrt(max(area_m2, 40.0)) * 0.14)
    else:
        if area_m2 < 90:
            base = 3.4
        elif area_m2 < 220:
            base = 4.1 + (area_m2 - 90) / 130.0 * 1.4
        elif area_m2 < 700:
            base = 5.5 + (area_m2 - 220) / 480.0 * 2.6
        else:
            base = 7.4 + min(5.5, math.sqrt(area_m2) * 0.10)
    return round(max(3.0, base + jitter), 1), "estimated"


def choose_palette(typo: int, seed_val: int) -> int:
    if typo == 4:  # modern glass/concrete tower
        return 6 + (seed_val % 2)
    if typo == 5:  # Centro historic cantera/plaster/rose sandstone
        return (seed_val * 3 + 1) % 6
    if typo == 2:  # industrial metal/concrete
        return 6 + (seed_val % 2)
    return seed_val % 6


def main() -> None:
    ensure_dirs()
    download_overture_buildings()

    table = pq.read_table(
        RAW_PARQUET,
        columns=["id", "geometry", "height", "num_floors", "subtype", "class"],
    )
    n_total = len(table)
    geoms = shapely.from_wkb(table["geometry"].to_pylist())
    ids = table["id"].to_pylist()
    heights = table["height"].to_pylist()
    floors = table["num_floors"].to_pylist()
    subtypes = table["subtype"].to_pylist()
    bclasses = table["class"].to_pylist()

    heights_parquet = SCRATCH_DIR / "building_heights.parquet"
    resolved_heights: dict[str, tuple[float, str]] = {}
    if heights_parquet.exists():
        ht = pq.read_table(heights_parquet, columns=["id", "measured_h", "height_source"])
        for bid, mh, src in zip(
            ht["id"].to_pylist(),
            ht["measured_h"].to_pylist(),
            ht["height_source"].to_pylist(),
        ):
            if bid is not None and mh is not None and src is not None:
                resolved_heights[str(bid)] = (round(float(mh), 1), str(src))
        print(f"Loaded {len(resolved_heights):,} resolved building heights from {heights_parquet.name}")

    exclusions = load_hero_exclusion_polygons()
    excl_tree = STRtree(exclusions)
    water_items = load_rendered_water_polygons()
    water_polys = [poly for poly, _ in water_items]
    water_is_river = [st == "river" for _, st in water_items]
    water_tree = STRtree(water_polys) if water_polys else None

    # Approximate meters per degree at Chihuahua latitude 28.636 deg
    m_per_lon = 111320.0 * math.cos(math.radians(28.636))
    m_per_lat = 110830.0

    edi14_path = SCRATCH_DIR / "edi14.geojsonl"
    edi13_path = SCRATCH_DIR / "edi13.geojsonl"

    cw, cs, ce, cn = CENTRO_BBOX
    counts = {
        "total_raw": n_total,
        "excluded_hero": 0,
        "excluded_water": 0,
        "clipped_water": 0,
        "exported": 0,
        "measured_osm": 0,
        "floors": 0,
        "measured_inegi": 0,
        "measured_google": 0,
        "estimated": 0,
    }
    h_list = []

    with edi14_path.open("w", encoding="utf-8") as f14, edi13_path.open("w", encoding="utf-8") as f13:
        for i in range(n_total):
            g = geoms[i]
            if g is None or g.is_empty:
                continue
            if not g.is_valid:
                g = shapely.make_valid(g)
            if len(excl_tree.query(g, predicate="intersects")) > 0:
                counts["excluded_hero"] += 1
                continue
            if water_tree is not None:
                w_hits = water_tree.query(g, predicate="intersects")
                if len(w_hits) > 0:
                    # Drop any building touching a river/stream channel (ML detectors hallucinate bridges/embankments)
                    if any(water_is_river[int(j)] for j in w_hits):
                        counts["excluded_water"] += 1
                        continue
                    w_union = shapely.union_all([water_polys[int(j)] for j in w_hits])
                    g_area = g.area
                    overlap_frac = (g.intersection(w_union).area / g_area) if g_area > 0 else 1.0
                    if overlap_frac >= 0.15 or w_union.contains(g.centroid):
                        counts["excluded_water"] += 1
                        continue
                    g = g.difference(w_union)
                    if g.is_empty:
                        counts["excluded_water"] += 1
                        continue
                    if not g.is_valid:
                        g = shapely.make_valid(g)
                    if g.area * m_per_lon * m_per_lat < 12.0:
                        counts["excluded_water"] += 1
                        continue
                    counts["clipped_water"] += 1

            minx, miny, maxx, maxy = g.bounds
            cx = 0.5 * (minx + maxx)
            cy = 0.5 * (miny + maxy)
            area_m2 = g.area * m_per_lon * m_per_lat
            if area_m2 < 6.0:
                continue

            in_centro = (cw <= cx <= ce) and (cs <= cy <= cn)
            seed_bytes = hashlib.blake2b(str(ids[i] or i).encode("utf-8"), digest_size=2).digest()
            seed_val = seed_bytes[0]

            bid = str(ids[i] or "")
            resolved = resolved_heights.get(bid)
            if resolved is not None:
                h, prov = resolved
                if prov == "measured":
                    counts["measured_osm"] += 1
                elif prov == "floors":
                    counts["floors"] += 1
                elif prov == "inegi":
                    counts["measured_inegi"] += 1
                elif prov == "google":
                    counts["measured_google"] += 1
                else:
                    counts["estimated"] += 1
            else:
                h, prov = estimate_height(heights[i], floors[i], area_m2, subtypes[i], bclasses[i], in_centro, seed_val)
                if prov == "measured":
                    counts["measured_osm"] += 1
                elif prov == "floors":
                    counts["floors"] += 1
                else:
                    counts["estimated"] += 1
            counts["exported"] += 1
            h_list.append(h)

            typo = classify_typology(subtypes[i], bclasses[i], h, in_centro)
            col = choose_palette(typo, seed_bytes[1])
            props = {"h": h, "t": typo, "s": int(seed_val), "c": int(col)}

            geom_list = list(g.geoms) if g.geom_type == "MultiPolygon" else [g]
            for poly in geom_list:
                if poly.geom_type != "Polygon" or poly.is_empty:
                    continue
                geojson_geom = json.loads(shapely.to_geojson(poly))
                f14.write(json.dumps({"type": "Feature", "properties": props, "geometry": geojson_geom}, separators=(",", ":")) + "\n")

                zmin = 12 if (h >= 12.0 or area_m2 >= 750.0 or typo in (3, 4)) else 13 if (h >= 6.8 or area_m2 >= 210.0) else 0
                if zmin:
                    f13.write(
                        json.dumps(
                            {
                                "type": "Feature",
                                "tippecanoe": {"minzoom": zmin},
                                "properties": props,
                                "geometry": geojson_geom,
                            },
                            separators=(",", ":"),
                        )
                        + "\n"
                    )

    e14 = SCRATCH_DIR / "e14.pmtiles"
    e13 = SCRATCH_DIR / "e13.pmtiles"
    out_pm = PUBLIC_DIR / "edificios.pmtiles"

    common_args = ["tippecanoe", "-q", "-f", "-P", "-l", "edificios", "-pf", "-pk", "-ps", "-pt", "-pc", "-b", "0", "-r1", "-d", "13", "-D", "13"]
    subprocess.run(common_args + ["-Z14", "-z14", "-o", str(e14), str(edi14_path)], check=True)
    subprocess.run(common_args + ["-Z12", "-z13", "-o", str(e13), str(edi13_path)], check=True)
    subprocess.run(
        [
            "tile-join",
            "-f",
            "-pk",
            "-pC",
            "-n",
            "Edificios de Chihuahua",
            "-A",
            "Overture Maps (CDLA-Permissive-2.0) · INEGI MDE · Google Open Buildings 2.5D · OpenStreetMap (ODbL) · Microsoft",
            "-o",
            str(out_pm),
            str(e14),
            str(e13),
        ],
        check=True,
    )

    measured_total = (
        counts["measured_osm"]
        + counts["floors"]
        + counts["measured_inegi"]
        + counts["measured_google"]
    )
    stats = {
        **counts,
        "measured_total": measured_total,
        "measured_pct": round(100.0 * measured_total / max(1, counts["exported"]), 1),
        "measured": measured_total,
        "height_median_m": round(float(np.median(h_list)), 1) if h_list else 0.0,
        "height_max_m": round(float(max(h_list)), 1) if h_list else 0.0,
        "pmtiles_mb": round(out_pm.stat().st_size / 1e6, 2),
        "bbox": list(BBOX),
    }
    (PUBLIC_DIR / "stats.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    print("Buildings built:", json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
