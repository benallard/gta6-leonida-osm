#!/usr/bin/env python3
"""
buildings_to_osm.py - GTADB's building outlines, one section at a time, as an .osm layer to review.

    python3 buildings_to_osm.py --list                       # the sections, and how many are missing there
    python3 buildings_to_osm.py --area "Washington Beach"    # -> buildings_washington_beach.osm

1. Save leonida.osm in JOSM, then run this. It only reads leonida.osm.
2. Open the new file in JOSM next to leonida.osm, with the satellite tiles below.
3. Delete or fix what is wrong. Everything that is left is good.
4. With that layer active: Ctrl+M (Merge layer), into leonida.osm. Save. Next section.

Buildings you have already are left out; yours always win. All sizes are in it, also the tiny ones:
hiding those is a matter for the map style. A building belongs to the section its middle is in, so
it comes only once. But one you deleted comes back if you run the same section again.

Superfluous points on straight walls are removed (--tolerance, in metres), and so are courtyards
below 2 m2. Data: buildings.json and geocoding.json of https://github.com/rolux/gtageolib
(CC BY 4.0), downloaded if they aren't there. Needs street_names.py next to it.
"""
import argparse
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

from street_names import HERE, Sections, in_ring, load, lonlat, merc

CELL = 100
COVERED = 0.3           # mine covers this much of theirs: it's the same building
SMALLEST_HOLE = 2       # m2

# The ids come from the position in buildings.json, so two sections never use the same ones: JOSM
# would take them for the same object. The nodes have the lowest, see new ids in street_names.py.
WAY, RELATION, NODE = -1_000_000_000, -2_000_000_000, -3_000_000_000


def area(pts):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1]))) / 2


def off_line(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    d2 = dx * dx + dy * dy
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / d2)) if d2 else 0
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def thin(line, nodes, tolerance):
    """Douglas-Peucker on a list of node numbers; without the last one."""
    if len(line) < 3:
        return line[:1]
    a, b = nodes[line[0]], nodes[line[-1]]
    i = max(range(1, len(line) - 1), key=lambda i: off_line(nodes[line[i]], a, b))
    if off_line(nodes[line[i]], a, b) <= tolerance:
        return line[:1]
    return thin(line[:i + 1], nodes, tolerance) + thin(line[i:], nodes, tolerance)


def simplify(ring, nodes, shared, tolerance):
    """The ring without the points on straight walls. Points shared with a neighbour stay."""
    # start at a real corner: the point farthest from the middle
    mx, my = (sum(nodes[i][k] for i in ring) / len(ring) for k in (0, 1))
    s = max(range(len(ring)), key=lambda i: math.dist(nodes[ring[i]], (mx, my)))
    ring = ring[s:] + ring[:s]
    far = max(range(len(ring)), key=lambda i: math.dist(nodes[ring[i]], nodes[ring[0]]))
    stops = sorted({0, far} | {i for i, n in enumerate(ring) if n in shared}) + [len(ring)]
    closed = ring + ring[:1]
    out = []
    for a, b in zip(stops, stops[1:]):
        out += thin(closed[a:b + 1], nodes, tolerance)
    return out if len(out) >= 3 and area([nodes[i] for i in out]) > 0 else ring


