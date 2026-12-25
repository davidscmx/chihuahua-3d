# Créditos y licencias — Chihuahua · Atlas 3D

Visor en vivo: https://odisea.ai/chihuahua

## Fuentes de datos abiertos

- **[Overture Maps](https://overturemaps.org)** (CDLA-Permissive-2.0): huellas de edificios, alturas base, red vial, cuerpos de agua (Río Chuvíscar, Presa El Rejón, Presa Chihuahua) y parques urbanos del valle de Chihuahua (`422,692` edificios exportados).
- **[INEGI — Modelos Digitales de Elevación (MDE 1.5 m y 5 m, Superficie y Terreno)](https://www.inegi.org.mx/temas/relieve/continental/)** (Libre uso INEGI): modelos digitales de superficie y terreno obtenidos mediante fotogrametría estereoscópica satelital de alta resolución, usados para el relieve bare-earth (`Terreno`) del valle y para extraer `274,556` alturas medidas de edificaciones (`Superficie − Terreno`).
- **[Google Open Buildings 2.5D Temporal (2023)](https://sites.research.google/gr/open-buildings/temporal/)** (CC BY 4.0 / ODbL 1.0): alturas temporales de edificaciones (`72,086` edificios adicionales y desambiguación de copas de árboles en zonas residenciales; total combinado con INEGI y OSM: `346,713` / `82.0%` de alturas medidas).
- **[OpenStreetMap](https://www.openstreetmap.org/copyright)** (ODbL): traza urbana, calles, puentes, túneles, ferrocarril Chepe, etiquetas y polígonos de apoyo.
- **[Mapzen Terrain Tiles / Copernicus DEM](https://github.com/tilezen/joerd)** (CC0 / Copernicus): modelo digital de elevación (Terrarium DEM) para el relieve del Cerro Grande, Cerro del Coronel, Presa El Rejón y la Sierra Nombre de Dios.
- **[Microsoft Building Footprints](https://github.com/microsoft/GlobalMLBuildingFootprints)** (ODbL): huellas auxiliares empleadas en la reconstrucción de Plaza de Armas y el corredor de Calle Libertad.

## Modelos 3D y fotogrametría

- **Catedral Metropolitana de Chihuahua (escaneos 3D de terceros, no autoría de Odisea / David):**
  - **[Misiones Coloniales de Chihuahua](https://sketchfab.com/3d-models/catedral-metropolitana-de-chihuahua-e5e99c5296d1465299b35c47286feda8)** — *Catedral Metropolitana de Chihuahua* bajo licencia **[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)**.
  - **[paulinavianeycarrascoval](https://sketchfab.com/paulinavianeycarrascoval)** — *[Catedral de Chihuahua](https://sketchfab.com/3d-models/catedral-de-chihuahua-71fa7c1866df4430990f53269a7d2ab1)* bajo licencia **[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)** *(adaptado: recortado, alineado y comprimido para renderizado web)*.
  - *(Los archivos `.glb` de la Catedral no se redistribuyen dentro de este repositorio; consulta las publicaciones originales en Sketchfab enlazadas arriba.)*
- **Monumentos y arquitectura histórica propios** (`public/map-models/chihuahua/*.glb` y `public/map-models/chihuahua/plaza/*.glb`): modelos originales optimizados en `.glb` (Meshopt/Draco) bajo licencia [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) de David (Odisea) (`@david_at_odisea`), con coordenadas, rotación y exclusiones en `lib/maps/landmarks-manifest.json`.

## Motor WebGL

- **[MapLibre GL JS](https://maplibre.org)** (BSD-3-Clause) y **[Three.js](https://threejs.org)** (MIT) para terreno Terrarium, iluminación solar dinámica, sombras y renders arquitectónicos en tiempo real.
