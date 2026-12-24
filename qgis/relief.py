#!/usr/bin/env python3
"""
relief.py - make the contour lines and the hillshade for leonida.qgz.

    python3 relief.py            (once; again only if GTADB improves its elevation grid)

Downloads GTADB's 10 m elevation grid of Leonida (CC BY 4.0, https://github.com/rolux/gtageolib)
and writes relief/contours.gpkg and relief/hillshade.tif. Needs only Python 3 and QGIS.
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

    # The seabed (and "no data") becomes sea level, so the sea stays flat on the map.
    land = OUT / "land.bin"
    flat = array.array("h", (max(v, 0) for v in z))
    if sys.byteorder == "big":
        flat.byteswap()
    land.write_bytes(flat.tobytes())
    land.with_suffix(".hdr").write_text(
        f"ENVI\nsamples = {WIDTH}\nlines = {HEIGHT}\nbands = 1\nheader offset = 0\nfile type = ENVI Standard\n"
        f"data type = 2\ninterleave = bsq\nbyte order = 0\n")

    # The game's plane is EPSG:3857 metres around 0/0, like leonida.osm. A smooth 5 m
    # version avoids stair-steps in the lines.
    metres, smooth = OUT / "metres.tif", OUT / "smooth.tif"
    half = STEP / 2
    gdal("gdal_translate", "-ot", "Float32", "-scale", 0, 10000, 0, 1000, "-a_srs", "EPSG:3857", "-a_ullr",
         WEST - half, NORTH + half, WEST - half + WIDTH * STEP, NORTH + half - HEIGHT * STEP, land, metres)
    gdal("gdalwarp", "-overwrite", "-tr", 5, 5, "-r", "cubicspline", metres, smooth)

    shade, contours = OUT / "hillshade.tif", OUT / "contours.gpkg"
    try:
        contours.unlink(missing_ok=True)
        shade.unlink(missing_ok=True)
    except PermissionError:
        sys.exit("The relief files are in use: close the project in QGIS and run this again.")
    gdal("gdaldem", "hillshade", "-z", args.exaggerate, "-compute_edges", "-co", "COMPRESS=DEFLATE", smooth, shade)
    # offset by a hair, so ground lying exactly on a contour height doesn't fray
    gdal("gdal_contour", "-a", "elev", "-i", args.interval, "-off", 0.01, "-f", "GPKG", "-nln", "contours",
         smooth, contours)
    for f in (land, land.with_suffix(".hdr"), metres, smooth, *OUT.glob("*.aux.xml")):
        f.unlink(missing_ok=True)
    print(f"Written: {shade.relative_to(OUT.parent)}, {contours.relative_to(OUT.parent)}")


if __name__ == "__main__":
    main()
