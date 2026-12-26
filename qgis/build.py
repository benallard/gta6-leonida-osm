#!/usr/bin/env python3
"""
build.py - turn ../leonida.osm into leonida.gpkg, the data file behind leonida.qgz.

    python3 build.py                 (after every mapping session, then reload in QGIS)

What it does:
  1. collects every tag key used in the .osm file and writes osmconf.ini, so each
     key becomes a column; nothing to maintain by hand
  2. joins the coastline into land areas and runs ogr2ogr (comes with QGIS)
  3. lists the tags that have neither a rule in leonida.qgz nor an icon in icons/.
     QGIS draws those in pink.

Needs only Python 3 and QGIS. Options: --osm FILE, --ogr2ogr PATH.
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE / "leonida.qgz"
GPKG = HERE / "leonida.gpkg"
CONF = HERE / "osmconf.ini"
ICONS = HERE / "icons"

# A closed way with one of these is an area; any other closed way is a line that happens
# to end where it started (a roundabout, a metro loop). "key=value" works too.
AREA_KEYS = ["aeroway", "amenity", "area:aeroway", "boundary", "building", "geological", "golf",
             "historic", "landuse", "leisure", "man_made", "military", "natural", "office",
             "place", "shop", "sport", "tourism", "water", "wetland",
             "power=substation", "power=plant", "police", "tomb", "barrier=toll_booth",
             "highway=platform", "public_transport=platform", "railway=platform",
             "waterway=riverbank", "waterway=dam", "waterway=dock"]

# Mapper's notes: no column.
NOTES = {"created_by", "source", "note", "todo", "fixme", "FIXME", "odbl"}

# These describe a feature but don't say what it is: never reported as "not styled".
DETAILS = {"access", "area", "bridge", "cuisine", "ele", "junction", "layer", "link", "material", "name",
           "network", "oneway", "operator", "ref", "surface", "tunnel", "type", "water"}

# Columns leonida.qgz relies on even while nobody uses the tag yet.
ALWAYS = {"name", "ref", "network", "ele", "layer", "bridge", "tunnel", "width"}


def find_ogr2ogr():
    found = shutil.which("ogr2ogr")
    if found:
        return found
    hits = []
    for pattern in (r"C:\Program Files\QGIS*\bin\ogr2ogr.exe", r"C:\OSGeo4W*\bin\ogr2ogr.exe",
                    os.path.expanduser(r"~\AppData\Local\Programs\OSGeo4W*\bin\ogr2ogr.exe"),
                    "/Applications/QGIS*.app/Contents/MacOS/ogr2ogr",
                    "/Applications/QGIS*.app/Contents/MacOS/bin/ogr2ogr",
                    "/opt/homebrew/bin/ogr2ogr", "/usr/local/bin/ogr2ogr"):
        hits += glob.glob(pattern)
    return sorted(hits)[-1] if hits else None


def gdal_env(ogr):
    """QGIS's GDAL tools need to be told where their data files are when run outside QGIS."""
    env = dict(os.environ)
    share = Path(ogr).resolve().parent.parent
    for var, sub in (("GDAL_DATA", "share/gdal"), ("PROJ_LIB", "share/proj"), ("GDAL_DATA", "apps/gdal/share/gdal"),
                     ("GDAL_DATA", "Resources/gdal"), ("PROJ_LIB", "Resources/proj")):
        if var not in env and (share / sub).is_dir():
            env[var] = str(share / sub)
    return env


def is_area(tags):
    if tags.get("area") == "no":        # GDAL makes it a line, whatever the other tags
        return False
    return tags.get("area") == "yes" or any(
        (tags.get(k.split("=")[0]) == k.split("=")[1]) if "=" in k else k in tags for k in AREA_KEYS)


def read_osm(path):
    """Yield (table, tags) for everything tagged; the table is the one GDAL will put it in."""
    for el in ET.parse(path).getroot():
        if el.tag not in ("node", "way", "relation") or el.get("action") == "delete":
            continue
        tags = {t.get("k"): t.get("v") for t in el.findall("tag")}
        if not tags:
            continue
        if el.tag == "node":
            yield "points", tags
        elif el.tag == "way":
            refs = [n.get("ref") for n in el.findall("nd")]
            closed = len(refs) > 3 and refs[0] == refs[-1]
            yield ("multipolygons" if closed and is_area(tags) else "lines"), tags
        elif tags.get("type") in ("multipolygon", "boundary"):
            yield "multipolygons", tags


def read_project():
    """{table: {(key, value), ...}} for the tags the rules in leonida.qgz ask for."""
    styled = {"points": set(), "lines": set(), "multipolygons": set()}
    if not PROJECT.exists():
        return styled
    with zipfile.ZipFile(PROJECT) as z:
        qgs = next(n for n in z.namelist() if n.endswith(".qgs"))
        root = ET.fromstring(z.read(qgs))
    for layer in root.iter("maplayer"):
        m = re.search(r"layername=(\w+)", layer.findtext("datasource") or "")
        if not m or m.group(1) not in styled:
            continue
        for renderer in layer.findall("renderer-v2"):
            for rule in renderer.iter("rule"):
                f = rule.get("filter") or ""
                for k, v in re.findall(r'"([^"]+)"\s*=\s*\'([^\']*)\'', f):
                    styled[m.group(1)].add((k, v))
                for k, vs in re.findall(r'"([^"]+)"\s+IN\s*\(([^)]*)\)', f, re.I):
                    styled[m.group(1)].update((k, v) for v in re.findall(r"'([^']*)'", vs))
                styled[m.group(1)].update((k, None) for k in re.findall(r'"([^"]+)"\s+IS\s+NOT\s+NULL', f, re.I))
    return styled


