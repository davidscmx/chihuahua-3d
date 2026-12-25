# Chihuahua · Atlas 3D

Atlas 3D interactivo de la ciudad de Chihuahua y su valle completo en el navegador: **422,692 edificios texturizados**, relieve real del **Cerro Grande**, **Cerro del Coronel** y **Sierra Nombre de Dios**, luz solar por hora, buscador de monumentos, **35 edificios y esculturas históricas en 3D** (+ 36 modelos detallados de Plaza de Armas y Calle Libertad) y **5 recorridos gratuitos con audioguía** y glosario arquitectónico 3D de la Catedral.

- **Visor en vivo:** https://odisea.ai/chihuahua
- **Parte del atlas nacional abierto:** [CoyStan/mexico-3d](https://github.com/CoyStan/mexico-3d)
- **Autor:** David (Odisea) — [@david_at_odisea](https://x.com/david_at_odisea)

![Plaza de Armas y Catedral Metropolitana al atardecer](docs/hero-plaza.png)

## Qué incluye este repositorio abierto

Para mantener limpio y ligero el repositorio público, aquí se publican los scripts del pipeline geoespacial, las estadísticas de compilación, el manifiesto de monumentos y los modelos `.glb` propios listos para reutilizarse:

| Ruta | Contenido |
| :--- | :--- |
| `scripts/chihuahua-atlas/` | Pipeline reproducible en Python (`build_base.py`, `build_buildings.py`, `build_trees.py`, `build_relief.py`, `build_plaza_ground.py`, `common.py`) para generar `.pmtiles` y capas de vegetación/relieve sin conflictos con los monumentos 3D. |
| `lib/maps/landmarks-manifest.json` | 33 monumentos de Chihuahua con coordenadas WGS84, rotación, ajuste sobre el terreno (`terrainOffset`) y polígonos de exclusión (`footprint`). |
| `public/map-models/chihuahua/` | 33 modelos `.glb` comprimidos (Palacio de Gobierno, Quinta Gameros, Casa Chihuahua, Quinta Luz, Ángel de la Libertad, Presidencia Municipal, Puerta de Chihuahua, Santuario de Guadalupe, Torre Cenit, etc.) + 36 modelos de Plaza de Armas (`plaza/*.glb`) + `footprint.json` y `catedral.json`. |
| `public/chihuahua-3d/stats.json` | Cifras exactas de generación de teselas del valle completo (`[-106.22, 28.54, -105.94, 28.79]`). |

> Las teselas binarias `.pmtiles` y los escaneos fotogramétricos pesados de la Catedral Metropolitana se sirven directamente desde https://odisea.ai/chihuahua (ver `CREDITS.md` para los enlaces originales CC0 / CC BY 4.0 en Sketchfab).

## Vistas destacadas

| Plaza Mayor y Palacio de Gobierno | Iluminación nocturna (20:48) |
| :---: | :---: |
| ![Plaza Mayor y Palacio de Gobierno](docs/plaza-mayor.png) | ![Vista nocturna del Centro Histórico](docs/night-mode.png) |

### Recorrido arquitectónico 3D por la Catedral Metropolitana

![Glosario arquitectónico 3D de la Catedral](docs/cathedral-glossary.png)

## Cómo regenerar las teselas localmente

Requiere Python 3.11+, `tippecanoe`, `pmtiles` y librerías geoespaciales (`shapely`, `pyarrow`, `duckdb` / `overturemaps`, `pillow`, `numpy`):

```bash
# 1. Edificios del valle desde Overture Maps (excluye huellas de monumentos y cuerpos de agua)
python3 scripts/chihuahua-atlas/build_buildings.py

# 2. Red vial, túneles, puentes, ferrocarril Chepe, ríos/presas y parques
python3 scripts/chihuahua-atlas/build_base.py

# 3. Modelo digital de elevación Terrarium (Cerro Grande, Cerro del Coronel, Presa El Rejón)
python3 scripts/chihuahua-atlas/build_relief.py

# 4. Arbolado urbano y adoquín de Plaza de Armas
python3 scripts/chihuahua-atlas/build_trees.py
python3 scripts/chihuahua-atlas/build_plaza_ground.py
```

## English Summary

**Chihuahua · Atlas 3D** is an interactive WebGL city atlas of the entire Chihuahua valley (`https://odisea.ai/chihuahua`) featuring 422,692 buildings, Copernicus/Mapzen mountain relief, hourly solar lighting, 35 hero 3D landmarks (plus 36 Plaza de Armas corridor buildings), and 5 free Spanish audio tours including a 3D architectural glossary tour of the Cathedral. Pipeline scripts (`scripts/chihuahua-atlas/`) are MIT-licensed and custom 3D `.glb` landmarks (`public/map-models/chihuahua/`) are CC BY 4.0.

## Licencias

- Scripts (`scripts/`): **MIT**
- Modelos 3D propios (`public/map-models/chihuahua/`): **CC BY 4.0**
- Datos base y escaneos fotogramétricos externos: ver detalle completo en [`CREDITS.md`](CREDITS.md).
