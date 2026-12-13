#!/usr/bin/env python3
"""
trace_coast.py - auto-trace the coastline of a game-map image into a JOSM-ready .osm

    python3 trace_coast.py gtadb.vrt -o coast.osm --preview preview.png

It finds the sea by its colour, keeps only the sea that is connected to the map
border (lakes and thin rivers are ignored), traces the land/sea boundary,
simplifies it and writes closed natural=coastline ways, land on the LEFT of each
way (counter-clockwise rings), which is the OSM coastline convention.

Then in JOSM:  File > Open coast.osm  (opens as its own layer, flagged upload=never),
compare it with the backdrop, fix what is wrong by hand (move/delete nodes, Shift+Y
simplify), and merge it (Ctrl+M) into your main layer when happy.

Input (one of):
  source                  a georeferenced raster GDAL can read, e.g. gtadb.vrt from
                          make_gtadb_tiles.sh (coordinates = game metres = EPSG:3857).
                          Needs the gdalinfo / gdal_translate command-line tools.
  --png FILE --extent ulx uly lrx lry
                          a plain RGB image plus its extent in game metres
                          (uses no GDAL at all)

First run with --colors to see which colours dominate and pick the sea colour:
    python3 trace_coast.py gtadb.vrt --colors

Main options:
  --sea-color R,G,B   colour of the sea (default 44,104,164, the gtadb sea colour)
  --tol N             colour distance accepted as sea (default 40)
  --blue              instead of one colour, treat any blue-dominant pixel as water
                      (use when the sea has depth shading)
  --res M             working resolution in m/px (default 2; use 4 if memory is tight)
  --min-width M       sea features narrower than this are removed: rivers, canals
                      (default 20 m; 0 disables)
  --simplify M        simplification tolerance in metres (default 3)
  --min-area M2       ignore land pieces smaller than this (default 5000 m2)
  --max-nodes N       split long rings into ways of at most N nodes (default 500)

Requires: pip3 install numpy scipy scikit-image pillow
"""
import argparse
import json
import math
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi
from skimage import measure

Image.MAX_IMAGE_PIXELS = None
R = 6378137.0


# --------------------------------------------------------------------------
def load_png(path):
    return np.asarray(Image.open(path).convert("RGB"))


def load_gdal(path, res):
    try:
        info = json.loads(subprocess.check_output(["gdalinfo", "-json", path]))
    except FileNotFoundError:
        sys.exit("gdalinfo not found (brew install gdal), or use --png with --extent")
    cc = info["cornerCoordinates"]
    ulx, uly = cc["upperLeft"]
    lrx, lry = cc["lowerRight"]
    w, h = int(round((lrx - ulx) / res)), int(round((uly - lry) / res))
    tmp = os.path.join(tempfile.mkdtemp(), "work.png")
    print(f"Reading {path}: extent x {ulx:.0f}..{lrx:.0f}, y {lry:.0f}..{uly:.0f} m -> {w} x {h} px at {res} m/px")
    subprocess.check_call(["gdal_translate", "-q", "-of", "PNG", "-r", "nearest", "-outsize", str(w), str(h),
                           "-b", "1", "-b", "2", "-b", "3", "-co", "ZLEVEL=1", path, tmp])
    return load_png(tmp), (ulx, uly, lrx, lry)


def top_colors(rgb, n=12):
    h, w, _ = rgb.shape
    counts = np.zeros(32768, np.int64)
    for y0 in range(0, h, 1024):
        b = rgb[y0:y0 + 1024].astype(np.uint16)
        key = ((b[..., 0] >> 3) << 10) | ((b[..., 1] >> 3) << 5) | (b[..., 2] >> 3)
        counts += np.bincount(key.ravel(), minlength=32768)
    total = counts.sum()
    print("Most common colours (quantised to 8 levels):")
    for k in np.argsort(counts)[::-1][:n]:
        r, g, b = ((k >> 10) & 31) * 8 + 4, ((k >> 5) & 31) * 8 + 4, (k & 31) * 8 + 4
        print(f"  {r:3d},{g:3d},{b:3d}   {100.0 * counts[k] / total:5.1f} %")


def water_mask(rgb, mode, color, tol, block=512):
    h, w, _ = rgb.shape
    out = np.zeros((h, w), bool)
    col = np.array(color, np.int32)
    for y0 in range(0, h, block):
        b = rgb[y0:y0 + block].astype(np.int32)
        if mode == "blue":
            out[y0:y0 + block] = (b[..., 2] - b[..., 0] > 35) & (b[..., 2] >= b[..., 1])
        else:
            out[y0:y0 + block] = ((b - col) ** 2).sum(axis=2) <= tol * tol
    return out


def disk(r):
    y, x = np.ogrid[-r:r + 1, -r:r + 1]
    return (x * x + y * y) <= r * r


def signed_area(xy):
    x, y = xy[:, 0], xy[:, 1]
    return 0.5 * float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]))


def to_lonlat(x, y):
    return math.degrees(x / R), math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)