def write_conf(keys):
    # a column name can only be there once, whatever its case
    unique = {}
    for k in sorted(keys):
        unique.setdefault(k.lower().replace(":", "_"), k)
    attributes = ",".join(unique.values())
    out = ["# Written by build.py on every run, don't edit.",
           "closed_ways_are_polygons=" + ",".join(AREA_KEYS),
           "attribute_name_laundering=yes", ""]
    for table in ("points", "lines", "multipolygons", "multilinestrings", "other_relations"):
        out += [f"[{table}]", "osm_id=yes"]
        if table == "multipolygons":
            out.append("osm_way_id=yes")
        out += ["attributes=" + attributes, "ignore=" + ",".join(sorted(NOTES)),
                "unsignificant=" + ",".join(sorted(NOTES)), "other_tags=no", ""]
    CONF.write_text("\n".join(out), encoding="utf-8")
    return len(unique)


def close_coast(osm, out):
    """Copy the file with one extra multipolygon made of the open coastline ways: a long coast is
    several ways end to end, and GDAL would leave them as lines (the mainland would be sea)."""
    tree = ET.parse(osm)
    root = tree.getroot()
    ends, ways = Counter(), []
    for w in root.findall("way"):
        refs = [n.get("ref") for n in w.findall("nd")]
        if w.get("action") != "delete" and len(refs) > 1 and refs[0] != refs[-1] and any(
                t.get("k") == "natural" and t.get("v") == "coastline" for t in w.findall("tag")):
            ways.append(w.get("id"))
            ends.update((refs[0], refs[-1]))
    loose = {n for n, count in ends.items() if count % 2}
    if loose:
        print("\nThe coastline has a gap, so land may be missing. Loose ends (lat, lon):")
        for n in root.findall("node"):
            if n.get("id") in loose:
                print(f"  {n.get('lat')}, {n.get('lon')}")
    if ways:
        rel = ET.SubElement(root, "relation", id="-999999999", version="1")
        for w in ways:
            ET.SubElement(rel, "member", type="way", ref=w, role="outer")
        ET.SubElement(rel, "tag", k="type", v="multipolygon")
        ET.SubElement(rel, "tag", k="natural", v="coastline")
    tree.write(out, encoding="utf-8", xml_declaration=True)


def convert(ogr, osm):
    tmp, joined = HERE / "leonida.new.gpkg", HERE / "leonida.new.osm"
    tmp.unlink(missing_ok=True)
    close_coast(osm, joined)
    # JOSM gives new objects negative ids; GDAL only reads those with its own index switched off
    cmd = [ogr, "-f", "GPKG", str(tmp), str(joined), "points", "lines", "multipolygons",
           "--config", "OSM_USE_CUSTOM_INDEXING", "NO", "--config", "OSM_CONFIG_FILE", str(CONF)]
    result = subprocess.run(cmd, env=gdal_env(ogr))
    joined.unlink()
    if result.returncode or not tmp.exists():
        sys.exit("ogr2ogr failed, leonida.gpkg is unchanged.")
    try:
        os.replace(tmp, GPKG)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        sys.exit("leonida.gpkg is in use: close the project in QGIS and run this again.")


def report(features, styled):
    missing, nokind = Counter(), 0
    for table, tags in features:
        kinds = {(k, v) for k, v in tags.items() if k not in DETAILS and k not in NOTES}
        if not kinds:
            nokind += 1
        elif not (kinds | {(k, None) for k, _ in kinds}) & styled[table] and not (
                table != "lines" and any((ICONS / k.replace(":", "_") / f"{v}.svg").is_file() for k, v in kinds)):
            missing[table, " ".join(f"{k}={v}" for k, v in sorted(kinds))] += 1
    if missing or nokind:
        print("\nNot styled yet (pink in QGIS):")
        for (table, what), n in missing.most_common():
            print(f"  {n:4}  {what}   [{table}]")
        if nokind:
            print(f"  {nokind:4}  objects whose tags don't say what they are (only a name, say)")
    else:
        print("\nEverything has a style.")


def main():
    ap = argparse.ArgumentParser(description="leonida.osm -> leonida.gpkg for leonida.qgz")
    ap.add_argument("--osm", type=Path, default=HERE.parent / "leonida.osm")
    ap.add_argument("--ogr2ogr", help="path to ogr2ogr if it isn't found by itself")
    args = ap.parse_args()
    ogr = args.ogr2ogr or find_ogr2ogr()
    if not ogr:
        sys.exit("ogr2ogr not found. It comes with QGIS; give its path with --ogr2ogr.")

    features = list(read_osm(args.osm))
    styled = read_project()
    keys = {k for _, tags in features for k in tags} | {k for s in styled.values() for k, _ in s} | ALWAYS
    n = write_conf(keys - NOTES)
    convert(ogr, args.osm)
    print(f"{GPKG.name}: {len(features)} tagged objects, {n} tag keys as columns")
    report(features, styled)


if __name__ == "__main__":
    main()
