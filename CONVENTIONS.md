# Leonida Map — Tagging & Mapping Conventions

Working conventions for the Leonida hiking-map project. Inspired by the
(pre-release, dormant) `leonida_gis` taxonomy, adapted to post-release data.
References: `ign-top25.mapcss` (style), README.md (setup).

## 0. Golden rules

1. **Data discipline**: our OSM dataset is the single source of truth.
   GTADB tiles/API and the R* TMS are reference layers — never leave
   imported API snapshots accumulating in the dataset.
2. **`highway=*` describes the road's physical character, not its shield.**
   Shields live in `network` + `ref`.
3. Every mapped feature should be traceable to evidence: a tile layer,
   API result, or trailer/screenshot source. Note the source in
   `source=*` when it's not the obvious R* background.

## 1. Roads

| R* label | Physical reality | Tags |
|---|---|---|
| Interstate | Grade-separated, controlled access | `highway=motorway` + `network=US:I` + `ref=<n>` |
| U.S. Route | Divided, sometimes at-grade | `highway=trunk` (or `primary`) + `network=US:US` |
| State Route | Arterial | `highway=primary` (or `secondary`) + `network=US:FL` + `ref=<n>` |
| County Route | Minor arterial / rural | `highway=secondary` (or `tertiary`) + `network=US:FL:<county>` |
| Toll | Not a class | `toll=yes` on top of the correct class |

- When shield and looks disagree, looks win for `highway=*`.
- Overseas Highway: `highway=trunk`, scenic: `scenic=yes`.
- Ramps/links: `highway=motorway_link` etc., never bare class.
- Junctions: OSM-style turn restrictions (`type=restriction`,
  `restriction=no_left_turn`, …) — matters for Vice City interchanges.
- Trails/hiking paths: `highway=path` + `sac_scale` when known.

## 1b. Railways

- Mainline/freight network: `railway=rail` + `usage=main|branch`,
  `service=` unset. Yards: `service=yard|siding|spur`.
  Add `electrified=*`, `maxspeed` where visible.
- Vice City Metro: `railway=subway` for the whole system, surface or not
  (class follows the system). Underground: `tunnel=yes`.
  Street-running lines: `railway=light_rail` instead — decide per line.
- Lines: `type=route_master` + `route=subway` relations, one per line,
  `ref=<M1>`, `direction=*` per track, same scheme as road routes.
- Render: mainline = IGN hatched black/white; metro = thin solid dark,
  dashed where `tunnel=yes`.

## 2. Water & coast

- Lakes/sea: `natural=water` + `water=lake|river|pond` (Lake Leonida).
- Coastline: `natural=coastline` (Leonida Keys, modeled ocean).
- Marsh (Grassrivers): `natural=wetland` + `wetland=marsh`.
- Canals/drainage: `waterway=canal|stream|river`.

## 3. Vegetation & land

- Forest: `landuse=forest` (+ `leaf_type` where visible).
- Parks: `leisure=park`; Mount Kalaga National Park:
  `boundary=national_park` + `leisure=nature_reserve`.
- Meadows: `landuse=meadow`; agriculture (Kelly County): `landuse=farmland`.
- Urban: `landuse=residential|industrial|commercial`.

## 4. Administrative hierarchy (per GTADB geocode)

- `admin_level=2` country: United States of America
- `admin_level=4` state: Leonida (LE)
- `admin_level=6` county: e.g. Vice-Dale County, Kelly County, Leonard County
- `admin_level=8` locality: Vice City, Port Gellhorn, Ambrosia
- Names from the API's `address_components` (`long_name` authoritative).

## 5. Buildings & POIs

- `building=yes` + `building:levels` where visible from tiles.
- Named landmarks: use GTADB `geocode` results; keep `gtadb_id=<id>`
  as a cross-reference tag (e.g. `L172`), type → matching OSM tag
  (`tourism=hotel`, `shop=*`, `amenity=*`).
- Streets: `name` from API `route` components (abbreviate per US style,
  e.g. "Miramar Dr").

## 6. Elevation & contours

- Elevation from api.gtadb.org `/elevation` (game plane x/y) and
  MelonHell/LeonidaHeightmap DEM.
- Contour bands: 5 m équidistance, every 5th line thick (IGN style,
  rgb(177,113,88) at 75% opacity per leonida_gis).

## 7. Coordinate plane

- Everything (R* tiles, GTADB API, landmarks) lives in the game's
  Cartesian plane. If serving slippy tiles, record origin/scale/axis
  conversions in the tile-server config — one place, documented.

## 8. Licences & credit

- GTADB data: CC BY 4.0 — credit "GTADB and contributors, CC BY 4.0".
- Heightmap: MelonHell/LeonidaHeightmap.
- Disclaimer on any published artifact: "Unofficial fan project, not
  affiliated with Rockstar Games or Take-Two."
- Personal use + free distribution; no selling of prints.
