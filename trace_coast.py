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
simplify), and merge it into your main layer when happy (Layers panel: right-click
the coast layer > Merge).

Already traced islands / coastline?  Add  --existing your_main.osm  and the script
  - matches every new ring to your old coastline/island objects (ways and
    multipolygon relations tagged place=island/islet or natural=coastline),
  - copies their names and other descriptive tags (place, name*, alt_name, wikidata,
    wikipedia, description, note, gta:*) onto the new rings,
  - prints what matched, what did not, and a JOSM search expression that selects the
    old objects the new rings replace, so you can delete them before merging.
  Your existing file is only read, never modified.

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
import xml.etree.ElementTree as ET
from xml.sax.saxutils import quoteattr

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
KEEP_TAGS = ("place", "name", "alt_name", "official_name", "short_name", "wikidata",
             "wikipedia", "description", "note", "gta:")


def merc(lon, lat):
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def join_rings(segs):
    """Join node-id lists end to end into closed rings (outer rings of a relation)."""
    segs = [list(x) for x in segs if len(x) > 1]
    rings = []
    while segs:
        cur = segs.pop()
        while cur[0] != cur[-1]:
            for i, x in enumerate(segs):
                if x[0] == cur[-1]:
                    cur = cur + x[1:]
                elif x[-1] == cur[-1]:
                    cur = cur + x[::-1][1:]
                elif x[-1] == cur[0]:
                    cur = x[:-1] + cur
                elif x[0] == cur[0]:
                    cur = x[::-1][:-1] + cur
                else:
                    continue
                segs.pop(i)
                break
            else:
                break
        if cur[0] == cur[-1] and len(cur) >= 4:
            rings.append(cur)
    return rings


def load_existing(path):
    """Return (islands, chain): old island-like objects, and old open natural=coastline ways."""
    root = ET.parse(path).getroot()
    nodes = {n.get("id"): merc(float(n.get("lon")), float(n.get("lat")))
             for n in root.findall("node") if n.get("lat") and n.get("action") != "delete"}
    ways = {}
    for w in root.findall("way"):
        if w.get("action") == "delete":
            continue
        ways[w.get("id")] = ([nd.get("ref") for nd in w.findall("nd")],
                             {t.get("k"): t.get("v") for t in w.findall("tag")})
    islands, chain = [], []
    for wid, (refs, tg) in ways.items():
        coast = tg.get("natural") == "coastline"
        isl = tg.get("place") in ("island", "islet")
        if not (coast or isl):
            continue
        pts = [nodes[r] for r in refs if r in nodes]
        if len(pts) < 2:
            continue
        if refs[0] == refs[-1] and len(pts) >= 4:
            islands.append(dict(kind="way", id=wid, tags=tg, pts=np.array(pts), members=[]))
        elif coast:
            chain.append(wid)
    for rel in root.findall("relation"):
        if rel.get("action") == "delete":
            continue
        tg = {t.get("k"): t.get("v") for t in rel.findall("tag")}
        if tg.get("type") != "multipolygon" or tg.get("place") not in ("island", "islet"):
            continue
        outer = [m.get("ref") for m in rel.findall("member") if m.get("type") == "way" and m.get("role") in ("outer", "")]
        rings = join_rings([ways[o][0] for o in outer if o in ways])
        pts = [np.array([nodes[r] for r in ring if r in nodes]) for ring in rings]
        pts = [p for p in pts if len(p) >= 4]
        if pts:
            islands.append(dict(kind="relation", id=rel.get("id"), tags=tg,
                                pts=max(pts, key=len), members=outer))
    return islands, chain


