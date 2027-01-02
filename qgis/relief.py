#!/usr/bin/env python3
"""
relief.py - make the contour lines, the hillshade and the sea depths of a map.

    python3 relief.py [MAP]      (MAP: the map file, leonida.yaml if not given)

Once is enough, until the elevation changes, or the heights and depths of the lines in the style.
It reads the file called "elevation" in the map file: anything GDAL can read, in metres, in a
projection in metres. With "seabed: yes" in the map file, below zero is the seabed; where it has no
data, the sea is as deep as it gets. Many elevation models stop at the coast: leave it out for those.

Writes relief/contours.gpkg, relief/hillshade.tif and, with a seabed, relief/depth.gpkg.
build.py uses them. The QGIS project needs them to stay in relief/.
Options: --exaggerate N (heights in the hillshade, default 1.5), --ogr2ogr PATH, --qgis-python PATH.
"""
import argparse
import array
import json
import math
import subprocess
import sys
from pathlib import Path

from build import DEFAULT_MAP, continue_in_qgis_python, find_ogr2ogr, gdal_env, in_qgis_python


def main():
    ap = argparse.ArgumentParser(description="elevation -> contours, hillshade and sea depths")
    ap.add_argument("map", nargs="?", type=Path, default=DEFAULT_MAP)
    ap.add_argument("--exaggerate", type=float, default=1.5)
    ap.add_argument("--ogr2ogr", help="path to ogr2ogr if it isn't found by itself")
    ap.add_argument("--qgis-python", help="path to QGIS's Python if it isn't found by itself")
    args = ap.parse_args()
    if not in_qgis_python():
        continue_in_qgis_python(args.qgis_python)
    from maps import Map
    chart = Map(args.map)
    ogr = args.ogr2ogr or find_ogr2ogr()
    if not ogr:
        sys.exit("ogr2ogr not found. It comes with QGIS; give its path with --ogr2ogr.")
    if not chart.elevation:
        sys.exit(f"{chart.file.name} has no 'elevation'.")
    if not chart.elevation.exists():
        sys.exit(f"{chart.elevation} doesn't exist yet."
                 + (" Run leonida_elevation.py first." if chart.file == DEFAULT_MAP else ""))
    ogr, env, out = Path(ogr), gdal_env(ogr), chart.relief

    def tool(name):
        return str(ogr.with_name(name + ogr.suffix))

    def gdal(name, *a):
        if subprocess.run([tool(name), *map(str, a), "-q"], env=env).returncode:
            sys.exit(f"{name} failed.")

    out.mkdir(exist_ok=True)
    info = subprocess.run([tool("gdalinfo"), "-json", str(chart.elevation)], env=env, capture_output=True, text=True)
    if info.returncode:
        sys.exit(f"Can't read {chart.elevation}:\n{info.stderr}")
    info = json.loads(info.stdout)
    (width, height), (west, dx, _, north, _, dy) = info["size"], info["geoTransform"]
    wkt = info.get("coordinateSystem", {}).get("wkt", "")
    if not wkt or wkt.startswith(("GEOGCRS", "GEOGCS")):
        sys.exit(f"{chart.elevation.name} has to be in a projection in metres, like {chart.crs}. "
                 f"Convert it with gdalwarp -t_srs {chart.crs}")
    nodata = info["bands"][0].get("noDataValue")
    srs = out / "elevation.wkt"
    srs.write_text(wkt, encoding="utf-8")

    def write_tif(values, tif):
        raw = tif.with_suffix(".bin")
        raw.write_bytes(values.tobytes())
        raw.with_suffix(".hdr").write_text(
            f"ENVI\nsamples = {width}\nlines = {height}\nbands = 1\nheader offset = 0\nfile type = ENVI Standard\n"
            f"data type = 4\ninterleave = bsq\nbyte order = {int(sys.byteorder == 'big')}\n")
        gdal("gdal_translate", "-a_srs", srs, "-a_ullr", west, north, west + width * dx, north + height * dy, raw, tif)
        raw.unlink()
        raw.with_suffix(".hdr").unlink()

    raw = out / "values.bin"
    gdal("gdal_translate", "-ot", "Float32", "-of", "ENVI", chart.elevation, raw)
    z = array.array("f", raw.read_bytes())
    if "byte order = 1" in raw.with_suffix(".hdr").read_text() and sys.byteorder == "little":
        z.byteswap()
    raw.unlink()
    raw.with_suffix(".hdr").unlink()

    style = chart.style["relief"]
    # every depth the style uses, for a line or for a colour
    depths = sorted({*style["depth"]["lines"]["depths"], *(t["from"] for t in style["depth"]["tints"])} - {0})
    bottom = -(depths[-1] + 100)
    if nodata is not None and not isinstance(nodata, str):
        gone = array.array("f", [nodata])[0]
        z = array.array("f", (bottom if v == gone else v for v in z))
    if any(map(math.isnan, z)):
        z = array.array("f", (bottom if math.isnan(v) else v for v in z))
    print(f"Highest point: {max(z):.0f} m")

    # The seabed (and "no data") becomes sea level, so the sea stays flat in the hillshade.
    # A smooth 5 m version avoids stair-steps in the lines.
    metres, smooth = out / "metres.tif", out / "smooth.tif"
    write_tif(array.array("f", (max(v, 0) for v in z)), metres)
    gdal("gdalwarp", "-overwrite", "-tr", 5, 5, "-r", "cubicspline", metres, smooth)

    shade, contours, depth = out / "hillshade.tif", out / "contours.gpkg", out / "depth.gpkg"
    try:
        for f in (contours, shade, depth):
            f.unlink(missing_ok=True)
    except PermissionError:
        sys.exit("The relief files are in use: close the project in QGIS and run this again.")
    gdal("gdaldem", "hillshade", "-z", args.exaggerate, "-compute_edges", "-co", "COMPRESS=DEFLATE", smooth, shade)
    # offset by a hair, so ground lying exactly on a contour height doesn't fray
    gdal("gdal_contour", "-a", "elev", "-i", style["contours"]["others"]["every"], "-off", 0.01, "-f", "GPKG",
         "-nln", "contours", smooth, contours)

    # The sea: the same with the land flat and "no data" as deep as it gets. The seabed is rough, so it
    # is averaged to 30 m first. "bands" are the areas between two depths, for the colours.
    coarse, bands = out / "coarse.tif", out / "bands.gpkg"
    if chart.seabed:
        write_tif(array.array("f", (min(max(v, bottom), 0) for v in z)), metres)
        gdal("gdalwarp", "-overwrite", "-tr", 30, 30, "-r", "average", metres, coarse)
        gdal("gdalwarp", "-overwrite", "-tr", 10, 10, "-r", "cubicspline", coarse, smooth)
        levels = [-d for d in reversed(depths)]
        gdal("gdal_contour", "-a", "elev", "-fl", *levels, "-f", "GPKG", "-nln", "lines", smooth, depth)
        bands.unlink(missing_ok=True)
        gdal("gdal_contour", "-p", "-amin", "low", "-amax", "high", "-fl", 10 * bottom, *levels, 1000, "-f", "GPKG",
             "-nln", "bands", smooth, bands)          # without outer limits GDAL drops the first and last band
        gdal("ogr2ogr", "-update", depth, bands)
    else:
        print("No seabed (see the map file), so the sea gets one colour.")

    for f in (metres, smooth, coarse, bands, srs, *out.glob("*.aux.xml")):
        f.unlink(missing_ok=True)
    print("Written: " + ", ".join(f"relief/{f.name}" for f in (shade, contours, depth) if f.exists()))


if __name__ == "__main__":
    main()