class Mine:
    """The buildings in leonida.osm."""

    def __init__(self, path):
        root = ET.parse(path).getroot()
        alive = [el for el in root if el.get("action") != "delete"]
        coords = {n.get("id"): merc(float(n.get("lon")), float(n.get("lat")))
                  for n in alive if n.tag == "node" and n.get("lat")}
        ways = {w.get("id"): [n.get("ref") for n in w.findall("nd")] for w in alive if w.tag == "way"}
        lines = []
        for el in alive:
            if not any(t.get("k") == "building" and t.get("v") != "no" for t in el.findall("tag")):
                continue
            if el.tag == "way":
                lines.append(ways[el.get("id")])
            elif el.tag == "relation":
                lines += self.joined([ways[m.get("ref")] for m in el.findall("member")
                                      if m.get("ref") in ways and m.get("role") != "inner"])
        self.grid, self.count = defaultdict(list), 0
        for line in lines:
            ring = [coords[r] for r in line if r in coords]
            if len(ring) < 3:
                continue
            self.count += 1
            xs, ys = [p[0] for p in ring], [p[1] for p in ring]
            for cx in range(int(min(xs) // CELL), int(max(xs) // CELL) + 1):
                for cy in range(int(min(ys) // CELL), int(max(ys) // CELL) + 1):
                    self.grid[cx, cy].append(ring)

    @staticmethod
    def joined(parts):
        """Outer rings that are cut into several ways."""
        parts, rings = [list(p) for p in parts if len(p) > 1], []
        while parts:
            ring = parts.pop()
            while ring[0] != ring[-1]:
                for i, p in enumerate(parts):
                    if ring[-1] in (p[0], p[-1]):
                        ring += (p if p[0] == ring[-1] else p[::-1])[1:]
                        del parts[i]
                        break
                else:
                    break
            rings.append(ring)
        return rings

    def cover(self, rings):
        """How much of this building is covered by mine (0 to 1), and does it touch mine at all."""
        xs, ys = [p[0] for p in rings[0]], [p[1] for p in rings[0]]
        x0, y0, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
        near = {id(r): r for cx in range(int(x0 // CELL), int((x0 + w) // CELL) + 1)
                for cy in range(int(y0 // CELL), int((y0 + h) // CELL) + 1)
                for r in self.grid.get((cx, cy), ())}.values()
        if not near:
            return 0.0
        n = 15
        inside = hit = 0
        for i in range(n):
            for j in range(n):
                x, y = x0 + (i + 0.5) * w / n, y0 + (j + 0.5) * h / n
                if in_ring(x, y, rings[0]) and not any(in_ring(x, y, r) for r in rings[1:]):
                    inside += 1
                    hit += any(in_ring(x, y, r) for r in near)
        return hit / inside if inside else 0.0


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="GTADB buildings -> .osm layer for JOSM")
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--area", action="append", metavar="NAME",
                      help="section, city, county or postal code; repeatable")
    what.add_argument("--all", action="store_true", help="the whole map")
    what.add_argument("--list", action="store_true", help="list the sections and stop")
    ap.add_argument("-o", "--output", type=Path, help="default: buildings_<area>.osm")
    ap.add_argument("--osm", type=Path, default=HERE / "leonida.osm", help="what is mapped already")
    ap.add_argument("--tolerance", type=float, default=0.3, metavar="M",
                    help="a point less than this off the straight wall goes (default 0.3; 0 keeps all)")
    args = ap.parse_args()

    sections = Sections()
    wanted = {a.lower() for a in args.area or ()}
    unknown = wanted - set(sections.known())
    if unknown:
        sys.exit(f"No such place: {', '.join(sorted(unknown))}. See --list.")
    name = re.sub(r"\W+", "_", "_".join(args.area or ["all"]).lower())
    output = args.output or HERE / f"buildings_{name}.osm"
    if not args.list and output.exists():
        sys.exit(f"{output.name} is there already, maybe with your corrections. Merge it or delete it first.")

    data, mine = load("buildings.json"), Mine(args.osm)
    nodes = data["nodes"]
    uses = Counter(i for _, polygons in data["buildings"] for rings in polygons for r in rings for i in set(r))
    shared = {i for i, n in uses.items() if n > 1}

    # a building of several separate parts becomes several buildings
    number, todo, table = 0, [], defaultdict(Counter)
    for _, polygons in data["buildings"]:
        corners = [nodes[i] for rings in polygons for i in rings[0]]
        xs, ys = [p[0] for p in corners], [p[1] for p in corners]
        middle = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        here = not wanted or wanted & {n.lower() for n in sections.at(*middle).values()}
        for rings in polygons:
            first, number = number, number + len(rings)
            if not here:
                continue
            covered = mine.cover([[nodes[i] for i in r] for r in rings])
            table[sections.section(*middle) if args.list else ""][
                "have" if covered >= COVERED else "overlap" if covered else "new"] += 1
            if covered < COVERED:
                todo.append((first, rings))

    if args.list:
        print(f"{'section':34}{'missing':>8}{'mapped':>8}")
        for section, c in sorted(table.items()):
            print(f"{section:34}{c['new'] + c['overlap']:8}{c['have']:8}")
        return
    count = table[""]
    if not todo:
        print(f"Nothing missing here, {count['have']} are mapped already.")
        return

    ways, relations, used, before = [], [], {}, 0
    for first, rings in todo:
        before += sum(len(r) for r in rings)
        keep = [(k, simplify(r, nodes, shared, args.tolerance)) for k, r in enumerate(rings)
                if k == 0 or area([nodes[i] for i in r]) >= SMALLEST_HOLE]
        tags = {"building": "yes", "source": "GTADB"}
        for k, ring in keep:
            used.update(dict.fromkeys(ring))
            ways.append((WAY - first - k, ring, tags if len(keep) == 1 else {}))
        if len(keep) > 1:
            relations.append((RELATION - first, [WAY - first - k for k, _ in keep],
                              {"type": "multipolygon", **tags}))

    root = ET.Element("osm", version="0.6", upload="false", generator="buildings_to_osm.py")

    def element(kind, number, tags, children=(), **more):
        el = ET.SubElement(root, kind, id=str(number), action="modify", visible="true", **more)
        for child, attributes in children:
            ET.SubElement(el, child, attributes)
        for k, v in tags.items():
            ET.SubElement(el, "tag", k=k, v=v)

    for i in used:
        lon, lat = lonlat(*nodes[i])
        element("node", NODE - i, {}, lat=f"{lat:.11f}", lon=f"{lon:.11f}")
    for number, ring, tags in ways:
        element("way", number, tags, [("nd", {"ref": str(NODE - i)}) for i in ring + ring[:1]])
    for number, members, tags in relations:
        element("relation", number, tags, [("member", {"type": "way", "ref": str(m), "role": "inner" if k else "outer"})
                                           for k, m in enumerate(members)])
    ET.indent(root)
    ET.ElementTree(root).write(output, encoding="utf-8", xml_declaration=True)

    print(f"{output.name}: {len(todo)} buildings, {len(relations)} of them with a courtyard. "
          f"{count['have']} left out, you have those.")
    print(f"{len(used)} points instead of {before}.")
    if count["overlap"]:
        print(f"{count['overlap']} overlap one of yours a little: JOSM's validator shows them once merged.")


if __name__ == "__main__":
    main()
