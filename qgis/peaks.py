#!/usr/bin/env python3
"""peaks.py - the highest peaks of GTADB's elevation grid, as a JOSM file (peaks.osm).
Put it next to relief.py and run it after relief.py. Elevation: GTADB / gtageolib (CC BY 4.0)."""
import array, math, sys
from pathlib import Path

COUNT, MIN_DROP = 50, 20      # MIN_DROP: metres you must descend before climbing to a higher peak
W, H, STEP, WEST, NORTH = 1485, 1997, 10, -10750, 10750
HERE = Path(__file__).resolve().parent
grid = HERE / "relief" / "elevation_10m.bin"
if not grid.exists():
    grid = HERE / "elevation_10m.bin"
z = array.array("h", grid.read_bytes())
if sys.byteorder == "big":
    z.byteswap()
assert len(z) == W * H, "unexpected grid size"

parent = array.array("i", [-1]) * len(z)

def find(i):
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i

peaks = []   # (height, drop, cell); heights in decimetres
top = set()
# flood from the top down: where two hills meet, the lower one's drop is known
for i in sorted((i for i in range(len(z)) if z[i] > 0), key=z.__getitem__, reverse=True):
    parent[i] = i
    top.add(i)
    r, c = divmod(i, W)
    for rr in range(max(r - 1, 0), min(r + 2, H)):
        for cc in range(max(c - 1, 0), min(c + 2, W)):
            j = rr * W + cc
            if j == i or parent[j] < 0:
                continue
            a, b = find(i), find(j)
            if a == b:
                continue
            if z[a] < z[b]:
                a, b = b, a
            parent[b] = a
            top.discard(b)
            if b != i:
                peaks.append((z[b], z[b] - z[i], b))
peaks += [(z[i], z[i], i) for i in top]   # highest point of each island
best = sorted((p for p in peaks if p[1] >= MIN_DROP * 10), reverse=True)[:COUNT]

out = ['<?xml version="1.0" encoding="UTF-8"?>', '<osm version="0.6" upload="never" generator="peaks.py">']
for n, (h, drop, i) in enumerate(best, 1):
    r, c = divmod(i, W)
    x, y = WEST + c * STEP, NORTH - r * STEP
    lon = math.degrees(x / 6378137)
    lat = math.degrees(math.atan(math.sinh(y / 6378137)))
    out.append(f'  <node id="-{n}" lat="{lat:.7f}" lon="{lon:.7f}">'
               f'<tag k="natural" v="peak"/><tag k="ele" v="{round(h / 10)}"/></node>')
    print(f"{n:2}  {h / 10:6.1f} m   drop {drop / 10:5.1f} m   x={x} y={y}")
out.append("</osm>")
(HERE / "peaks.osm").write_text("\n".join(out) + "\n", encoding="utf-8")