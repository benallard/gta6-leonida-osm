#!/usr/bin/env python3
"""Convert landmarks.json (GTADB landmarks, cf. gtadb.org/map/index.js
parseLandmark) to a JOSM-importable .osm file.

Coordinates are the game's Cartesian plane, projected the same way as
leonida.osm / trace_coast.py: unit-sphere Web Mercator, R = 6378137.
Output is a new data layer: open in JOSM, then merge/copy into the main
layer (upload='false' is already set).

Field layout (from parseLandmark):
    item[0] ig_address        "Name, Street, District, City"
    item[1] ig_coordinates    [x, y] (game plane)
    item[2] ig_photo_size     [w, h] or []
    item[3] rl_address        real-world "Name, street, city" ("" = unknown)
    item[4] rl_coordinates    [lat, lon] or []
    item[5] rl_photo_size     [w, h] or []
    item[6] tags              classes (landmarkTypes), L<n> links,
                              #special markers, //internal notes, unconfirmed
    item[7] color             6-hex marker color
    item[8] edited            [ig_ts, rl_ts, photo_ts] (epoch seconds)

Usage: python3 landmarks_to_osm.py [landmarks.json] [landmarks.osm]
"""

import json
import math
import sys
from datetime import datetime, timezone

R = 6378137.0

LANDMARK_TYPES = {
    "agriculture", "construction", "government", "hotel", "industrial",
    "landmark", "leisure", "mixed", "natural", "office", "other", "public",
    "residential", "restaurant", "retail", "transportation", "utilities",
}


def to_lonlat(x, y):
    return (math.degrees(x / R),
            math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2))


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace("'", "&apos;")
            .replace('"', "&quot;"))


def iso(ts):
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")
    except (ValueError, OSError):
        return str(ts)


def split_tags(tags):
    """Classify GTADB tags per the map's conventions."""
    classes, links, special, notes = [], [], [], []
    for t in tags:
        if t.startswith("//"):
            notes.append(t[2:])
        elif t.startswith("#"):
            special.append(t[1:])
        elif t.lower().startswith("l") and t[1:].isdigit():
            links.append("L" + t[1:])
        else:
            classes.append(t)
    return classes, links, special, notes


def split_address(addr):
    """First comma segment is the name, the rest is the address."""
    parts = addr.split(", ")
    if len(parts) < 2:
        return parts[0] if parts else "", ""
    return parts[0], ", ".join(parts[1:])


def node_tags(key, item):
    ig_address = item[0]
    ig_name = ig_address.split(", ")[0]
    rl_address = item[3].rstrip("?")
    rl_name, rl_addr = split_address(rl_address)
    classes, links, special, notes = split_tags(item[6])

    tags = []
    if ig_name not in ("", "?"):
        tags.append(("name", ig_name))
    if len(ig_address.split(", ")) > 1:
        tags.append(("gta:ig_address", ig_address))
    if item[1]:
        tags.append(("gta:ig_x", f"{item[1][0]:.3f}"))
        tags.append(("gta:ig_y", f"{item[1][1]:.3f}"))
    if item[2]:
        tags.append(("gta:ig_photo", f"yes ({item[2][0]}x{item[2][1]})"))
    else:
        tags.append(("gta:ig_photo", "no"))
    if rl_name:
        tags.append(("gta:rl_name", rl_name))
    if rl_addr:
        tags.append(("gta:rl_address", rl_addr))
    if item[4]:
        tags.append(("gta:rl_lat", f"{item[4][0]:.7f}"))
        tags.append(("gta:rl_lon", f"{item[4][1]:.7f}"))
    if item[5]:
        tags.append(("gta:rl_photo", f"yes ({item[5][0]}x{item[5][1]})"))
    else:
        tags.append(("gta:rl_photo", "no"))
    if ig_address == "" or rl_address == "" or rl_address == "?":
        tags.append(("gta:rl_status", "unknown"))
    elif "unconfirmed" in item[6]:
        tags.append(("gta:rl_status", "unconfirmed"))
    else:
        tags.append(("gta:rl_status", "confirmed"))
    if classes:
        tags.append(("gta:type", ";".join(classes)))
    if special:
        tags.append(("gta:special", ";".join(special)))
    if notes:
        tags.append(("gta:note", ";".join(notes)))
    if links:
        tags.append(("gta:linked", ";".join(links)))
    if item[7]:
        tags.append(("gta:color", "#" + item[7]))
    tags.append(("gtadb_id", key))
    if item[8]:
        parts = [iso(ts) for ts in item[8] if ts]
        if parts:
            tags.append(("gta:edited", ";".join(parts)))
    return tags


def main():
    src = sys.argv[1] if len(sys.argv) > 1 else "landmarks.json"
    dst = sys.argv[2] if len(sys.argv) > 2 else "landmarks.osm"

    with open(src, encoding="utf-8") as f:
        landmarks = json.load(f)

    lines = ["<?xml version='1.0' encoding='UTF-8'?>",
             "<osm version='0.6' upload='false' generator='landmarks_to_osm.py'>"]
    nid, count, skipped = -1, 0, 0
    for key in sorted(landmarks, key=lambda k: int(k[1:])):
        item = landmarks[key]
        if not item[1]:
            skipped += 1
            print(f"skip {key} ({item[0]}): no IG coordinates", file=sys.stderr)
            continue
        lon, lat = to_lonlat(*item[1])
        lines.append(f"  <node id='{nid}' action='modify' visible='true' "
                     f"lat='{lat:.7f}' lon='{lon:.7f}'>")
        for k, v in node_tags(key, item):
            lines.append(f"    <tag k='{esc(k)}' v='{esc(v)}' />")
        lines.append("  </node>")
        nid -= 1
        count += 1

    lines.append("</osm>")
    with open(dst, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {dst}: {count} nodes "
          f"({skipped} skipped for missing IG coordinates)")


if __name__ == "__main__":
    main()
