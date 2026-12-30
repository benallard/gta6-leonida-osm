#!/usr/bin/env python3
"""
boundaries_to_gpx.py - GTADB's administrative boundaries as a background layer for JOSM.

    python3 boundaries_to_gpx.py        # -> boundaries.gpx, open it in JOSM next to leonida.osm

It is only there to look at: it shows which of your roads, rivers and coastlines a boundary follows.
The boundary itself is a relation of those ways in leonida.osm:
    type=boundary + boundary=administrative + admin_level=<number> + name=<name>, members: outer
The ways themselves get no boundary tags.

    black   4   state
    red     6   county
    blue    8   city
    green   10  district: the sections of buildings_to_osm.py and street_names.py

Where several run together, only the highest is drawn: a county line is also the edge of the cities
and districts beside it. The labels are in the middle of the areas, with the admin_level.
Out at sea the lines follow nothing. Data: geocoding.json of
https://github.com/rolux/gtageolib (CC BY 4.0), downloaded if it isn't there.
"""
import math
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

from street_names import HERE, in_ring, load, lonlat

LEVELS = [                      # admin_level, colour, GTADB's fields (the first one that is set)
    (4, "#000000", ("administrative_area_level_1",)),
    (6, "#E00000", ("administrative_area_level_2",)),
    (8, "#0040FF", ("locality",)),
    (10, "#00A000", ("sublocality_level_1", "administrative_area_level_3")),
]
WIDTH = 3                       # pixels
JOSM = "http://josm.openstreetmap.de/"


def areas():
    """(nodes, [({admin_level: name}, rings)]) for each of GTADB's pieces."""
    d = load("geocoding.json")
    pieces = []
    for piece in d["pieces"]:
        names = {f: d["strings"][v] for f, v in zip(d["fields"], piece["properties"]) if v is not None}
        found = {level: next((names[f] for f in fields if f in names), None) for level, _, fields in LEVELS}
        pieces.append((found, [ring for polygon in piece["polygons"] for ring in polygon]))
    return [n[:2] for n in d["nodes"]], pieces


def edges(pieces):
    """{(node, node): the pieces beside it}"""
    out = defaultdict(set)
    for i, (_, rings) in enumerate(pieces):
        for ring in rings:
            for a, b in zip(ring, ring[1:] + ring[:1]):
                if a != b:
                    out[min(a, b), max(a, b)].add(i)
    return out


def chains(segments):
    """Joins the segments (node, node) into lines that end where more than two meet."""
    beside = defaultdict(set)
    for a, b in segments:
        beside[a].add(b)
        beside[b].add(a)
    left = set(segments)

    def walk(a, b):
        line = [a]
        while (min(a, b), max(a, b)) in left:
            left.remove((min(a, b), max(a, b)))
            line.append(b)
            if len(beside[b]) != 2:
                break
            a, b = b, next(n for n in beside[b] if n != a)
        return line

    ends = [n for n in sorted(beside) if len(beside[n]) != 2]
    lines = [walk(n, m) for n in ends for m in sorted(beside[n]) if (min(n, m), max(n, m)) in left]
    while left:                 # the ones that go round
        lines.append(walk(*min(left)))
    return lines


def middle(nodes, rings, border):
    """The point inside the area that is farthest from its border, roughly."""
    pts = [nodes[i] for ring in rings for i in ring]
    x0, x1 = min(p[0] for p in pts), max(p[0] for p in pts)
    y0, y1 = min(p[1] for p in pts), max(p[1] for p in pts)
    marks = []                  # points along the border
    for a, b in border:
        a, b = nodes[a], nodes[b]
        n = max(1, int(math.dist(a, b) // 50))
        marks += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
    shapes = [[nodes[i] for i in ring] for ring in rings]
    best = (-1, pts[0])
    for i in range(30):
        for j in range(30):
            p = x0 + (i + 0.5) * (x1 - x0) / 30, y0 + (j + 0.5) * (y1 - y0) / 30
            if sum(in_ring(*p, shape) for shape in shapes) % 2:
                best = max(best, (min(math.dist(p, m) for m in marks), p))
    return best[1]


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    nodes, pieces = areas()
    beside = edges(pieces)

    groups = defaultdict(list)      # (admin_level, names on both sides) -> segments
    borders = defaultdict(list)     # (admin_level, name) -> all of its border
    for segment, here in beside.items():
        for level, _, _ in reversed(LEVELS):
            names = {pieces[i][0][level] for i in here}
            if len(names) > 1:
                top = level, tuple(sorted(n or "" for n in names))
                for name in names - {None}:
                    borders[level, name].append(segment)
        if any(len({pieces[i][0][level] for i in here}) > 1 for level, _, _ in LEVELS):
            groups[top].append(segment)

    for prefix, uri in (("", "http://www.topografix.com/GPX/1/1"), ("josm", JOSM + "gpx-extensions-1.1"),
                        ("gpxd", JOSM + "gpx-drawing-extensions-1.0")):
        ET.register_namespace(prefix, uri)
    gpx, josm, gpxd = ("{http://www.topografix.com/GPX/1/1}", "{" + JOSM + "gpx-extensions-1.1}",
                       "{" + JOSM + "gpx-drawing-extensions-1.0}")
    root = ET.Element(gpx + "gpx", version="1.1", creator="boundaries_to_gpx.py")

    def point(parent, tag, x, y):
        lon, lat = lonlat(x, y)
        return ET.SubElement(parent, gpx + tag, lat=f"{lat:.9f}", lon=f"{lon:.9f}")

    counts = Counter()
    for level, name in sorted(borders):
        rings = [r for names, rr in pieces if names[level] == name for r in rr]
        label = point(root, "wpt", *middle(nodes, rings, borders[level, name]))
        ET.SubElement(label, gpx + "name").text = f"{name} ({level})"
        counts[level] += 1
    colours = {level: colour for level, colour, _ in LEVELS}
    for (level, names), segments in sorted(groups.items(), reverse=True):       # the highest on top
        track = ET.SubElement(root, gpx + "trk")
        ET.SubElement(track, gpx + "name").text = f"{level}: " + " | ".join(n or "-" for n in names)
        ET.SubElement(ET.SubElement(track, gpx + "extensions"), gpxd + "color").text = colours[level]
        for line in chains(segments):
            part = ET.SubElement(track, gpx + "trkseg")
            for i in line:
                point(part, "trkpt", *nodes[i])
    settings = ET.SubElement(ET.SubElement(root, gpx + "extensions"), josm + "preferences")
    ET.SubElement(settings, josm + "entry", key="lines.width", value=str(WIDTH))
    ET.indent(root)
    ET.ElementTree(root).write(HERE / "boundaries.gpx", encoding="utf-8", xml_declaration=True)
    print("boundaries.gpx: " + ", ".join(f"{n} of admin_level {level}" for level, n in sorted(counts.items())))


if __name__ == "__main__":
    main()
