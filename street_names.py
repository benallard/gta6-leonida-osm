#!/usr/bin/env python3
"""
street_names.py - write GTADB's street names and route numbers onto the streets in leonida.osm.

    python3 street_names.py --list                       # the sections, and what is left to do there
    python3 street_names.py --area "Washington Beach" --dry-run
    python3 street_names.py --area "Washington Beach"    # repeatable; --all for the whole map
    python3 street_names.py --missing --area "Washington Beach"    # streets you don't have, see below

SAVE AND CLOSE leonida.osm IN JOSM FIRST, and open it again afterwards: JOSM doesn't notice that
the file has changed, and its next save would throw the names away.

It walks along each street without a name and looks which of GTADB's streets lies underneath:
  - one name all along: the street gets it. Route numbers (US-82) become ref + network.
  - the name changes on the way: the street is split there, at one of its own nodes.
  - not clear: nothing is changed, and it goes to street_names_todo.osm. Open that next to
    leonida.osm in JOSM: each node in it says what is wrong with the street it lies on. Don't merge it.
Names, numbers, classes and positions you set yourself are never changed. Ramps (*_link) are left out.
A street that crosses the border of a section is done as a whole.

--missing is for the streets that aren't drawn yet. It only reads leonida.osm, and writes them to a
layer of their own, streets_washington_beach.osm. Open that next to leonida.osm in JOSM, delete or
fix what is wrong, then merge it (Ctrl+M) into leonida.osm yourself. Their ends aren't connected to
your streets yet: the validator shows them. The highway class is a guess from GTADB's, check it.
What runs along one of yours, within 15 m, counts as drawn. Boat lanes, bike lanes, rails, runways
and taxiways are left out, and so are the aisles of car parks (--car-parks adds those).

leonida.before-names.osm is the file as it was before the last run. Data: routes.json and
geocoding.json of https://github.com/rolux/gtageolib (CC BY 4.0), downloaded if they aren't there.
"""
import argparse
import json
import math
import os
import re
import shutil
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
URL = "https://raw.githubusercontent.com/rolux/gtageolib/HEAD/data/"
R = 6378137.0

STEP = 5                    # look every 5 m
REACH = 15                  # their street is at most this far from mine ...
ANGLE = math.radians(25)    # ... and runs in the same direction
SWITCH = 40                 # how reluctant to change to another street (against roads passing close by)
SHORT = 40                  # a stretch shorter than this (m) doesn't count
SPLIT = 30                  # split at a node at most this far (m) from where the name changes
CLEAR = 0.85                # one name has to cover this much of the street
CELL = 50

NOT_STREETS = {"train_track", "bike_lane"}
# GTADB abbreviates; OSM names are written out (https://wiki.openstreetmap.org/wiki/Names#Abbreviations)
ABBREV = [(re.compile(rf"\b{a}\.?(?=\s|$)"), full) for a, full in [
    ("Blvd", "Boulevard"), ("Avd", "Avenue"), ("Ave", "Avenue"), ("Dr", "Drive"),
    ("St", "Street"), ("Rd", "Road"), ("Hwy", "Highway"),
    ("Pkwy", "Parkway"), ("Ln", "Lane"), ("Ct", "Court"), ("Pl", "Place"),
    ("Cir", "Circle"), ("Ter", "Terrace"), ("Trl", "Trail"),
    ("Cswy", "Causeway"), ("Brg", "Bridge"), ("Ext", "Extension"),
]] + [(re.compile(rf"^{a}(?=\s)"), full) for a, full in [     # only in front: SW 4th St
    ("NE", "Northeast"), ("NW", "Northwest"), ("SE", "Southeast"), ("SW", "Southwest"),
]]


def expand(name):
    """Blvd. Palm Drive -> Boulevard Palm Drive. Route numbers (US-82) are left alone."""
    if ROUTE.match(name):
        return name
    for pattern, full in ABBREV:
        name = pattern.sub(full, name)
    return name


