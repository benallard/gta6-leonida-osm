# feuille

Printed topographic maps, from an OpenStreetMap file, an elevation model and a readable style file.
The result is a QGIS project with the sheet ready to print.

```
pipx install ./feuille          (or: uv tool install ./feuille)

feuille relief cannes.yaml      once: contours, hillshade and sea depths
feuille build cannes.yaml       after every change of the data or the style
```

It needs [QGIS](https://qgis.org), and finds QGIS's own Python by itself. Without installing it,
`python3 feuille/src/feuille build cannes.yaml` does the same.

In a folder with only one map file, its name can be left out. `feuille build --help` lists the options.

## The map file

Give each map its own folder: everything that is made goes next to the map file.

```yaml
map:
  osm: cannes.osm                    # with whole ways, also where they leave the sheet
  elevation: elevation.tif           # optional; in metres, in a projection in metres
  seabed: no                         # yes if the elevation goes on below the sea
  crs: "EPSG:2154"                   # a projection with true metres, here Lambert-93
  land: sheet                        # an extract: closes the land along the edge of the sheet.
                                     # coastline: the coastline in the file is complete
  not styled: hidden                 # or pink, to find what has no rule yet
poster:
  centre: [1024700, 6280700]         # in that projection
  title: {text: CANNES}
  credits: {text: "© OpenStreetMap contributors (ODbL)"}
```

## The style

[`style.yaml`](src/feuille/style.yaml) is the base of every map: colours, widths, names, the sheet.
Anything in it can be changed in the map file. A rule with the same name is changed, a new one goes
in front of the others, and any other list is replaced. To start from another style altogether, name
it in the map file: `base style: my-style.yaml`.

- `icons/<key>/<value>.svg`: symbols, looked up by tag: `amenity=hospital` → `icons/amenity/hospital.svg`
- `patterns/`: fill patterns (woods, scrub, orchard, vineyard, wetland, sand, cemetery). Woods follow `leaf_type`:
  rings for broadleaved, firs for needleleaved, both for mixed

## What is in a .qgz

`feuille text map.qgz` prints a QGIS project as text, for comparing two of them, or for git:

    git config diff.qgz.textconv "feuille text"

## Tests

`python3 -m pytest` in this folder, with a Python that has PyQGIS (without it, some are skipped).

## Credits

Icons: [Maki](https://github.com/mapbox/maki) and [Temaki](https://github.com/rapideditor/temaki), both CC0. Some icons and the patterns are our own, after the legend of IGN's TOP25.