def match_existing(rings, path):
    """Match old islands to new rings. Returns (extra_tags per ring index, report lines)."""
    islands, chain = load_existing(path)
    extra = {i: {} for i in range(len(rings))}
    matched, unmatched, replaced = [], [], []
    for it in sorted(islands, key=lambda d: d["kind"] != "way"):      # ways first, relations after
        lo, hi = it["pts"].min(axis=0), it["pts"].max(axis=0)
        best, bestf = None, 0.0
        for i, (area, xy, _) in enumerate(rings):
            if hi[0] < xy[:, 0].min() or lo[0] > xy[:, 0].max() or hi[1] < xy[:, 1].min() or lo[1] > xy[:, 1].max():
                continue
            # symmetric overlap: old vertices inside the new ring, or new vertices inside the old
            # one (a sloppy old trace may lie outside the real coast, or inside it)
            f = max(float(measure.points_in_poly(it["pts"], xy).mean()),
                    float(measure.points_in_poly(xy, it["pts"]).mean()))
            if f > bestf:
                best, bestf = i, f
        label = it["tags"].get("name") or "(unnamed)"
        if best is not None and bestf >= 0.5:
            for k, v in it["tags"].items():
                if k.startswith(KEEP_TAGS) and k not in extra[best]:
                    extra[best][k] = v
            matched.append((label, it["kind"], it["id"], best))
            replaced.append(("type:" + it["kind"], it["id"]))
            for m in it["members"]:
                replaced.append(("type:way", m))
        else:
            unmatched.append((label, it["kind"], it["id"]))
    lines = []
    lines.append(f"Existing data: {len(islands)} island-like object(s), {len(chain)} open coastline way(s)")
    for label, kind, oid, i in matched:
        lines.append(f"  matched  {label!r:28} {kind} {oid} -> new ring #{i + 1} ({rings[i][0] / 1e6:.3f} km2)")
    for label, kind, oid in unmatched:
        lines.append(f"  NO MATCH {label!r:28} {kind} {oid}  (no new ring covers it: keep it, check by hand)")
    used = {m[3] for m in matched}
    fresh = [i for i in range(len(rings)) if i not in used]
    lines.append(f"  new rings without an old counterpart: {len(fresh)}" +
                 (f" (#{', #'.join(str(i + 1) for i in fresh[:12])}{', ...' if len(fresh) > 12 else ''})" if fresh else ""))
    seen = set()
    sel = [f"({t} id:{i})" for t, i in replaced if not ((t, i) in seen or seen.add((t, i)))]
    if sel:
        lines.append("JOSM search (in your main layer) for the old islands/relations these rings replace:")
        lines.append("  " + " OR ".join(sel))
    if chain:
        lines.append("JOSM search for the old open coastline chain (replaced by the new mainland ring):")
        lines.append("  " + " OR ".join(f"(type:way id:{c})" for c in chain))
    return extra, lines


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


def write_osm(rings, path, max_nodes, island_area, extra=None):
    extra = extra or {}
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
        keep_whole = bool(extra.get(idx))                   # named rings stay a single way
        step = n if keep_whole else max_nodes
        while start < n:
            end = min(start + step, n)
            chunks.append(cyc[start:end + 1])
            start = end
        for ch in chunks:
            wid[0] -= 1
            tags = ["    <tag k='natural' v='coastline' />"]
            ex = extra.get(idx, {})
            if len(chunks) == 1 and idx > 0 and "place" not in ex:
                tags.append(f"    <tag k='place' v='{'island' if area >= island_area else 'islet'}' />")
            if len(chunks) == 1:
                for k, v in ex.items():
                    tags.append(f"    <tag k={quoteattr(k)} v={quoteattr(v)} />")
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
    ap.add_argument("--existing", help="your current .osm: match old islands/coastline and carry their names over")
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
    extra, report = ({}, [])
    if a.existing:
        extra, report = match_existing(rings, a.existing)
    n_nodes, n_ways = write_osm(rings, a.out, a.max_nodes, a.island_area, extra)
    print(f"{len(rings)} ring(s): largest {rings[0][0] / 1e6:.2f} km2, smallest {rings[-1][0]:.0f} m2")
    print(f"Wrote {a.out}: {n_nodes} nodes, {n_ways} ways")
    for line in report:
        print(line)
    if a.preview:
        write_preview(rgb, rings, a.preview)
        print(f"Wrote {a.preview} (red = largest ring, yellow = islands)")


if __name__ == "__main__":
    main()