# --missing: these are no streets to draw either
NOT_DRAWN = NOT_STREETS | {"unnamed_13"}
NOT_DRAWN_FLAGS = ("PNF_WaterNode", "PNF_GpsOnly", "PNF_AirportRunway", "PNF_AirportTaxi", "PNF_UndergroundCarPark")
HIGHWAY = {                 # their class -> what I mostly made of it so far
    "highway": {"highway": "motorway"}, "expressway": {"highway": "trunk"}, "a": {"highway": "tertiary"},
    "b": {"highway": "unclassified"}, "c": {"highway": "unclassified"}, "offroad": {"highway": "track"},
    "alleyway": {"highway": "service", "service": "alley"},
    "car_park": {"highway": "service", "service": "parking_aisle"},
}                           # anything else: service
STUB = 15                   # a loose end shorter than this (m) isn't a missing street
# --missing: these ids only have to be unique within the layer, JOSM gives them new ones when it merges
NEW_WAY, NEW_NODE = -4_000_000_000, -5_000_000_000
ROUTE = re.compile(r"(I|US|SR|CR)[- ](\d+[A-Z]?)$")
NETWORK = {"I": "US:I", "US": "US:US", "SR": "US:FL"}       # for CR the county is missing
BIG = {"motorway", "trunk", "primary", "secondary"}        # only these can be an interstate
LEVELS = ("sublocality_level_1", "administrative_area_level_3", "locality", "administrative_area_level_2")


def merc(lon, lat):
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def lonlat(x, y):
    return math.degrees(x / R), math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)


def load(name):
    path = HERE / name
    if not path.exists():
        print(f"Downloading {name} ...")
        try:
            path.write_bytes(urllib.request.urlopen(URL + name, timeout=60).read())
        except OSError as e:
            sys.exit(f"Download failed ({e}).\nFetch {URL + name}\nyourself and save it as {path}")
    return json.loads(path.read_text(encoding="utf-8"))


# ---- sections -------------------------------------------------------------------------------

def in_ring(x, y, ring):
    inside, b = False, ring[-1]
    for a in ring:
        if (a[1] > y) != (b[1] > y) and x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
        b = a
    return inside


class Sections:
    def __init__(self):
        d = load("geocoding.json")
        self.pieces, self.cache = [], {}
        for piece in d["pieces"]:
            names = {f: d["strings"][v] for f, v in zip(d["fields"], piece["properties"]) if v is not None}
            for poly in piece["polygons"]:
                rings = [[d["nodes"][i] for i in ring] for ring in poly]
                xs, ys = [p[0] for p in rings[0]], [p[1] for p in rings[0]]
                self.pieces.append((min(xs), max(xs), min(ys), max(ys), rings, names))

    def at(self, x, y):
        """All the names of the place, from country down to postal code."""
        key = round(x), round(y)
        if key not in self.cache:
            self.cache[key] = next(
                (names for x0, x1, y0, y1, rings, names in self.pieces
                 if x0 <= x <= x1 and y0 <= y <= y1 and in_ring(x, y, rings[0])
                 and not any(in_ring(x, y, hole) for hole in rings[1:])), {})
        return self.cache[key]

    def section(self, x, y):
        """The smallest named district."""
        names = self.at(x, y)
        return next((names[level] for level in LEVELS if level in names), "(outside)")

    def known(self):
        return {name.lower(): name for piece in self.pieces for name in piece[5].values()}


# ---- their streets --------------------------------------------------------------------------

def their_lines():
    d = load("routes.json")
    nodes = d["roads"]["nodes"]
    for way in d["roads"]["ways"]:
        if d["classes"][way[1]] not in NOT_STREETS:
            yield [nodes[i][:2] for i in way[0]], expand(d["names"][way[2]])


