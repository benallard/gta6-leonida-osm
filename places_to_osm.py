#!/usr/bin/env python3
"""
places_to_osm.py - GTADB's shops, bars, stations ... as an .osm layer with real OSM tags.

    python3 places_to_osm.py [places.json] [-o places.osm]

places.json is part of https://github.com/rolux/gtageolib (data/places.json, CC BY 4.0) and is
downloaded if it isn't there. It holds the game's own type for each shop, so a shoe shop
becomes shop=shoes without anyone looking at pictures.

Open places.osm in JOSM next to leonida.osm, review, and copy over what you want. Whatever
leonida.osm already has is left out, so you can do one district (or type) at a time and run
this again. Options: --only shop=shoes (repeatable), --chargers (also the 125 car chargers).
"""
import argparse
import json
import math
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
URL = "https://raw.githubusercontent.com/rolux/gtageolib/HEAD/data/places.json"
R = 6378137.0

# game type -> OSM tags; the first one is the main tag
TAGS = {
    "ammunation": "shop=weapons",
    "autorepairgarage": "shop=car_repair",
    "bank": "amenity=bank",
    "bar": "amenity=bar",
    "barber": "shop=hairdresser",
    "bargainstore": "shop=variety_store",
    "bartankard": "amenity=pub",
    "bikemodshop": "shop=motorcycle_repair",
    "carwash": "amenity=car_wash",
    "clothesformal": "shop=clothes clothes=formal",
    "clothessports": "shop=sports",
    "clothesthrift": "shop=second_hand",
    "clothing": "shop=clothes",
    "convenience": "shop=convenience",
    "counter": "amenity=fast_food",
    "deli": "amenity=cafe",
    "drivethru": "amenity=fast_food drive_through=yes",
    "electronics": "shop=electronics",
    "electronicspawn": "shop=pawnbroker",
    "fastfood": "amenity=fast_food",
    "fastfooddrivethru": "amenity=fast_food drive_through=yes",
    "foodtruck": "amenity=fast_food street_vendor=yes",
    "gasstation": "amenity=fuel",
    "gym": "leisure=fitness_centre",
    "impound": "police=car_pound",
    "jewelry": "shop=jewelry",
    "jewelrypawn": "shop=pawnbroker",
    "juicebar": "amenity=cafe cuisine=juice",
    "kiosk": "shop=kiosk",
    "liquor": "shop=alcohol",
    "loan": "shop=money_lender",
    "modshop": "shop=car_repair",
    "nightclub": "amenity=nightclub",
    "pawn": "shop=pawnbroker",
    "pawnweapon": "shop=pawnbroker",
    "payandspray": "shop=car_repair service:vehicle:painting=yes",
    "shoe": "shop=shoes",
    "shootingrange": "leisure=sports_centre sport=shooting",
    "souvenir": "shop=gift",
    "stripclub": "amenity=stripclub",
    "tattoo": "shop=tattoo",
    "vehiclechargepoint": "amenity=charging_station",
}
NOT_A_NAME = {"Drive-Thru Speaker", "Electric Vehicle Charger", "Liquor Store"}


def merc(lon, lat):
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def lonlat(x, y):
    return math.degrees(x / R), math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)


def mapped(path):
    """[(x, y, tags)] of the tagged objects in leonida.osm (an area counts at its middle)."""
    nodes, ways, out = {}, {}, []
    for el in ET.parse(path).getroot():
        if el.get("action") == "delete":
            continue
        tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
        if el.tag == "node" and el.get("lat"):
            pts = [merc(float(el.get("lon")), float(el.get("lat")))]
            nodes[el.get("id")] = pts[0]
        elif el.tag == "way":
            pts = ways[el.get("id")] = [nodes[n.get("ref")] for n in el.findall("nd") if n.get("ref") in nodes]
        elif el.tag == "relation":
            pts = [p for m in el.findall("member") for p in ways.get(m.get("ref"), [])]
        else:
            continue
        if tags and pts:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            out.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, tags))
    return out


def known(x, y, main, name, objects):
    """Is it there already: the same kind of thing within 25 m, or the same name within 60 m?"""
    key, value = main
    for ox, oy, t in objects:
        d = math.hypot(x - ox, y - oy)
        if (d < 25 and t.get(key) == value and (not t.get("name") or not name or t["name"] == name)) or (
                d < 60 and name and t.get("name") == name):
            return True
    return False


def main():
    ap = argparse.ArgumentParser(description="GTADB places -> .osm layer for JOSM")
    ap.add_argument("places", nargs="?", type=Path, default=HERE / "places.json")
    ap.add_argument("-o", "--output", type=Path, default=HERE / "places.osm")
    ap.add_argument("--osm", type=Path, default=HERE / "leonida.osm", help="what is mapped already")
    ap.add_argument("--only", action="append", metavar="KEY=VALUE", help="just this kind")
    ap.add_argument("--chargers", action="store_true", help="also the car chargers")
    args = ap.parse_args()

    if not args.places.exists():
        print("Downloading places.json ...")
        try:
            args.places.write_bytes(urllib.request.urlopen(URL, timeout=60).read())
        except OSError as e:
            sys.exit(f"Download failed ({e}).\nFetch {URL}\nyourself and save it as {args.places}")
    data = json.loads(args.places.read_text(encoding="utf-8"))
    groups, types, strings = data["groups"], data["types"], data["strings"]

    objects = mapped(args.osm)
    root = ET.Element("osm", version="0.6", upload="false", generator="places_to_osm.py")
    count, skipped, unknown = Counter(), 0, Counter()
    for x, y, _z, g, t, n, *_ in data["places"]:
        kind = types[t] if t is not None else None
        full = strings[n] if n is not None else ""
        if groups[g] == "train_station":
            tags = {"railway": "station"}
        elif groups[g] != "shop" or (kind == "vehiclechargepoint" and not args.chargers):
            continue
        elif kind in TAGS:
            tags = dict(p.split("=") for p in TAGS[kind].split())
        else:
            unknown[full] += 1
            continue
        main_tag = next(iter(tags.items()))
        if args.only and "=".join(main_tag) not in args.only:
            continue
        if full == "Drive-Thru Speaker":
            continue
        # "Fleeca - Downtown" is the Downtown branch of Fleeca
        name, _, branch = full.partition(" - ")
        if full in NOT_A_NAME:
            name = branch = ""
        if known(x, y, main_tag, name, objects):
            skipped += 1
            continue
        if name:
            tags["name"] = name
        if branch:
            tags["branch"] = branch
        tags["source"] = "GTADB"
        objects.append((x, y, tags))        # one shop can have several counters
        lon, lat = lonlat(x, y)
        # ids far away from the ones JOSM hands out
        node = ET.SubElement(root, "node", id=str(-800000000 - len(root)), action="modify", visible="true",
                             lat=f"{lat:.11f}", lon=f"{lon:.11f}")
        for k, v in tags.items():
            ET.SubElement(node, "tag", k=k, v=v)
        count["=".join(main_tag)] += 1

    ET.indent(root)
    ET.ElementTree(root).write(args.output, encoding="utf-8", xml_declaration=True)
    print(f"{args.output.name}: {sum(count.values())} places, {skipped} left out (already mapped or double)")
    for k, c in count.most_common():
        print(f"  {c:4}  {k}")
    if unknown:
        print("No type in the game data, map these by hand: " + ", ".join(sorted(unknown)))


if __name__ == "__main__":
    main()