# --------------------------------------------------------------------------
def trace(rgb, extent, a):
    h, w, _ = rgb.shape
    ulx, uly, lrx, lry = extent
    rx, ry = (lrx - ulx) / w, (uly - lry) / h
    res = (rx + ry) / 2

    water = water_mask(rgb, "blue" if a.blue else "color", a.sea_color, a.tol)
    print(f"Water pixels: {100.0 * water.mean():.1f} % of the image")

    r = int(round(a.min_width / 2 / res))
    pad = r + 3
    sea = np.pad(water, pad, constant_values=True)          # open sea all around the map
    if r > 0:
        print(f"Removing sea features narrower than {a.min_width:g} m (disk radius {r} px)...")
        sea = ndi.binary_opening(sea, structure=disk(r), border_value=1)
    lab, _ = ndi.label(sea)
    sea = lab == lab[0, 0]                                  # only the sea that touches the border
    del lab

    print("Tracing contours...")
    contours = measure.find_contours(sea.astype(np.float32), 0.5)
    tol_px = a.simplify / res
    rings = []                                              # (area_m2, xy metres (closed), px for preview)
    for c in contours:
        if len(c) < 8:
            continue
        s = measure.approximate_polygon(c, tolerance=tol_px)
        if len(s) < 4:
            continue
        if not np.allclose(s[0], s[-1]):
            s = np.vstack([s, s[0]])
        xy = np.stack([ulx + (s[:, 1] - pad + 0.5) * rx, uly - (s[:, 0] - pad + 0.5) * ry], axis=1)
        area = signed_area(xy)
        if abs(area) < a.min_area:
            continue
        if area < 0:                                        # land on the left = counter-clockwise
            xy = xy[::-1]
            s = s[::-1]
        rings.append((abs(area), xy, np.stack([s[:, 1] - pad + 0.5, s[:, 0] - pad + 0.5], axis=1)))
    rings.sort(key=lambda t: -t[0])
    return rings, res


def write_osm(rings, path, max_nodes, island_area):
    nid = [0]
    wid = [0]
    nodes_xml, ways_xml = [], []
    n_nodes = n_ways = 0
    for idx, (area, xy, _) in enumerate(rings):
        pts = xy[:-1]                                       # drop the closing duplicate
        ids = []
        for x, y in pts:
            nid[0] -= 1
            lon, lat = to_lonlat(x, y)
            nodes_xml.append(f"  <node id='{nid[0]}' action='modify' visible='true' lat='{lat:.7f}' lon='{lon:.7f}' />")
            ids.append(nid[0])
        cyc = ids + [ids[0]]
        n = len(ids)
        chunks = []
        start = 0
        while start < n:
            end = min(start + max_nodes, n)
            chunks.append(cyc[start:end + 1])
            start = end
        for ch in chunks:
            wid[0] -= 1
            tags = ["    <tag k='natural' v='coastline' />"]
            if len(chunks) == 1 and idx > 0:
                tags.append(f"    <tag k='place' v='{'island' if area >= island_area else 'islet'}' />")
            ways_xml.append(f"  <way id='{wid[0]}' action='modify' visible='true'>\n" +
                            "\n".join(f"    <nd ref='{r}' />" for r in ch) + "\n" + "\n".join(tags) + "\n  </way>")
        n_nodes += n
        n_ways += len(chunks)
    with open(path, "w") as f:
        f.write("<?xml version='1.0' encoding='UTF-8'?>\n<osm version='0.6' upload='never' generator='trace_coast.py'>\n")
        f.write("\n".join(nodes_xml) + "\n" + "\n".join(ways_xml) + "\n</osm>\n")
    return n_nodes, n_ways


def write_preview(rgb, rings, path, maxdim=2400):
    h, w, _ = rgb.shape
    s = min(1.0, maxdim / max(h, w))
    im = Image.fromarray(rgb).resize((max(1, int(w * s)), max(1, int(h * s))), Image.BILINEAR)
    d = ImageDraw.Draw(im)
    for i, (_, _, px) in enumerate(rings):
        d.line([(x * s, y * s) for x, y in px], fill=(255, 0, 0) if i == 0 else (255, 230, 0), width=2)
    im.save(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="?", help="georeferenced raster (e.g. gtadb.vrt)")
    ap.add_argument("--png", help="plain RGB image instead of a GDAL source")
    ap.add_argument("--extent", nargs=4, type=float, metavar=("ULX", "ULY", "LRX", "LRY"))
    ap.add_argument("-o", "--out", default="coast.osm")
    ap.add_argument("--preview", help="write a PNG with the traced rings drawn on the map")
    ap.add_argument("--colors", action="store_true", help="list the dominant colours and exit")
    ap.add_argument("--sea-color", default="44,104,164")
    ap.add_argument("--tol", type=float, default=40.0)
    ap.add_argument("--blue", action="store_true")
    ap.add_argument("--res", type=float, default=2.0)
    ap.add_argument("--min-width", type=float, default=20.0)
    ap.add_argument("--simplify", type=float, default=3.0)
    ap.add_argument("--min-area", type=float, default=5000.0)
    ap.add_argument("--island-area", type=float, default=250000.0, help="m2 above which a ring is place=island, else islet")
    ap.add_argument("--max-nodes", type=int, default=500)
    a = ap.parse_args()
    a.sea_color = tuple(int(v) for v in a.sea_color.split(","))

    if a.png:
        if not a.extent:
            sys.exit("--png needs --extent ulx uly lrx lry (game metres)")
        rgb, extent = load_png(a.png), tuple(a.extent)
    elif a.source:
        rgb, extent = load_gdal(a.source, a.res)
    else:
        ap.error("give a source raster or --png/--extent")

    if a.colors:
        top_colors(rgb)
        return

    rings, res = trace(rgb, extent, a)
    if not rings:
        sys.exit("No land found. Check --sea-color/--tol (try --colors) or use --blue.")
    n_nodes, n_ways = write_osm(rings, a.out, a.max_nodes, a.island_area)
    print(f"{len(rings)} ring(s): largest {rings[0][0] / 1e6:.2f} km2, smallest {rings[-1][0]:.0f} m2")
    print(f"Wrote {a.out}: {n_nodes} nodes, {n_ways} ways")
    if a.preview:
        write_preview(rgb, rings, a.preview)
        print(f"Wrote {a.preview} (red = largest ring, yellow = islands)")


if __name__ == "__main__":
    main()
