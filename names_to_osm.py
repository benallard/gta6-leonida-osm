#!/usr/bin/env python3
"""
names_to_osm.py - GTADB's place names as two .osm layers for JOSM.

    python3 names_to_osm.py [place_labels.json]

place_labels.json is leonida/data/place_labels.json of https://github.com/rolux/gtadb.org
(CC BY 4.0); it is downloaded if it isn't there. Written:

  names.osm           towns, districts, bays, capes ...: points, merge them as they are
  names_to_paste.osm  rivers, lakes, islands, malls ...: the name belongs on the object itself.
                      Select the point, Ctrl+C, select the object, Ctrl+Shift+V (paste tags).
                      Don't merge this layer.

Names that leonida.osm already has are left out, so run it again whenever you like. Names that
look like one of yours but are spelled differently are listed.
"""
import argparse
import json
import math
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

from places_to_osm import HERE, lonlat, mapped

URL = "https://raw.githubusercontent.com/rolux/gtadb.org/HEAD/leonida/data/place_labels.json"

CITIES = {"Vice City", "Vice Beach"}
# other tags, or a better spot (the seas' own labels lie outside the poster)
SPECIAL = {"Mount Kalaga": ((-3429.7, 6367.6), {"natural": "peak", "ele": "402"}),
           "Gulf of Leonida": ((-8700, -2600), {"place": "sea"}),
           "Leonida Straits": ((-3600, -8150), {"natural": "strait"}),
           "Atlantic Ocean": ((1900, -5000), {"place": "ocean"}),
           "Vice City International Airport": (None, None)}
PLACE = {"ocean": "ocean", "county": "county", "municipality": "town", "locality": "village",
         "district": "suburb", "neighborhood": "neighbourhood", "area": "locality",
         "major natural": "locality", "natural": "locality"}
LAST_WORD = {"Bay": "bay", "Sound": "bay", "Cove": "bay", "Inlet": "bay", "Bight": "bay", "Basin": "bay",
             "Channel": "strait", "Pass": "strait", "Point": "cape"}


def tags_for(name, kind):
    """The tags of the point, or None if the name goes on an object."""
    if name in SPECIAL:
        return SPECIAL[name][1]
    if name in CITIES:
        return {"place": "city"}
    last = name.split()[-1]
    if kind == "property":
        return None
    if kind in ("water", "major water", "natural", "area", "locality") and last in LAST_WORD:
        return {"natural": LAST_WORD[last]}
    if kind in ("water", "major water") or last in ("Island", "Isle", "Key"):
        return None
    if last in ("Islands", "Keys"):
        return {"place": "archipelago"}
    return {"place": PLACE[kind]}


def main():
    ap = argparse.ArgumentParser(description="GTADB place names -> .osm layers for JOSM")
    ap.add_argument("labels", nargs="?", type=Path, default=HERE / "place_labels.json")
    ap.add_argument("--osm", type=Path, default=HERE / "leonida.osm", help="what is mapped already")
    ap.add_argument("--outdir", type=Path, default=HERE)
    args = ap.parse_args()

    if not args.labels.exists():
        print("Downloading place_labels.json ...")
        try:
            args.labels.write_bytes(urllib.request.urlopen(URL, timeout=60).read())
        except OSError as e:
            sys.exit(f"Download failed ({e}).\nFetch {URL}\nyourself and save it as {args.labels}")
    labels = json.loads(args.labels.read_text(encoding="utf-8"))["labels"]

    mine = [(x, y, t["name"]) for x, y, t in mapped(args.osm) if t.get("name")]
    have = {n for _, _, n in mine}
    theirs = {lb["name"] for lb in labels}
    points, paste = (ET.Element("osm", version="0.6", upload="false", generator="names_to_osm.py") for _ in range(2))
    count, skipped, similar = Counter(), 0, []
    for lb in labels:
        name, (x, y), kind = lb["name"], lb["point"], lb["kind"]
        if name in have:
            skipped += 1
            continue
        for mx, my, m in mine:
            if m not in theirs and math.hypot(x - mx, y - my) < 600 and SequenceMatcher(None, m, name).ratio() > 0.8:
                similar.append((m, name))
        x, y = SPECIAL.get(name, (None,))[0] or (x, y)
        tags = tags_for(name, kind)
        root = paste if tags is None else points
        lon, lat = lonlat(x, y)
        node = ET.SubElement(root, "node", id=str((-810000000 if tags is None else -820000000) - len(root)),
                             action="modify", visible="true", lat=f"{lat:.11f}", lon=f"{lon:.11f}")
        for k, v in {"name": name, **(tags or {})}.items():
            ET.SubElement(node, "tag", k=k, v=v)
        if tags:
            count["=".join(next(iter(tags.items())))] += 1

    args.outdir.mkdir(exist_ok=True)
    for root, f in ((points, "names.osm"), (paste, "names_to_paste.osm")):
        ET.indent(root)
        ET.ElementTree(root).write(args.outdir / f, encoding="utf-8", xml_declaration=True)
    print(f"names.osm: {len(points)} points ({', '.join(f'{c} {k}' for k, c in count.most_common())})")
    print(f"names_to_paste.osm: {len(paste)} names for objects")
    print(f"{skipped} left out, leonida.osm has them")
    if similar:
        print("Spelled differently (yours / GTADB's):")
        for m, n in similar:
            print(f"  {m} / {n}")


if __name__ == "__main__":
    main()
