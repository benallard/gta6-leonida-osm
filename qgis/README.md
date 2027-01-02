# QGIS poster

A1 poster at 1:25 000, made from `../leonida.osm` by [feuille](../feuille/README.md), which also has
the style. Everything special about Leonida is in `leonida.yaml`.

| File | What it is |
|---|---|
| `leonida.yaml` | **The Leonida map**: its data, centre, title, credits, and where it differs from the style |
| [`style.yaml`](../feuille/src/feuille/style.yaml) | **What the map looks like**: colours, widths, names, the sheet |
| `leonida_elevation.py` | Downloads the elevation |
| `peaks.py` | Finds the highest peaks in it, for JOSM |
| `leonida.qgz`, `leonida.gpkg`, `osmconf.ini`, `relief/` | Generated, not in git |

## Once after cloning

```
pipx install --editable ../feuille     (or: uv tool install --editable ../feuille)
python3 leonida_elevation.py
feuille relief
```

`--editable` makes changes in the style and the program count right away. Without installing,
`python3 ../feuille/src/feuille` does the same as `feuille`.

## Routine

1. Save in JOSM, or change the style.
2. `feuille build`, in this folder. If only the style changed, `feuille build --style-only` is quicker.
3. Open `leonida.qgz` (if it's still open: Project > Revert).

It finds QGIS's own Python by itself. If it doesn't, use `--qgis-python PATH`.

**`leonida.qgz` is overwritten every time.** Try things out in QGIS, then put the value you like
into `style.yaml`. The version before is kept as `leonida.previous.qgz`.

## New tags

Anything without a style is drawn in **pink**, and `feuille build` lists it. For each one, pick one of these:

- **Same look as something else:** add it to the `tags` of that rule in `style.yaml`.
- **A new look:** copy a similar rule and change it.
- **An icon:** put an SVG at `../feuille/src/feuille/icons/<key>/<value>.svg` ([Maki](https://github.com/mapbox/maki),
  [Temaki](https://github.com/rapideditor/temaki)). To make it recolourable, add
  `fill="param(fill) #000000"` to its `<svg>` element.
- **Leave it out on purpose:** for points, add it to *Too small for this scale*.

## Bus and metro lines

They are drawn from the route relations (`type=route` + `route=bus` or `route=subway`): add the
streets or tracks as members, not only the stops. `feuille build` lists the routes that have none. Members
with a role `platform...` or `stop...` are left out. A street with several lines is drawn once.

The colour comes from the relation too: `colour=#e8312a` or `colour=red`. Without that tag it is the
one in `style.yaml`. Where lines with different colours share a street or track, the colours take turns.

## Relief

`python3 leonida_elevation.py` downloads GTADB's 10 m elevation grid, then `feuille relief` writes
`relief/contours.gpkg`, `relief/hillshade.tif` and `relief/depth.gpkg` (the seabed, down to 300 m).
They don't depend on `leonida.osm`, so once is enough. `--exaggerate 1` gives softer shading. The
heights and depths of the lines are in `style.yaml`: after changing them, run `feuille relief` again.

The sea gets darker with depth, with a line at 2, 5, 10, 20, 50, 100 and 200 m; colours and lines are
under `depth:` in `style.yaml`. It is drawn under the areas, so the traced coastline cuts it off.

## Poster

Project > Layouts > *Poster 1:25000*, then Layout > Export as PDF.

For the final print, save the project as `leonida-print.qgz` first: `feuille build` never touches that
one, so names moved by hand stay where you put them.

## Credits

Icons: Maki and Temaki, both CC0. Relief: [GTADB elevation grid](https://github.com/rolux/gtageolib),
CC BY 4.0.
