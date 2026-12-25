# Créditos y licencias — Chihuahua · Atlas 3D

Visor en vivo: https://odisea.ai/chihuahua

## Fuentes de datos abiertos

- **[Overture Maps](https://overturemaps.org)** (CDLA-Permissive-2.0): huellas de edificios, alturas base, red vial, cuerpos de agua (Río Chuvíscar, Presa El Rejón, Presa Chihuahua) y parques urbanos del valle de Chihuahua (`422,692` edificios exportados).
- **[OpenStreetMap](https://www.openstreetmap.org/copyright)** (ODbL): traza urbana, calles, puentes, túneles, ferrocarril Chepe, etiquetas y polígonos de apoyo.
- **[Mapzen Terrain Tiles / Copernicus DEM](https://github.com/tilezen/joerd)** (CC0 / Copernicus): modelo digital de elevación (Terrarium DEM) para el relieve del Cerro Grande, Cerro del Coronel, Presa El Rejón y la Sierra Nombre de Dios.
- **[Microsoft Building Footprints](https://github.com/microsoft/GlobalMLBuildingFootprints)** (ODbL): huellas auxiliares empleadas en la reconstrucción de Plaza de Armas y el corredor de Calle Libertad.

## Modelos 3D y fotogrametría

- **Catedral Metropolitana de Chihuahua**:
  - Escaneo 3D fotogramétrico por [Misiones Coloniales de Chihuahua](https://sketchfab.com/3d-models/catedral-metropolitana-de-chihuahua-e5e99c5296d1465299b35c47286feda8) (CC0 1.0).
  - Escaneo 3D de alta resolución por [paulinavianeycarrascoval](https://sketchfab.com/3d-models/catedral-de-chihuahua-71fa7c1866df4430990f53269a7d2ab1) (CC BY 4.0). *(Los archivos pesados `.glb` de la Catedral se enlazan aquí hacia sus publicaciones originales en Sketchfab y se sirven optimizados en el visor vivo.)*
- **Monumentos y arquitectura histórica propios** (`public/map-models/chihuahua/*.glb` y `public/map-models/chihuahua/plaza/*.glb`): modelos originales optimizados en `.glb` (Meshopt/Draco) bajo licencia [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), con coordenadas, rotación y exclusiones en `lib/maps/landmarks-manifest.json`.

## Motor WebGL

- **[MapLibre GL JS](https://maplibre.org)** (BSD-3-Clause) y **[Three.js](https://threejs.org)** (MIT) para terreno Terrarium, iluminación solar dinámica, sombras y renders arquitectónicos en tiempo real.
