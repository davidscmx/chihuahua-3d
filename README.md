# Chihuahua · Atlas 3D

Atlas 3D interactivo de la ciudad de Chihuahua y su valle completo en el navegador: **422,692 edificios texturizados** (**346,713 / 82.0% con altura real medida** mediante **INEGI MDE 1.5 m y 5 m** y **Google Open Buildings 2.5D Temporal**), relieve bare-earth (`Terreno`) del **Cerro Grande**, **Cerro del Coronel** y **Sierra Nombre de Dios**, luz solar por hora, buscador de monumentos, **35 edificios y esculturas históricas en 3D** (+ 36 modelos detallados de Plaza de Armas y Calle Libertad) y **5 recorridos gratuitos con audioguía** y glosario arquitectónico 3D de la Catedral.

- **Visor en vivo:** https://odisea.ai/chihuahua
- **Video destacado (360° y glosario 3D de la Catedral):** [Ver / descargar versión web 720p (6.8 MB)](https://github.com/davidscmx/chihuahua-3d/releases/download/v1.0.0/chihuahua-3d-highlights-web.mp4) · [Master 1080p (63 MB)](https://github.com/davidscmx/chihuahua-3d/releases/download/v1.0.0/chihuahua-3d-highlights-1080p.mp4) ([Release v1.0.0](https://github.com/davidscmx/chihuahua-3d/releases/tag/v1.0.0))
- **Parte del atlas nacional abierto:** [CoyStan/mexico-3d](https://github.com/CoyStan/mexico-3d)
- **Autor:** David (Odisea) — [@david_at_odisea](https://x.com/david_at_odisea)

![Plaza de Armas y Catedral Metropolitana al atardecer](docs/hero-plaza.png)

## Qué incluye este repositorio abierto

Para mantener limpio y ligero el repositorio público, aquí se publican los scripts del pipeline geoespacial, las estadísticas de compilación, el manifiesto de monumentos y los modelos `.glb` propios listos para reutilizarse:

| Ruta | Contenido |
| :--- | :--- |
| `scripts/chihuahua-atlas/` | Pipeline reproducible en Python (`build_heights.py`, `build_base.py`, `build_buildings.py`, `build_trees.py`, `build_relief.py`, `build_plaza_ground.py`, `common.py`) para extraer alturas reales INEGI MDE / Google 2.5D y generar `.pmtiles` y capas de vegetación/relieve sin conflictos con los monumentos 3D. |
| `lib/maps/landmarks-manifest.json` | 33 monumentos de Chihuahua con coordenadas WGS84, rotación, ajuste sobre el terreno (`terrainOffset`) y polígonos de exclusión (`footprint`). |
| `public/map-models/chihuahua/` | 33 modelos `.glb` comprimidos (Palacio de Gobierno, Quinta Gameros, Casa Chihuahua, Quinta Luz, Ángel de la Libertad, Presidencia Municipal, Puerta de Chihuahua, Santuario de Guadalupe, Torre Cenit, etc.) + 36 modelos de Plaza de Armas (`plaza/*.glb`) + `footprint.json` y `catedral.json`. |
| `public/chihuahua-3d/stats.json` | Cifras exactas de generación de teselas del valle completo (`[-106.22, 28.54, -105.94, 28.79]`). |

> Las teselas binarias `.pmtiles` y los escaneos fotogramétricos pesados de la Catedral Metropolitana se sirven directamente desde https://odisea.ai/chihuahua (ver créditos abajo y en [`CREDITS.md`](CREDITS.md)).

## Crédito especial: escaneo 3D de la Catedral Metropolitana

Los modelos 3D fotogramétricos de la **Catedral Metropolitana de Chihuahua** mostrados en el visor vivo **no son autoría de Odisea / David**, sino escaneos de terceros integrados con profundo respeto a sus autores originales:

- **Misiones Coloniales de Chihuahua** — [Catedral Metropolitana de Chihuahua](https://sketchfab.com/3d-models/catedral-metropolitana-de-chihuahua-e5e99c5296d1465299b35c47286feda8) (licencia **[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)**)
- **[paulinavianeycarrascoval](https://sketchfab.com/paulinavianeycarrascoval)** — [Catedral de Chihuahua](https://sketchfab.com/3d-models/catedral-de-chihuahua-71fa7c1866df4430990f53269a7d2ab1) (licencia **[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)**, adaptado: recortado, alineado y comprimido para carga web)

## Novedades en v2 (Alturas y terreno INEGI MDE + Google 2.5D)

- **82.0% de edificios con altura medida (`346,713 / 422,692`):** `build_heights.py` cruza los polígonos de Overture Maps con **274,556** alturas extraídas del nDSM de INEGI (`Superficie − Terreno`, MDE 1.5 m y 5 m derivados por fotogrametría estereoscópica satelital), **72,086** de **Google Open Buildings 2.5D Temporal (2023)** (desambiguando copas de árboles y torres posteriores) y **71** etiquetas `height`/`num_floors` de OSM, resolviendo torres reales de **77 a 130 m** en Distrito 1, Periférico de la Juventud y Centro.
- **Relieve `Terreno` (MDT) de INEGI:** `build_relief.py` fusiona el MDE bare-earth `Terreno` de INEGI con Copernicus / Mapzen DEM Terrarium (`z8–z12`) mediante suavizado coseno en los bordes del valle y nivelación dinámica sobre las terrazas cívicas.

## Vistas destacadas

| Distrito 1 y Periférico de la Juventud (v2) | Plaza Mayor y Palacio de Gobierno | Iluminación nocturna (20:48) |
| :---: | :---: | :---: |
| ![Torres corporativas en Distrito 1 y Periférico](docs/distrito1-skyline.png) | ![Plaza Mayor y Palacio de Gobierno](docs/plaza-mayor.png) | ![Vista nocturna del Centro Histórico](docs/night-mode.png) |

### Recorrido arquitectónico 3D por la Catedral Metropolitana

![Glosario arquitectónico 3D de la Catedral](docs/cathedral-glossary.png)

## Cómo regenerar las teselas localmente

Requiere Python 3.11+, `tippecanoe`, `pmtiles` y librerías geoespaciales (`shapely`, `pyarrow`, `overturemaps`, `rasterio`, `pyproj`, `scipy`, `mercantile`, `pillow`, `numpy`):

```bash
# 1. Alturas reales por edificio (INEGI MDE Superficie-Terreno 1.5 m / 5 m + Google Open Buildings 2.5D Temporal)
python3 scripts/chihuahua-atlas/build_heights.py

# 2. Edificios del valle desde Overture Maps (consume building_heights.parquet y excluye monumentos/agua)
python3 scripts/chihuahua-atlas/build_buildings.py

# 3. Red vial, túneles, puentes, ferrocarril Chepe, ríos/presas y parques
python3 scripts/chihuahua-atlas/build_base.py

# 4. Modelo digital de elevación bare-earth (INEGI MDE Terreno fusionado con Terrarium / Copernicus DEM)
python3 scripts/chihuahua-atlas/build_relief.py

# 5. Arbolado urbano y adoquín de Plaza de Armas
python3 scripts/chihuahua-atlas/build_trees.py
python3 scripts/chihuahua-atlas/build_plaza_ground.py
```

## English Summary

**Chihuahua · Atlas 3D** is an interactive WebGL city atlas of the entire Chihuahua valley (`https://odisea.ai/chihuahua`) featuring 422,692 buildings (**346,713 / 82.0% with real measured heights** from INEGI 1.5 m & 5 m stereoscopic photogrammetry MDE `DSM - DTM` and Google Open Buildings 2.5D Temporal 2023), bare-earth INEGI `Terreno` + Copernicus/Mapzen mountain relief, hourly solar lighting, 35 hero 3D landmarks (plus 36 Plaza de Armas corridor buildings), and 5 free Spanish audio tours including a 3D architectural glossary tour of the Cathedral. Pipeline scripts (`scripts/chihuahua-atlas/`) are MIT-licensed and original 3D `.glb` landmarks authored for this project (`public/map-models/chihuahua/`) are CC BY 4.0, while the live web viewer and audio platform at `https://odisea.ai/chihuahua` remain private. The 3D photogrammetry scans of the Catedral Metropolitana de Chihuahua are third-party works (not authored by Odisea/David), credited to Misiones Coloniales de Chihuahua (CC0 1.0) and paulinavianeycarrascoval (CC BY 4.0, adapted for web delivery).

## Licencias

- Scripts (`scripts/`): **MIT**
- Modelos 3D propios (`public/map-models/chihuahua/`): **CC BY 4.0** (David / Odisea)
- Visor web y plataforma de audioguías en vivo (`https://odisea.ai/chihuahua`): **código privado** (acceso gratuito y abierto sin registro)
- Escaneos 3D de la Catedral Metropolitana (terceros): **CC0 1.0** ([Misiones Coloniales de Chihuahua](https://sketchfab.com/3d-models/catedral-metropolitana-de-chihuahua-e5e99c5296d1465299b35c47286feda8)) y **CC BY 4.0** ([paulinavianeycarrascoval](https://sketchfab.com/3d-models/catedral-de-chihuahua-71fa7c1866df4430990f53269a7d2ab1), adaptado)
- Datos base y créditos completos: ver [`CREDITS.md`](CREDITS.md).
