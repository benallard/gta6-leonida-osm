# Step by step in QGIS

## Create the project

* Open QGIS → *Project ▸ New*. Save as `leonida.qgz` in the repo.
* *Project ▸ Properties ▸ CRS*: set **EPSG:3857** (Web Mercator). That matches how your coordinates were generated; if you prefer a metric feel closer to a paper grid, EPSG:3857 is still the safest with your data.

## Load the data

* Drag `leonida.osm` from Finder onto the Layers panel. QGIS (GDAL OSM driver) opens it as four layers: `points`, `lines`, `multilinestrings`, `multipolygons`.
* If the multipolygons layer looks wrong or relations are missing, convert once instead: `ogr2ogr -f GPKG leonida.gpkg leonida.osm` (Terminal; GDAL ships with QGIS under `/Applications/QGIS.app/Contents/MacOS/bin/`), then open `leonida.gpkg`. This also gives you one clean layer per theme.
* Add reference layers on the bottom: your GTADB TMS tiles (*Browser ▸ XYZ/TMS ▸ New Connection*, point at your local tile server) or the poster via *Layer ▸ Georeferencer*. This is your "does my styling look like the game" check.

## Style it

* Grab the  [OpenTopoMap QGIS stylesheet](https://github.com/FionaPrudhomme/Stylesheet-QGIS-OpenTopoMap) (clone or download ZIP).
* For each layer: *right-click ▸ Properties ▸ Symbology ▸ Style ▸ Load Style*, and pick the matching `.qml` from that repo.
* The style's rule filters are written for real-world OSM tags; your tagging follows OSM conventions (`highway=*`, `railway=*`, `natural=coastline`), so most rules will just match. Adjust the filters for the `gta:*` tags where you want game-specific rendering (metro, landmarks).
* Keep your `attic/ign-top25.mapcss` open in an editor as the color reference: JOSM MapCSS and QGIS `.qml` express the same ideas (line width, hatch, label) in different syntax, so it's a translation job, not a redesign.

## Compose the sheet

* *Project ▸ New Print Layout*, name it "TOP25".
* *Add Item ▸ Map*: drag a frame; in Item Properties set Scale = 25000.
* Still in the map item: Grids ▸ +, interval 1000 m, draw annotations → your 1 km grid.
* Add Legend, Scale Bar, North Arrow, title label; set page to A3 or A4 per your poster conventions.
* Export: *Layout ▸ Export as PDF*, 300 dpi, "Always export as vectors" on ([QGIS docs](https://docs.qgis.org/latest/li/docs/user_manual/print_composer/create_output.html)).

## Multi-sheet atlas (later, once single sheet works)

* Make a polygon layer with one rectangle per sheet (drawn in QGIS, 1 sheet = 1 feature, plus a name field).
* In the layout: *Atlas ▸ Generate an atlas*, coverage layer = that polygon layer, map item "controlled by atlas".
* *Atlas ▸ Export atlas as PDF* gives you the whole map book in one go.
