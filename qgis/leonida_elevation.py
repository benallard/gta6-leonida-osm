#!/usr/bin/env python3
"""
leonida_elevation.py - download the elevation of Leonida and save it as relief/elevation.tif.

    python3 leonida_elevation.py     (once; again with --download if GTADB improves its grid)
    python3 relief.py                (then this, to make the relief from it)

It is GTADB's 10 m elevation grid (CC BY 4.0, https://github.com/rolux/gtageolib).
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
    ap = argparse.ArgumentParser(description="GTADB's elevation grid -> relief/elevation.tif")
    ap.add_argument("--download", action="store_true", help="again, even if it is already there")
    ap.add_argument("--ogr2ogr", help="path to ogr2ogr if it isn't found by itself")
    args = ap.parse_args()
    ogr = args.ogr2ogr or find_ogr2ogr()
    if not ogr:
        sys.exit("ogr2ogr not found. It comes with QGIS; give its path with --ogr2ogr.")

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

    # Decimetres -> metres. The game's plane is EPSG:3857 metres around 0/0, like leonida.osm.
    header, half = grid.with_suffix(".hdr"), STEP / 2
    header.write_text(
        f"ENVI\nsamples = {WIDTH}\nlines = {HEIGHT}\nbands = 1\nheader offset = 0\nfile type = ENVI Standard\n"
        f"data type = 2\ninterleave = bsq\nbyte order = 0\n")
    tif = OUT / "elevation.tif"
    cmd = [Path(ogr).with_name("gdal_translate" + Path(ogr).suffix), "-q", "-ot", "Float32",
           "-scale", 0, 10000, 0, 1000, "-a_srs", "EPSG:3857", "-a_ullr", WEST - half, NORTH + half,
           WEST - half + WIDTH * STEP, NORTH + half - HEIGHT * STEP, grid, tif]
    failed = subprocess.run([str(c) for c in cmd], env=gdal_env(ogr)).returncode
    header.unlink()
    if failed:
        sys.exit("gdal_translate failed.")
    print(f"Written: relief/{tif.name}. Now run relief.py.")


if __name__ == "__main__":
    main()
