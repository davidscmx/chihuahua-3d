#!/usr/bin/env python3
"""Download Overture streets/water/land_use and pack public/chihuahua-3d/base.pmtiles."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pyarrow.parquet as pq
import shapely

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (
    BBOX,
    CATEDRAL_ATRIUM_COORDS,
    PLAZA_DE_ARMAS_SQUARE_COORDS,
    PUBLIC_DIR,
    SCRATCH_DIR,
    ensure_dirs,
    load_rendered_water_polygons,
)

SEG_PARQUET = SCRATCH_DIR / "segments.parquet"
WATER_PARQUET = SCRATCH_DIR / "water.parquet"
LANDUSE_PARQUET = SCRATCH_DIR / "land_use.parquet"


def overture_download(otype: str, out: Path) -> None:
    if out.exists() and out.stat().st_size > 10_000:
        print(f"Using cached {out} ({out.stat().st_size / 1e6:.2f} MB)")
        return
    bbox_arg = ",".join(str(v) for v in BBOX)
    print(f"Downloading Overture {otype} for {bbox_arg}...")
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
            f"--type={otype}",
            "-o",
            str(out),
        ],
        check=True,
    )


def primary_name(val) -> str:
    if isinstance(val, dict):
        return (val.get("primary") or "").strip()
    if isinstance(val, str):
        return val.strip()
    return ""


def normalize_street_name(name: str) -> str:
    """Clean up common OSM/Overture Chihuahua street naming artifacts."""
    if not name:
        return ""
    s = name.replace("Avenida Idependencia", "Avenida Independencia")
    s = s.replace("Teofilo Borunda", "Teófilo Borunda")
    s = re.sub(r"^(Calle\s+)(Perif[eé]rico\b|Vialidad\b)", r"\2", s)
    s = re.sub(r"^(Avenida\s+)(Vialidad\b)", r"\2", s)
    s = re.sub(r"\s+-\s+", "-", s)
    for src, dst in ((" De La ", " de la "), (" De Las ", " de las "), (" Del ", " del ")):
        if src in s:
            idx = s.find(src)
            if idx > 0:
                s = s[:idx] + s[idx:].replace(src, dst)
    return s.strip()


def extract_road_flags(val) -> set[str]:
    flags: set[str] = set()
    if isinstance(val, list):
        for item in val:
            if isinstance(item, dict) and item.get("values"):
                flags.update(str(v) for v in item["values"] if v)
    return flags


def extract_level(val) -> int:
    if isinstance(val, list):
        for item in val:
            if isinstance(item, dict) and item.get("value") is not None:
                return int(item["value"])
    return 0


def extract_surface(val) -> str:
    if isinstance(val, list):
        for item in val:
            if isinstance(item, dict) and item.get("value"):
                return str(item["value"]).strip().lower()
    return ""


def road_class(subtype: str | None, cls_name: str | None, subclass: str | None) -> str | None:
    st = (subtype or "").lower()
    c = (cls_name or "").lower()
    sc = (subclass or "").lower()
    if st == "rail":
        return "ferrocarril" if c == "standard_gauge" else None
    if st != "road":
        return None
    if c in ("motorway", "trunk", "motorway_link", "trunk_link"):
        return "mayor"
    if c in ("primary", "primary_link"):
        return "primaria"
    if c in ("secondary", "secondary_link"):
        return "secundaria"
    if c in ("tertiary", "tertiary_link"):
        return "terciaria"
    if c == "pedestrian":
        return "peatonal"
    if c in ("residential", "living_street", "unclassified"):
        return "local"
    if c == "service":
        return None if sc in ("parking_aisle", "driveway") else "servicio"
    return None


def main() -> None:
    ensure_dirs()
    overture_download("segment", SEG_PARQUET)
    overture_download("water", WATER_PARQUET)
    overture_download("land_use", LANDUSE_PARQUET)
    clip_box = shapely.box(*BBOX)
    shapely.prepare(clip_box)

    # 1. Streets & rail
    seg_t = pq.read_table(
        SEG_PARQUET,
        columns=["geometry", "subtype", "class", "subclass", "names", "road_flags", "level_rules", "road_surface"],
    )
    seg_geoms = shapely.from_wkb(seg_t["geometry"].to_pylist())
    seg_subtypes = seg_t["subtype"].to_pylist()
    seg_classes = seg_t["class"].to_pylist()
    seg_subclasses = seg_t["subclass"].to_pylist()
    seg_names = seg_t["names"].to_pylist()
    seg_flags = seg_t["road_flags"].to_pylist()
    seg_levels = seg_t["level_rules"].to_pylist()
    seg_surfaces = seg_t["road_surface"].to_pylist()

    minzoom_by_class = {
        "mayor": 8,
        "primaria": 10,
        "secundaria": 11,
        "terciaria": 12,
        "ferrocarril": 12,
        "local": 13,
        "peatonal": 13,
        "servicio": 14,
    }
    stats = Counter()

    calles_path = SCRATCH_DIR / "calles.geojsonl"
    with calles_path.open("w", encoding="utf-8") as fc:
        for i, g in enumerate(seg_geoms):
            if g is None or g.is_empty:
                continue
            st = seg_subtypes[i]
            cls_raw = seg_classes[i]
            rc = road_class(st, cls_raw, seg_subclasses[i])
            if not rc:
                continue
            flags = extract_road_flags(seg_flags[i])
            if rc != "ferrocarril" and ("is_abandoned" in flags or "is_under_construction" in flags):
                continue

            props: dict[str, object] = {"clase": rc}
            if rc != "ferrocarril":
                if "is_link" in flags or (cls_raw or "").lower().endswith("_link"):
                    props["ramal"] = 1
                    stats["ramal"] += 1
                level = extract_level(seg_levels[i])
                if ("is_tunnel" in flags or level < 0) and not ("is_bridge" in flags and level > 0):
                    props["estructura"] = "tunel"
                    stats["tunel"] += 1
                elif "is_bridge" in flags:
                    props["estructura"] = "puente"
                    stats["puente"] += 1
                if rc in ("local", "servicio") and extract_surface(seg_surfaces[i]) in ("unpaved", "dirt", "gravel", "sand"):
                    props["superficie"] = "tierra"
                    stats["tierra"] += 1

            name = normalize_street_name(primary_name(seg_names[i]))
            if name and rc != "servicio":
                props["nombre"] = name

            stats[f"clase:{rc}"] += 1
            zmin = minzoom_by_class[rc]
            fc.write(
                json.dumps(
                    {
                        "type": "Feature",
                        "tippecanoe": {"minzoom": zmin, "layer": "calles"},
                        "properties": props,
                        "geometry": json.loads(shapely.to_geojson(g)),
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )
    print("Calles stats:", dict(sorted(stats.items())))

    # 2. Water polygons (Presa El Rejón, Presa Chihuahua, Río Chuvíscar)
    agua_path = SCRATCH_DIR / "agua.geojsonl"
    with agua_path.open("w", encoding="utf-8") as fw:
        for poly, subtype in load_rendered_water_polygons(WATER_PARQUET):
            fw.write(
                json.dumps(
                    {
                        "type": "Feature",
                        "tippecanoe": {"minzoom": 9, "layer": "agua"},
                        "properties": {"tipo": subtype or "water"},
                        "geometry": json.loads(shapely.to_geojson(poly)),
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )

    # 3. Parks, plazas, green zones + Centro civic plazas from OSM/local data
    lu_t = pq.read_table(LANDUSE_PARQUET, columns=["geometry", "subtype", "class", "names"])
    lu_geoms = shapely.from_wkb(lu_t["geometry"].to_pylist())
    lu_subtypes = lu_t["subtype"].to_pylist()
    lu_classes = lu_t["class"].to_pylist()

    parques_path = SCRATCH_DIR / "parques.geojsonl"
    with parques_path.open("w", encoding="utf-8") as fp:
        for i, g in enumerate(lu_geoms):
            if g is None or g.is_empty:
                continue
            st = str(lu_subtypes[i] or "").lower()
            cl = str(lu_classes[i] or "").lower()
            if st in ("park", "recreation", "horticulture") or cl in (
                "park",
                "garden",
                "recreation_ground",
                "grass",
                "plaza",
                "pitch",
                "cemetery",
                "stadium",
            ):
                if not g.is_valid:
                    g = shapely.make_valid(g)
                g = g.intersection(clip_box)
                if g.is_empty:
                    continue
                kind = "plaza" if cl == "plaza" else "parque"
                for poly in (list(g.geoms) if g.geom_type == "MultiPolygon" else [g]):
                    if poly.geom_type != "Polygon" or poly.is_empty:
                        continue
                    fp.write(
                        json.dumps(
                            {
                                "type": "Feature",
                                "tippecanoe": {"minzoom": 10 if kind == "parque" else 13, "layer": "parques"},
                                "properties": {"tipo": kind},
                                "geometry": json.loads(shapely.to_geojson(poly)),
                            },
                            separators=(",", ":"),
                        )
                        + "\n"
                    )

        # Explicitly include historic stone plazas so Plaza de Armas / Catedral atrium / Hidalgo / Mayor always look dressed
        plaza_features = [
            # Plaza de Armas
            shapely.Polygon(PLAZA_DE_ARMAS_SQUARE_COORDS),
            # Catedral atrium
            shapely.Polygon(CATEDRAL_ATRIUM_COORDS),
            # Plaza Hidalgo
            shapely.Polygon([
                (-106.07340, 28.63865),
                (-106.07290, 28.63820),
                (-106.07235, 28.63868),
                (-106.07285, 28.63912),
                (-106.07340, 28.63865),
            ]),
            # Plaza Mayor / Plaza de la Grandeza
            shapely.Polygon([
                (-106.07368, 28.63980),
                (-106.07262, 28.63890),
                (-106.07152, 28.63992),
                (-106.07258, 28.64082),
                (-106.07368, 28.63980),
            ]),
        ]
        for poly in plaza_features:
            fp.write(
                json.dumps(
                    {
                        "type": "Feature",
                        "tippecanoe": {"minzoom": 13, "layer": "parques"},
                        "properties": {"tipo": "piedra"},
                        "geometry": json.loads(shapely.to_geojson(poly)),
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )

    # 4. Clean civic, topographic & neighborhood labels (ZERO commercial POI spam)
    etiquetas = [
        ("cerro", 1, "Cerro Grande · 1,932 m", -106.0850, 28.5940, 9),
        ("cerro", 2, "Cerro del Coronel · 1,648 m", -106.0575, 28.6252, 10),
        ("cerro", 2, "Sierra Nombre de Dios", -106.0680, 28.7200, 10),
        ("agua", 1, "Presa El Rejón", -106.1290, 28.6140, 10),
        ("agua", 2, "Presa Chihuahua", -106.1764, 28.5645, 10),
        ("agua", 2, "Presa Chuvíscar", -106.1166, 28.5998, 11),
        ("agua", 3, "Río Chuvíscar", -106.0820, 28.6485, 11),
        ("parque", 1, "Plaza de Armas", -106.07671, 28.63628, 14),
        ("parque", 1, "Plaza Mayor", -106.07270, 28.63985, 14),
        ("parque", 2, "Plaza Hidalgo", -106.07285, 28.63865, 14),
        ("parque", 2, "Parque Lerdo", -106.07250, 28.63110, 13),
        ("parque", 2, "Parque El Palomar", -106.08270, 28.64160, 13),
        ("parque", 3, "Parque Tres Presas", -106.12650, 28.61080, 12),
        ("parque", 3, "Parque El Acueducto", -106.10380, 28.62580, 13),
        ("colonia", 1, "Centro Histórico", -106.0760, 28.6375, 12),
        ("colonia", 2, "San Felipe", -106.0985, 28.6490, 12),
        ("colonia", 2, "Santo Niño", -106.0785, 28.6545, 12),
        ("colonia", 3, "Santa Rosa", -106.0680, 28.6285, 13),
        ("colonia", 3, "Distrito 1", -106.1355, 28.6350, 12),
        ("colonia", 3, "Zona Dorada · Periférico", -106.1240, 28.6465, 12),
    ]
    eti_path = SCRATCH_DIR / "etiquetas.geojsonl"
    with eti_path.open("w", encoding="utf-8") as fe:
        for tipo, rango, nombre, lon, lat, zmin in etiquetas:
            fe.write(
                json.dumps(
                    {
                        "type": "Feature",
                        "tippecanoe": {"minzoom": zmin, "layer": "etiquetas"},
                        "properties": {"tipo": tipo, "rango": rango, "nombre": nombre},
                        "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    },
                    separators=(",", ":"),
                )
                + "\n"
            )

    out_pm = PUBLIC_DIR / "base.pmtiles"
    bbox_clip = ",".join(str(v) for v in BBOX)
    subprocess.run(
        [
            "tippecanoe",
            "-q",
            "-f",
            "-P",
            "-Z8",
            "-z14",
            f"--clip-bounding-box={bbox_clip}",
            "-pk",
            "-pf",
            "-r1",
            "-n",
            "Mapa base de Chihuahua",
            "-A",
            "Overture Maps (CDLA-Permissive-2.0) · OpenStreetMap (ODbL)",
            "-o",
            str(out_pm),
            str(calles_path),
            str(agua_path),
            str(parques_path),
            str(eti_path),
        ],
        check=True,
    )
    print(f"Wrote {out_pm} ({out_pm.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
