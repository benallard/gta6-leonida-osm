# Leonida OSM — TOP 25 hiking map of GTA VI's State of Leonida

**OSM / OpenStreetMap data and JOSM workflow for GTA VI's State of Leonida.**
A community-generated `.osm` dataset (coastline, islands, railways, the
Vice City Metro, the interstate network), a JOSM MapCSS style, and
`osm_to_top25.py` — a Python renderer that turns any `.osm` file into a
printable **1:25 000 IGN TOP 25-style hiking-map PDF** with index page,
1 km grid, scale bar and auto-generated legend. Unofficial fan project,
not affiliated with Rockstar Games or Take-Two. **Do not upload to the
real OpenStreetMap.**

Status: work in progress. Done: coastline & islands, full railway network,
interstate corridors. Next: metro details, trails, landuse, county import.

## What's in the repo

| Path | What it is |
|---|---|
| `leonida.osm` | The dataset — single source of truth (edit in JOSM) |
| `landmarks_to_osm.py` | `landmarks.json` → JOSM-importable `.osm` layer (game plane → Web Mercator) |
| `landmark_photos.py` | Copies GTADB landmark photos with GPS EXIF injected for JOSM's photo layer |
| `osm_to_top25.py` | Renderer: `.osm` → multi-sheet TOP 25-style vector PDF (`pip3 install reportlab`) |
| `ign-top25.mapcss` | JOSM style: IGN colours, hatched rail, plum metro, wetland hatch |
| `CONVENTIONS.md` | Tagging rules: road classes vs shields (`network`/`ref`), rail, water, admin |
| `scripts/gtabd_to_geojson.py` | api.gtadb.org (landmarks, geocode) → GeoJSON for JOSM |
| `make_tiles.sh`, `make_gtadb_tiles.py`, `gcp_tools.py` | Tile pipeline: R* poster + GTADB basemap → local TMS |
| `yanis18.jpeg`, `gtadb.vrt`, `*_tiles/` | Community basemap and tile pyramids |

## Quick start

1. `pip3 install reportlab`
2. Render what's mapped so far:
   `python3 osm_to_top25.py leonida.osm -o top25.pdf --title "Leonida"`
3. To trace: open `leonida.osm` in [JOSM](https://josm.openstreetmap.de),
   load the `ign-top25.mapcss` style (Map Paint Styles > +) and serve the
   basemap tiles via the TMS pipeline above.

## JOSM setup notes

- Plugins: `piclayer`, `contour`, `measurement`, `utilsplugin2`, `OpenData`.
- Background layers, bottom to top: YANIS/GTADB tiles (TMS or PicLayer),
  GTADB GeoJSON reference points, your data on top.
- Contours: build a GeoTIFF from [LeonidaHeightmap](https://github.com/MelonHell/LeonidaHeightmap),
  render 5 m bands with the `contour` plugin (IGN équidistance).

## Data sources

- Landmarks/geocoding/elevation: [api.gtadb.org](https://api.gtadb.org)
- Community geometry: GTADB, CC BY 4.0 — "GTADB and contributors, CC BY 4.0"
- District/county polygons (deferred): gtamap.io `data/areas/gta6.json` (87 districts, 5 counties)
- Elevation: MelonHell/LeonidaHeightmap
- Scale reference: ~1.48 m/px on the GTADB metric grid (±2%)

## License

Split licensing, mirroring upstream [GTADB](https://github.com/gtadb/gtadb.org):

- **Data** (`leonida.osm`, `landmarks.json`, photos): [CC BY 4.0](LICENSE).
  Attribution: "Benoît Allard, Leonida Map (CC BY 4.0)", including
  "GTA VI Landmarks Data (CC BY 4.0) — https://map.gtadb.org" for anything
  derived from the GTADB landmark snapshot.
- **Code** (`*.py`, `*.sh`, `ign-top25.mapcss`): [MIT](LICENSE-CODE).

## Legal

Personal use and free distribution with credit: tolerated fan-project practice.
No selling of prints; no Rockstar imagery as a base layer in published
artifacts. Keep the disclaimer: "Unofficial fan project, not affiliated
with Rockstar Games or Take-Two."
