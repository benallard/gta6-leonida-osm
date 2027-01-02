# Leonida OSM — TOP 25 hiking map of GTA VI's State of Leonida

**OSM / OpenStreetMap data and JOSM workflow for GTA VI's State of Leonida.**
A community-generated `.osm` dataset (coastline, islands, railways, the
Vice City Metro, the interstate network), scripts that prepare GTADB's data
for it, and a QGIS project built from a readable style file, for a printed
**1:25 000 IGN TOP 25-style hiking map**. Unofficial fan project,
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
| `street_names.py` | GTADB's street names onto the streets in `leonida.osm`; `--missing`: the streets not drawn yet, as a layer to review |
| `buildings_to_osm.py` | GTADB's building outlines, one section at a time, as a layer to review |
| `boundaries_to_gpx.py` | GTADB's state, county, city and district boundaries as a background layer for JOSM |
| `qgis/` | The map itself: `leonida.yaml` + `leonida.osm` → QGIS project, see [qgis/README.md](qgis/README.md) |
| `feuille/` | The program and the style behind it. It can draw other maps too, see [feuille/README.md](feuille/README.md) |
| `attic/` | No longer used: the first PDF renderer (`osm_to_top25.py`) and the JOSM style (`ign-top25.mapcss`) |
| `scripts/gtabd_to_geojson.py` | api.gtadb.org (landmarks, geocode) → GeoJSON for JOSM |
| `make_tiles.sh`, `make_gtadb_tiles.py`, `gcp_tools.py` | Tile pipeline: R* poster + GTADB basemap → local TMS |
| `yanis18.jpeg`, `gtadb.vrt`, `*_tiles/` | Community basemap and tile pyramids |

## Quick start

1. To see the map: build the QGIS project, see [qgis/README.md](qgis/README.md).
2. To trace: open `leonida.osm` in [JOSM](https://josm.openstreetmap.de) and
   serve the basemap tiles via the TMS pipeline above.

## JOSM setup notes

- Plugins: `piclayer`, `contour`, `measurement`, `utilsplugin2`, `OpenData`.
- **Run the validator (Shift+V) before every commit**, there is no other check: it finds areas
  that aren't closed, broken multipolygons, crossing or unconnected ways and misspelt tags.
- Wild forest is `natural=wood`; `landuse=forest` is only for managed forest (by the lumber mill).
  Where the shore is the edge of the wood, the way keeps `natural=coastline`, and a multipolygon
  with that way as outer gets `natural=wood` (and `place=islet`, if it is the whole islet).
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
- **Code** (`*.py`, `*.sh`, `attic/ign-top25.mapcss`): [MIT](LICENSE-CODE).

## Legal

Personal use and free distribution with credit: tolerated fan-project practice.
No selling of prints; no Rockstar imagery as a base layer in published
artifacts. Keep the disclaimer: "Unofficial fan project, not affiliated
with Rockstar Games or Take-Two."