class Streets:
    def __init__(self, lines):
        """lines: (points, name) of each street."""
        self.grid = defaultdict(list)
        for pts, name in lines:
            for a, b in zip(pts, pts[1:]):
                if a == b:
                    continue
                for cx in range(int(min(a[0], b[0]) // CELL), int(max(a[0], b[0]) // CELL) + 1):
                    for cy in range(int(min(a[1], b[1]) // CELL), int(max(a[1], b[1]) // CELL) + 1):
                        self.grid[cx, cy].append((a, b, name))

    def near(self, x, y, heading):
        """{name: distance}; the name is "" for a street without one."""
        out, cx, cy = {}, int(x // CELL), int(y // CELL)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for a, b, name in self.grid.get((cx + i, cy + j), ()):
                    dx, dy = b[0] - a[0], b[1] - a[1]
                    if abs((math.atan2(dy, dx) - heading + math.pi / 2) % math.pi - math.pi / 2) > ANGLE:
                        continue
                    t = max(0, min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / (dx * dx + dy * dy)))
                    dist = math.hypot(x - a[0] - t * dx, y - a[1] - t * dy)
                    if dist <= REACH and dist < out.get(name, REACH + 1):
                        out[name] = dist
        return out


def samples(pts):
    """[(metres from the start, x, y, heading)] every STEP metres."""
    length = sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    count = max(1, round(length / STEP))
    marks, out, pos = [(i + 0.5) * length / count for i in range(count)], [], 0
    for a, b in zip(pts, pts[1:]):
        d = math.dist(a, b)
        while d and len(out) < count and marks[len(out)] <= pos + d:
            t = (marks[len(out)] - pos) / d
            out.append((marks[len(out)], a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]),
                        math.atan2(b[1] - a[1], b[0] - a[0])))
        pos += d
    return out, length


def follow(marks, streets, has_ref, big):
    """The street underneath each mark: a name, "" (theirs has no name) or None (nothing there).

    The cheapest path: every mark costs the distance to the street, every change costs SWITCH."""
    best, back = {None: 0.0}, []
    for _, x, y, heading in marks:
        cost = {None: REACH + 1.0}
        for name, dist in streets.near(x, y, heading).items():
            if name.startswith("I-") and not big:
                continue                # an interstate next to it, or above it
            if has_ref and ROUTE.match(name):
                name = "#"              # the number is there already, whichever one it is
            cost[name] = min(dist, cost.get(name, REACH + 1.0))
        cheapest = min(best, key=best.get)
        new, came = {}, {}
        for name, c in cost.items():
            stay = best.get(name, math.inf)
            change = best[cheapest] + SWITCH
            came[name] = name if stay <= change else cheapest
            new[name] = min(stay, change) + c
        back.append(came)
        best = new
    name, out = min(best, key=best.get), []
    for came in reversed(back):
        out.append(name)
        name = came[name]
    return out[::-1]


def stretches(marks, names, length):
    """[[name, from, to]] in metres, the short ones given to their longer neighbour."""
    runs = []
    for i, name in enumerate(names):
        start = (marks[i - 1][0] + marks[i][0]) / 2 if i else 0
        if runs and runs[-1][0] == name:
            continue
        if runs:
            runs[-1][2] = start
        runs.append([name, start, length])
    while len(runs) > 1:
        i = min(range(len(runs)), key=lambda i: runs[i][2] - runs[i][1])
        if runs[i][2] - runs[i][1] >= SHORT:
            break
        beside = [j for j in (i - 1, i + 1) if 0 <= j < len(runs)]
        j = max(beside, key=lambda j: runs[j][2] - runs[j][1])
        runs[j][1], runs[j][2] = min(runs[i][1], runs[j][1]), max(runs[i][2], runs[j][2])
        del runs[i]
        merged = [runs[0]]
        for run in runs[1:]:
            if run[0] == merged[-1][0]:
                merged[-1][2] = run[2]
            else:
                merged.append(run)
        runs = merged
    return runs


# ---- leonida.osm ----------------------------------------------------------------------------

class Way:
    def __init__(self, el, coords):
        self.id = el.get("id")
        self.refs = [n.get("ref") for n in el.findall("nd")]
        self.tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
        self.pts = [coords[r] for r in self.refs if r in coords]
        self.complete = len(self.pts) == len(self.refs) > 1


def read(path):
    """The streets, how many streets use each node, the ways that are in a relation, the lowest id."""
    root = ET.parse(path).getroot()
    coords = {n.get("id"): merc(float(n.get("lon")), float(n.get("lat")))
              for n in root.iter("node") if n.get("lat")}
    ways = [Way(el, coords) for el in root.iter("way") if el.get("action") != "delete"]
    ways = [w for w in ways if "highway" in w.tags]
    used = Counter(r for w in ways for r in set(w.refs))
    related = {m.get("ref") for rel in root.iter("relation") if rel.get("action") != "delete"
               for m in rel.findall("member") if m.get("type") == "way"}
    lowest = min([0] + [int(el.get("id")) for el in root if el.get("id")])
    return ways, used, related, lowest


def to_do(way):
    t = way.tags
    return (way.complete and "name" not in t and t.get("noname") != "yes" and t.get("area") != "yes"
            and not t["highway"].endswith("_link") and t.get("link") != "yes")


def new_tags(way, name):
    """The tags this name adds; nothing that is there already is changed."""
    route = ROUTE.match(name)
    if name in ("", "#"):
        return {}
    if not route:
        return {"name": name}
    if "ref" in way.tags:
        return {}
    tags = {"ref": route[2]}
    if route[1] in NETWORK and "network" not in way.tags:
        tags["network"] = NETWORK[route[1]]
    return tags


def split_nodes(way, runs, used):
    """Index of the node for each change of name, or None if there is no good one."""
    along = [0.0]
    for a, b in zip(way.pts, way.pts[1:]):
        along.append(along[-1] + math.dist(a, b))
    out, last = [], 0
    for run in runs[1:]:
        near = [i for i in range(last + 1, len(along) - 1) if abs(along[i] - run[1]) <= SPLIT]
        if not near:
            return None
        # a junction if there is one
        last = min(near, key=lambda i: (used[way.refs[i]] < 2, abs(along[i] - run[1])))
        out.append(last)
    return out


def decide(way, streets, used, related):
    """("name", tags), ("split", nodes, [tags, ...]), ("todo", why) or ("nothing", why)."""
    marks, length = samples(way.pts)
    if not marks:
        return "nothing", "not in GTADB"
    names = follow(marks, streets, "ref" in way.tags, way.tags["highway"] in BIG)
    runs = stretches(marks, names, length)
    share = Counter()
    for name, start, end in runs:
        share[name] += (end - start) / length
    real = [n for n in share if n not in (None, "", "#")]
    if not real:
        if share["#"] >= 0.5:
            return "nothing", "has its number, theirs has no name"
        return "nothing", "theirs has no name" if share[""] >= share[None] else "not in GTADB"

    if sum(share[n] for n in real) < 1 - CLEAR and share["#"] == 0:
        return "nothing", "theirs has no name"      # just the end of it, at a junction

    top = max(real, key=share.get)
    if share[top] >= CLEAR:
        tags = new_tags(way, top)
        return ("name", tags) if tags else ("nothing", "has its number, theirs has no name")

    text = ", ".join(f"{ {None: 'not in GTADB', '': 'no name', '#': 'just the number'}.get(n, n)}"
                     f" {e - s:.0f} m" for n, s, e in runs)
    if None in share or "" in share:
        return "todo", "Name for a part only: " + text
    if way.refs[0] == way.refs[-1]:
        return "todo", "Closed way with several names: " + text
    if way.id in related:
        return "todo", "Several names, but it is in a relation, split it by hand: " + text
    nodes = split_nodes(way, runs, used)
    if nodes is None:
        return "todo", "Several names, but no node where they change: " + text
    return "split", nodes, [new_tags(way, r[0]) for r in runs]


# ---- writing: only the lines of the streets that change, so git shows a small diff -------------

def attr(s):
    return escape(s, {"'": "&apos;", '"': "&quot;"})


def tag_lines(tags):
    return "".join(f"    <tag k='{attr(k)}' v='{attr(v)}' />\n" for k, v in tags.items())


def rewrite(text, changes, next_id):
    """changes: {way id: decision}. Returns the new text; it must find every one of them."""
    done = set()

    def one(m):
        nonlocal next_id
        change = changes.get(m["id"])
        if not change:
            return m[0]
        done.add(m["id"])
        head = m["head"]
        if "action=" not in head:
            head = head.replace(">", " action='modify'>")
        nds = re.findall(r"^ *<nd [^>]*/>\n", m["body"], re.M)
        rest = re.sub(r"^ *<nd [^>]*/>\n", "", m["body"], flags=re.M)
        if change[0] == "name":
            return head + "".join(nds) + rest + tag_lines(change[1]) + m["end"]
        _, nodes, tags = change
        cuts = [0, *nodes, len(nds) - 1]
        parts = [nds[a:b + 1] for a, b in zip(cuts, cuts[1:])]
        keeps = max(range(len(parts)), key=lambda i: len(parts[i]))      # this one stays the old way
        out = []
        for i, part in enumerate(parts):
            part_head = head
            if i != keeps:
                part_head = f"  <way id='{next_id}' action='modify' visible='true'>\n"
                next_id -= 1
            out.append(part_head + "".join(part) + rest + tag_lines(tags[i]) + m["end"])
        return "".join(out)

    text = re.sub(r"""(?P<head>^ *<way id=['"](?P<id>-?\d+)['"][^>]*[^/>]>\n)(?P<body>.*?)(?P<end>^ *</way>\n)""",
                  one, text, flags=re.M | re.S)
    if done != set(changes):
        sys.exit(f"Can't find {len(set(changes) - done)} ways in the file, nothing written. Save it in JOSM and try again.")
    return text


def write_todo(path, todo):
    root = ET.Element("osm", version="0.6", upload="false", generator="street_names.py")
    for i, (way, why) in enumerate(todo):
        marks, _ = samples(way.pts)
        _, x, y, _ = marks[len(marks) // 2]
        lon, lat = lonlat(x, y)
        node = ET.SubElement(root, "node", id=str(-1 - i), action="modify", visible="true",
                             lat=f"{lat:.11f}", lon=f"{lon:.11f}")
        ET.SubElement(node, "tag", k="name", v=why)
        ET.SubElement(node, "tag", k="fixme", v=why)
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


# ---- the streets that aren't in leonida.osm yet -------------------------------------------------

def street_tags(cls, name, flags):
    """flags: the ones that all the nodes of the way have."""
    tags = dict(HIGHWAY.get(cls, {"highway": "service"}))
    if "PNF_IsRaceTrack" in flags:
        tags = {"highway": "raceway"}
    elif "PNF_HighwaySlipRoad" in flags and cls not in ("highway", "expressway"):
        tags = {"highway": "motorway_link"}
    if not (name.startswith("I-") and tags["highway"] not in BIG):
        route = ROUTE.match(name)
        if not route:
            tags.update({"name": name} if name else {})
        else:
            tags["ref"] = route[2]
            if route[1] in NETWORK:
                tags["network"] = NETWORK[route[1]]
    if "PNF_InTunnel" in flags:
        tags["tunnel"] = "yes"
    elif "PNF_Elevated" in flags:
        tags["bridge"] = "yes"
    return tags


def join(pieces):
    """Joins the pieces [id, node numbers, tags] that go on in each other with the same tags."""
    ends = defaultdict(set)         # (node, tags) -> pieces that start or end there
    alive = dict(enumerate(pieces))

    def key(node, tags):
        return node, tuple(sorted(tags.items()))

    for k, (_, line, tags) in alive.items():
        ends[key(line[0], tags)].add(k)
        ends[key(line[-1], tags)].add(k)
    loops = {k for k, (_, line, _) in alive.items() if line[0] == line[-1]}
    for (node, _), here in ends.items():
        if len(here) != 2 or here & loops:
            continue
        a, b = sorted(here)
        (id_a, line_a, tags), (id_b, line_b, _) = alive[a], alive[b]
        if tags.get("oneway") == "yes":
            if line_a[-1] != node:
                a, b, line_a, line_b = b, a, line_b, line_a
            if line_a[-1] != node or line_b[0] != node:
                continue            # they meet head-on
        else:
            line_a = line_a if line_a[-1] == node else line_a[::-1]
            line_b = line_b if line_b[0] == node else line_b[::-1]
        line = line_a + line_b[1:]
        alive[a] = [max(id_a, id_b), line, tags]
        del alive[b]
        far = ends[key(line[-1], tags)]
        far.discard(b)
        far.add(a)
        if line[0] == line[-1]:
            loops.add(a)
    return list(alive.values())


def missing_streets(ways, car_parks):
    """[id, node numbers, tags] of each street of theirs that I don't have, and their nodes."""
    d = load("routes.json")
    nodes, both_ways = d["roads"]["nodes"], set(d["roads"]["gps_both_ways"])
    mine = Streets((w.pts, "") for w in ways if w.complete)
    bits = {f: 1 << i for i, f in enumerate(d["node_flags"])}
    skip = NOT_DRAWN if car_parks else NOT_DRAWN | {"car_park"}

    segments = {}                   # (node, node) -> [id, forward, backward, tags]; each one only once
    number = 0
    for w, (line, cls, name, _, forward, backward, *_) in enumerate(d["roads"]["ways"]):
        first, number = number, number + len(line)
        common = ~0
        for i in line:
            common &= nodes[i][3]
        flags = {f for f, bit in bits.items() if common & bit}
        if d["classes"][cls] in skip or flags & set(NOT_DRAWN_FLAGS):
            continue
        if w in both_ways:
            forward = backward = 1
        tags = street_tags(d["classes"][cls], expand(d["names"][name]), flags)
        for k, (a, b) in enumerate(zip(line, line[1:])):
            pts = [nodes[a][:2], nodes[b][:2]]
            if pts[0] == pts[1]:
                continue
            marks, _ = samples(pts)
            if 2 * sum(bool(mine.near(x, y, heading)) for _, x, y, heading in marks) >= len(marks):
                continue
            there = segments.get((a, b)) or segments.get((b, a))
            if there:               # the other direction of the same street
                same = (a, b) in segments
                there[1] |= bool(forward if same else backward)
                there[2] |= bool(backward if same else forward)
            else:
                segments[a, b] = [NEW_WAY - first - k, bool(forward), bool(backward), tags]

    pieces = []
    for (a, b), (number, forward, backward, tags) in segments.items():
        if forward != backward:
            tags = {**tags, "oneway": "yes"}
        pieces.append([number, [a, b] if forward or not backward else [b, a], {**tags, "source": "GTADB"}])
    streets = join(pieces)
    uses = Counter(i for _, line, _ in streets for i in set(line))
    return [s for s in streets if sum(math.dist(nodes[a][:2], nodes[b][:2]) for a, b in zip(s[1], s[1][1:])) >= STUB
            or uses[s[1][0]] > 1 and uses[s[1][-1]] > 1], nodes


def write_missing(path, streets, nodes):
    root = ET.Element("osm", version="0.6", upload="false", generator="street_names.py")
    for i in dict.fromkeys(i for _, line, _ in streets for i in line):
        lon, lat = lonlat(*nodes[i][:2])
        ET.SubElement(root, "node", id=str(NEW_NODE - i), action="modify", visible="true",
                      lat=f"{lat:.11f}", lon=f"{lon:.11f}")
    for number, line, tags in streets:
        way = ET.SubElement(root, "way", id=str(number), action="modify", visible="true")
        for i in line:
            ET.SubElement(way, "nd", ref=str(NEW_NODE - i))
        for k, v in tags.items():
            ET.SubElement(way, "tag", k=k, v=v)
    ET.indent(root)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def missing(args, sections, wanted, ways):
    """--missing: never writes leonida.osm."""
    name = re.sub(r"\W+", "_", "_".join(args.area or ["all"]).lower())
    output = HERE / f"streets_{name}.osm"
    if not (args.list or args.dry_run) and output.exists():
        sys.exit(f"{output.name} is there already, maybe with your corrections. Merge it or delete it first.")
    streets, nodes = missing_streets(ways, args.car_parks)
    chosen, table = [], defaultdict(lambda: [0, 0.0])
    for street in streets:
        marks, length = samples([nodes[i][:2] for i in street[1]])
        x, y = marks[len(marks) // 2][1:3]      # it belongs to one section only: the one of its middle
        if wanted and not wanted & {n.lower() for n in sections.at(x, y).values()}:
            continue
        chosen.append(street)
        row = table[sections.section(x, y) if args.list else street[2]["highway"]]
        row[0] += 1
        row[1] += length / 1000
    if not chosen:
        print("Nothing missing here.")
        return
    print(f"{'section' if args.list else 'highway':34}{'missing':>8}{'km':>8}")
    for key, (count, km) in sorted(table.items()):
        print(f"{key:34}{count:8}{km:8.1f}")
    if args.list:
        return
    if args.dry_run:
        print("\nDry run, nothing written.")
        return
    write_missing(output, chosen, nodes)
    print(f"\n{output.name}: {len(chosen)} streets to review in JOSM. {args.osm.name} is unchanged.")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="GTADB street names -> leonida.osm")
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--area", action="append", metavar="NAME",
                      help="section, city, county or postal code; repeatable")
    what.add_argument("--all", action="store_true", help="the whole map")
    what.add_argument("--list", action="store_true", help="list the sections and stop")
    ap.add_argument("--missing", action="store_true",
                    help="the streets you don't have, as a layer of their own: streets_<area>.osm")
    ap.add_argument("--car-parks", action="store_true", help="with --missing: also the aisles of car parks")
    ap.add_argument("--dry-run", action="store_true", help="only say what would happen")
    ap.add_argument("--osm", type=Path, default=HERE / "leonida.osm")
    args = ap.parse_args()
    if args.car_parks and not args.missing:
        ap.error("--car-parks only works with --missing")

    before = args.osm.stat().st_mtime_ns
    sections = Sections()
    wanted = {a.lower() for a in args.area or ()}
    unknown = wanted - set(sections.known())
    if unknown:
        sys.exit(f"No such place: {', '.join(sorted(unknown))}. See --list.")

    ways, used, related, lowest = read(args.osm)
    if args.missing:
        missing(args, sections, wanted, ways)
        return
    streets = Streets(their_lines())
    results = []
    for way in filter(to_do, ways):
        if wanted and not any(wanted & {n.lower() for n in sections.at(x, y).values()}
                              for _, x, y, _ in samples(way.pts)[0]):
            continue
        results.append((way, decide(way, streets, used, related)))

    if args.list:
        table = defaultdict(Counter)
        for way, result in results:
            marks, _ = samples(way.pts)
            if marks:
                table[sections.section(*marks[len(marks) // 2][1:3])][result[0]] += 1
        print(f"{'section':34}{'name':>6}{'split':>7}{'by hand':>9}")
        for name, c in sorted(table.items()):
            if c["name"] or c["split"] or c["todo"]:
                print(f"{name:34}{c['name']:6}{c['split']:7}{c['todo']:9}")
        return

    count = Counter(r[0] for _, r in results)
    for way, result in results:
        if result[0] == "name":
            print(f"  {way.tags['highway']:14}{' '.join(result[1].values())}")
        elif result[0] == "split":
            print(f"  {way.tags['highway']:14}split: " + " | ".join(
                " ".join(t.values()) or "as it is" for t in result[2]))
    todo = [(w, r[1]) for w, r in results if r[0] == "todo"]
    for way, why in todo:
        print(f"  {way.tags['highway']:14}BY HAND: {why}")
    print(f"\n{count['name']} get a name or number, {count['split']} are split, {len(todo)} by hand, "
          f"{count['nothing']} stay without:")
    for why, n in Counter(r[1] for _, r in results if r[0] == "nothing").most_common():
        print(f"  {n:4}  {why}")

    if args.dry_run:
        print("\nDry run, nothing written.")
        return
    if todo:
        write_todo(HERE / "street_names_todo.osm", todo)
        print("\nstreet_names_todo.osm: the ones to do by hand. Look at it in JOSM, don't merge it.")
    changes = {w.id: r for w, r in results if r[0] in ("name", "split")}
    if not changes:
        print("\nNothing to write.")
        return
    with open(args.osm, encoding="utf-8", newline="") as f:
        text = f.read()
    windows = "\r\n" in text
    text = rewrite(text.replace("\r\n", "\n"), changes, lowest - 1)
    if windows:
        text = text.replace("\n", "\r\n")
    ET.fromstring(text.encode("utf-8"))             # still a proper file?
    if args.osm.stat().st_mtime_ns != before:
        sys.exit(f"{args.osm.name} was saved in the meantime, nothing written. Run this again.")
    backup = args.osm.with_name(args.osm.stem + ".before-names.osm")
    shutil.copy2(args.osm, backup)
    fresh = args.osm.with_name(args.osm.stem + ".new.osm")
    with open(fresh, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    os.replace(fresh, args.osm)
    print(f"\n{args.osm.name} written, the version before is {backup.name}.")


if __name__ == "__main__":
    main()
