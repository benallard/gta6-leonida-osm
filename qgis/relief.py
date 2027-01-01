#!/usr/bin/env python3
"""
relief.py - make the contour lines, the hillshade and the sea depths for leonida.qgz.

    python3 relief.py            (once; again only if GTADB improves its elevation grid)

Downloads GTADB's 10 m elevation grid of Leonida (CC BY 4.0, https://github.com/rolux/gtageolib)
and writes relief/contours.gpkg, relief/hillshade.tif and relief/depth.gpkg. Needs only Python 3 and QGIS.
Options: --interval M (contour interval, default 5), --exaggerate X (hillshade, default 1.5),
--download (fetch the grid again), --ogr2ogr PATH.
"""
import argparse
import array
import subprocess
import sys
import urllib.request
from pathlib import Path

from build import find_ogr2ogr, gdal_env

OUT = Path(__file__).resolve().parent / "relief"
URL = "https://raw.githubusercontent.com/rolux/gtageolib/HEAD/data/elevation_10m.bin"

# From gtageolib's data/manifest.json: int16, decimetres, rows north to south; the values sit on
# grid nodes, the first one at x = -10750, y = 10750.
WIDTH, HEIGHT, STEP, WEST, NORTH = 1485, 1997, 10, -10750, 10750

# The sea depths that get a line, in metres. The grid stops at 300 m; further out it has no data.
DEPTHS = [2, 5, 10, 20, 50, 100, 200]
DEEPEST = 300


def main():
    ap = argparse.ArgumentParser(description="contours and hillshade for leonida.qgz")
    ap.add_argument("--interval", type=float, default=5)
    ap.add_argument("--exaggerate", type=float, default=1.5)
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--ogr2ogr", help="path to ogr2ogr if it isn't found by itself")
    args = ap.parse_args()
    ogr = args.ogr2ogr or find_ogr2ogr()
    if not ogr:
        sys.exit("ogr2ogr not found. It comes with QGIS; give its path with --ogr2ogr.")
    ogr, env = Path(ogr), gdal_env(ogr)

    def gdal(tool, *a):
        if subprocess.run([str(ogr.with_name(tool + ogr.suffix)), *map(str, a), "-q"], env=env).returncode:
            sys.exit(f"{tool} failed.")

    OUT.mkdir(exist_ok=True)
    grid = OUT / "elevation_10m.bin"
    if args.download or not grid.exists():
        print("Downloading the elevation grid (6 MB) ...")
        try:
            data = urllib.request.urlopen(URL, timeout=60).read()
        except OSError as e:
            sys.exit(f"Download failed ({e}).\nFetch {URL}\nyourself and save it as {grid}")
        grid.write_bytes(data)
    z = array.array("h", grid.read_bytes())
    if sys.byteorder == "big":
        z.byteswap()
    if len(z) != WIDTH * HEIGHT:
        sys.exit(f"{grid.name} has {len(z)} values instead of {WIDTH * HEIGHT}: has GTADB changed the grid?")
    print(f"Highest point: {max(z) / 10:.0f} m")

    def to_tif(values, tif):
        """Decimetres -> a GeoTIFF in metres. The game's plane is EPSG:3857 metres around 0/0, like leonida.osm."""
        raw = tif.with_suffix(".bin")
        cells = array.array("h", values)
        if sys.byteorder == "big":
            cells.byteswap()
        raw.write_bytes(cells.tobytes())
        raw.with_suffix(".hdr").write_text(
            f"ENVI\nsamples = {WIDTH}\nlines = {HEIGHT}\nbands = 1\nheader offset = 0\nfile type = ENVI Standard\n"
            f"data type = 2\ninterleave = bsq\nbyte order = 0\n")
        half = STEP / 2
        gdal("gdal_translate", "-ot", "Float32", "-scale", 0, 10000, 0, 1000, "-a_srs", "EPSG:3857", "-a_ullr",
             WEST - half, NORTH + half, WEST - half + WIDTH * STEP, NORTH + half - HEIGHT * STEP, raw, tif)
        raw.unlink()
        raw.with_suffix(".hdr").unlink()

    # The seabed (and "no data") becomes sea level, so the sea stays flat in the hillshade.
    # A smooth 5 m version avoids stair-steps in the lines.
    metres, smooth = OUT / "metres.tif", OUT / "smooth.tif"
    to_tif((max(v, 0) for v in z), metres)
    gdal("gdalwarp", "-overwrite", "-tr", 5, 5, "-r", "cubicspline", metres, smooth)

    shade, contours, depth = OUT / "hillshade.tif", OUT / "contours.gpkg", OUT / "depth.gpkg"
    try:
        for f in (contours, shade, depth):
            f.unlink(missing_ok=True)
    except PermissionError:
        sys.exit("The relief files are in use: close the project in QGIS and run this again.")
    gdal("gdaldem", "hillshade", "-z", args.exaggerate, "-compute_edges", "-co", "COMPRESS=DEFLATE", smooth, shade)
    # offset by a hair, so ground lying exactly on a contour height doesn't fray
    gdal("gdal_contour", "-a", "elev", "-i", args.interval, "-off", 0.01, "-f", "GPKG", "-nln", "contours",
         smooth, contours)

    # The sea: the same with the land flat and "no data" as deep as it gets. The seabed is rough, so it
    # is averaged to 30 m first. "bands" are the areas between two depths, for the colours.
    coarse = OUT / "coarse.tif"
    to_tif((min(max(v, -DEEPEST * 10), 0) for v in z), metres)
    gdal("gdalwarp", "-overwrite", "-tr", 30, 30, "-r", "average", metres, coarse)
    gdal("gdalwarp", "-overwrite", "-tr", 10, 10, "-r", "cubicspline", coarse, smooth)
    levels = [-d for d in reversed(DEPTHS)]
    gdal("gdal_contour", "-a", "elev", "-fl", *levels, "-f", "GPKG", "-nln", "lines", smooth, depth)
    bands = OUT / "bands.gpkg"
    bands.unlink(missing_ok=True)
    gdal("gdal_contour", "-p", "-amin", "low", "-amax", "high", "-fl", -1000, *levels, 1000, "-f", "GPKG",
         "-nln", "bands", smooth, bands)          # without outer limits GDAL drops the first and last band
    gdal("ogr2ogr", "-update", depth, bands)

    for f in (metres, smooth, coarse, bands, *OUT.glob("*.aux.xml")):
        f.unlink(missing_ok=True)
    print("Written: " + ", ".join(str(f.relative_to(OUT.parent)) for f in (shade, contours, depth)))


if __name__ == "__main__":
    main()
