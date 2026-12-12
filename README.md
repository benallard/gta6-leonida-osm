# Leonida Hiking Map (TOP 25 style) — project workspace

Goal: trace the State of Leonida (GTA VI) in OSM/JOSM data, then render a
printable 1:25k IGN-TOP25-style sheet (main sheet + Keys strip).

## 1. Install JOSM

- Download from https://josm.openstreetmap.de (Java required).
- Useful plugins (Edit > Preferences > Plugins):
  - `piclayer` — calibrate the YANIS/GTADB map image as tracing background
  - ` contour` — generate contours from a GeoTIFF DEM (use the LeonidaHeightmap output)
  - `measurement`, `utilsplugin2`, `todolist`

## 2. Background layers (in order, bottom to top)

1. **Base image**: download the YANIS v18 reconstruction image (see
   leonidabay.com or map.gtadb.org) and load it via PicLayer
   (Imagery > PicLayer > Create new picture from file). Calibrate with
   3 reference points using known landmark distances.
2. **GTADB tiles** (optional): if api.gtadb.org exposes XYZ tiles for GTA VI,
   add them as a Custom Tile Map Layer (Imagery > Image preferences > +),
   pattern: their documented tile URL.
3. **DEM**: generate a GeoTIFF from MelonHell/LeonidaHeightmap, load with the
   `contour` plugin to draw 5 m / 25 m contours (IGN-style équidistance).

## 3. Data sources

- Landmarks/POIs: https://api.gtadb.org (geocoding, landmarks, elevation, routes)
- Community geometry: GTADB CC BY 4.0 datasets (credit: "GTADB and contributors, CC BY 4.0")
- Elevation: MelonHell/LeonidaHeightmap (map-derived land, modeled ocean)

## 4. Mapping conventions (OSM tags)

- Roads: `highway=motorway/trunk/primary/secondary/residential/service`
  (Overseas Highway = `highway=trunk`, scenic: add `scenic=yes`)
- Trails/hiking paths: `highway=path` + `sac_scale` when known
- Water: `natural=water` + `water=lake/river`, Keys coast: `natural=coastline`
- Forest/park: `landuse=forest`, `leisure=nature_reserve` (Mount Kalaga NP)
- Marsh (Grassrivers): `natural=wetland` + `wetland=marsh`
- Buildings (Vice City): `building=yes` + `building:levels` where visible

## 5. Render to PDF

Two routes:

- **Quick (JOSM)**: apply `ign-top25.mapcss` (see this folder) as a custom
  MapCSS style (Edit > Preferences > Map Paint Styles > +), then
  File > Export to SVG/selection and print to PDF.
- **Proper (QGIS/Atlas)**: export GeoJSON from JOSM, build the IGN style in
  QGIS print layout with the Atlas plugin for the main sheet + Keys strip.

## Legal note

Personal use and free distribution with credit: tolerated fan-project practice.
No selling of prints; no Rockstar imagery as a base layer. Add a disclaimer
"Unofficial fan project, not affiliated with Rockstar Games or Take-Two".
