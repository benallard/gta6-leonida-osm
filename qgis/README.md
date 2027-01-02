# QGIS poster

A1 poster at 1:25 000, made from `../leonida.osm`. The scripts and the style know nothing about
Leonida: everything special about it is in `leonida.yaml`, and they can draw other maps too.

| File | What it is |
|---|---|
| `style.yaml` | **What the map looks like**: colours, widths, names, the sheet. Edit this. |
| `leonida.yaml` | **The Leonida map**: its data, centre, title, credits, and where it differs from `style.yaml` |
| `build.py` | Map file + `leonida.osm` + `style.yaml` → `leonida.qgz`. Run it after every change. |
| `make_project.py`, `maps.py` | The machinery behind it: the QGIS project, and reading the map file |
| `leonida_elevation.py`, `relief.py` | Download the elevation; make the contours, the hillshade and the sea depths in `relief/`. Run both once after cloning. |
| `icons/<key>/<value>.svg` | Symbols, looked up by tag: `amenity=hospital` → `icons/amenity/hospital.svg` |
| `patterns/` | Fill patterns (forest, wetland, sand, orchard) |
| `leonida.qgz`, `leonida.gpkg`, `osmconf.ini` | Generated, not in git |

## Routine

1. Save in JOSM, or change `style.yaml`.
2. `python3 build.py`. If only `style.yaml` changed, `python3 build.py --style-only` is quicker.
3. Open `leonida.qgz` (if it's still open: Project > Revert).

`build.py` finds QGIS's own Python by itself. If it doesn't, use `--qgis-python PATH`.

**`leonida.qgz` is overwritten every time.** Try things out in QGIS, then put the value you like
into `style.yaml`. The version before is kept as `leonida.previous.qgz`.

## New tags

Anything without a style is drawn in **pink**, and `build.py` lists it. For each one, pick one of these:

- **Same look as something else:** add it to the `tags` of that rule in `style.yaml`.
- **A new look:** copy a similar rule and change it.
- **An icon:** put an SVG at `icons/<key>/<value>.svg` ([Maki](https://github.com/mapbox/maki),
  [Temaki](https://github.com/rapideditor/temaki)). To make it recolourable, add
  `fill="param(fill) #000000"` to its `<svg>` element.
- **Leave it out on purpose:** for points, add it to *Too small for this scale*.

## Bus and metro lines

They are drawn from the route relations (`type=route` + `route=bus` or `route=subway`): add the
streets or tracks as members, not only the stops. `build.py` lists the routes that have none. Members
with a role `platform...` or `stop...` are left out. A street with several lines is drawn once.

The colour comes from the relation too: `colour=#e8312a` or `colour=red`. Without that tag it is the
one in `style.yaml`. Where lines with different colours share a street or track, the colours take turns.

## Relief

`python3 leonida_elevation.py` downloads GTADB's 10 m elevation grid, then `python3 relief.py` writes
`relief/contours.gpkg`, `relief/hillshade.tif` and `relief/depth.gpkg` (the seabed, down to 300 m).
They don't depend on `leonida.osm`, so once is enough. `--exaggerate 1` gives softer shading. The
heights and depths of the lines are in `style.yaml`: after changing them, run `relief.py` again.

The sea gets darker with depth, with a line at 2, 5, 10, 20, 50, 100 and 200 m; colours and lines are
under `depth:` in `style.yaml`. It is drawn under the areas, so the traced coastline cuts it off.

## Poster

Project > Layouts > *Poster 1:25000*, then Layout > Export as PDF.

For the final print, save the project as `leonida-print.qgz` first: `build.py` never touches that
one, so names moved by hand stay where you put them.

## Another map

Make a folder with a map file, say `cannes/cannes.yaml`, and run `python3 relief.py cannes/cannes.yaml`
and `python3 build.py cannes/cannes.yaml`. Everything they make goes in that folder.

```yaml
map:
  base style: ../style.yaml
  osm: cannes.osm                    # with whole ways, also where they leave the sheet
  elevation: elevation.tif           # optional; in metres, in a projection in metres
  seabed: no                         # yes if the elevation goes on below the sea
  crs: "EPSG:2154"                   # a projection with true metres, here Lambert-93
  land: sheet                        # an extract: closes the land along the edge of the sheet
  not styled: hidden                 # instead of pink
poster:
  centre: [1024700, 6280700]         # in that projection
  title: {text: CANNES}
  credits: {text: "© OpenStreetMap contributors (ODbL)"}
```

Anything in `style.yaml` can be changed there too. A rule with the same name is changed, a new one
goes in front of the others.

## Credits

Icons: Maki and Temaki, both CC0. Relief: [GTADB elevation grid](https://github.com/rolux/gtageolib),
CC BY 4.0.
