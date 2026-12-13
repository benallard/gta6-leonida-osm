#!/usr/bin/env python3
"""Fetch GTADB GTA VI API data and convert to GeoJSON for JOSM.

Usage:
    python3 gtabd_to_geojson.py landmarks [out.geojson]
    python3 gtabd_to_geojson.py geocode <address> [out.geojson]

API key: set GTADB_API_KEY (request one at api.gtadb.org).
Landmarks response is assumed to follow the documented shape:
    {"results": [{"id": "L1", "ig_coordinates": [x, y], "types": [...]}, ...]
"""
import json
import os
import sys
import urllib.parse
import urllib.request

API = "https://api.gtadb.org"
GAME = "6"

# Coordinate-plane reference (from oliveriolikescoding/gta6-leonida-gis):
# GTADB metric grid x -9500..3100, y -8100..10000; game plane == metric plane.
# JOSM just needs SOME CRS for local GeoJSON; it treats plain lat/lon as WGS84.
# We therefore hand JOSM a pseudo-WGS84 layer: game (x, y) mapped so that the
# map's bounding box sits around a neutral latitude/longitude. Scaled 1:100000
# internally, easy to reproject later.
ORIGIN = (-9500.0, -8100.0)   # grid origin (m)
DEG_PER_M = 1e-5              # pseudo scale: 1 m -> 0.00001 deg


def to_pseudo(x, y):
    lon = ORIGIN[0] + (x - ORIGIN[0]) * DEG_PER_M + x * 0  # identity offset
    # simpler: lon = x * DEG_PER_M, lat = y * DEG_PER_M
    return x * DEG_PER_M, y * DEG_PER_M


def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "leonida-map/0.1"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode("utf-8"))


def features_from_results(results):
    feats = []
    for i, res in enumerate(results):
        coords = res.get("ig_coordinates") or res.get("geometry", {}).get("location")
        if not coords:
            continue
        lon, lat = to_pseudo(coords[0], coords[1])
        props = {k: v for k, v in res.items() if k not in ("ig_coordinates",)}
        # Flatten to OSM-ish tags
        tags = {
            "gtadb_id": props.get("id", props.get("gtadb_id", f"X{i}")),
            "name": (props.get("address_components") or [{}])[0].get("long_name"),
        }
        if props.get("types"):
            tags["gtadb_type"] = ";".join(props["types"])
        feats.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {**props, **{k: v for k, v in tags.items() if v}},
        })
    return feats


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    kind = sys.argv[1]
    key = os.environ.get("GTADB_API_KEY", "")
    if kind == "landmarks":
        url = f"{API}/landmarks?gta={GAME}&key={urllib.parse.quote(key)}"
        out = sys.argv[2] if len(sys.argv) > 2 else "gtadb_landmarks.geojson"
    elif kind == "geocode":
        if len(sys.argv) < 3:
            sys.exit("geocode needs an address")
        q = urllib.parse.quote(sys.argv[2])
        url = f"{API}/geocode?gta={GAME}&address={q}&key={urllib.parse.quote(key)}"
        out = sys.argv[3] if len(sys.argv) > 3 else "gtadb_geocode.geojson"
    else:
        sys.exit(f"unknown kind: {kind}")

    data = get_json(url)
    results = data.get("results", [])
    fc = {"type": "FeatureCollection", "features": features_from_results(results)}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(fc, f, ensure_ascii=False, indent=1)
    print(f"wrote {len(fc['features'])} features -> {out}")


if __name__ == "__main__":
    main()
