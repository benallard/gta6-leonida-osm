#!/usr/bin/env python3
"""
build.py - make the QGIS project with the poster from a map file, like leonida.yaml.

    python3 build.py [MAP]     (after mapping or after changing the style, then reopen it in QGIS)

MAP is leonida.yaml if not given. It names the .osm file and the style it builds on (style.yaml).
Below, "leonida" stands for the name of the map file.

What it does:
  1. collects every tag key used in the .osm file and writes osmconf.ini, so each
     key becomes a column; nothing to maintain by hand
  2. joins the coastline into land areas, marks the streets and tracks that are in a route
     relation, and converts everything to leonida.gpkg
  3. makes leonida.qgz from style.yaml (make_project.py)
  4. lists the tags that have neither a rule in style.yaml nor an icon in icons/.
     QGIS draws those in pink.

leonida.qgz is overwritten every time: change the style, not the project. The version before
is kept as leonida.previous.qgz.

Needs Python 3 and QGIS; it finds QGIS's own Python by itself and continues in there.
Options: --ogr2ogr PATH, --qgis-python PATH, --style-only (skip steps 1 and 2).
"""
import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_MAP = HERE / "leonida.yaml"
ICONS = HERE / "icons"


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
    ours = os.environ.get("MAP_BUILD", "").split(",")       # meant for QGIS's Python only
    env = {k: v for k, v in os.environ.items() if k not in ours}
    share = Path(ogr).resolve().parent.parent
    for var, sub in (("GDAL_DATA", "share/gdal"), ("PROJ_LIB", "share/proj"), ("GDAL_DATA", "apps/gdal/share/gdal"),
                     ("GDAL_DATA", "Resources/gdal"), ("PROJ_LIB", "Resources/proj")):
        if var not in env and (share / sub).is_dir():
            env[var] = str(share / sub)
    return env


def in_qgis_python():
    try:
        import qgis.core    # noqa: F401
        import yaml         # noqa: F401
        return True
    except ImportError:
        return False


def look_inside(app):
    """A macOS app: its Pythons, and the settings they need. The app itself knows where its parts
    are, but its Python doesn't when it is started from outside."""
    pythons, paths, env, homes = [], [], {}, []
    for folder, _, files in os.walk(app / "Contents"):
        folder, files = Path(folder), set(files)
        pythons += [folder / f for f in files
                    if re.fullmatch(r"python(3(\.\d+)?)?", f) and os.access(folder / f, os.X_OK)]
        if "__init__.py" in files:
            # the Processing plugin has a folder called qgis as well, so look for what we need in it
            if (folder.name == "qgis" and (folder / "core" / "__init__.py").is_file()
                    or folder.name == "yaml" and "loader.py" in files):
                if str(folder.parent) not in paths:
                    paths.append(str(folder.parent))
            elif folder.name == "encodings":                # <home>/lib/python3.x/encodings
                homes.append(str(folder.parents[2]))
        if "proj.db" in files:
            env["PROJ_LIB"] = env["PROJ_DATA"] = str(folder)
        if "gdalvrt.xsd" in files:
            env["GDAL_DATA"] = str(folder)
    env["PYTHONPATH"] = os.pathsep.join(paths)
    env["QGIS_PREFIX_PATH"] = str(app / "Contents" / "MacOS")
    pythons.sort(key=lambda p: (p.is_symlink(), str(p)))
    return pythons, [env] + [dict(env, PYTHONHOME=h) for h in homes]


def continue_in_qgis_python(given):
    """Run this same command in the Python that comes with QGIS, and end with its result."""
    if "MAP_BUILD" in os.environ:
        sys.exit("QGIS's Python can't load PyQGIS or PyYAML. Try another one with --qgis-python.")
    tries = []                  # (program, extra settings)
    if given:
        app = next((p for p in Path(given).absolute().parents if p.suffix == ".app"), None)
        tries += [(given, env) for env in (look_inside(app)[1] if app else [{}])]
    else:
        for pattern in (r"C:\Program Files\QGIS*\bin\python-qgis*.bat", r"C:\OSGeo4W*\bin\python-qgis*.bat",
                        os.path.expanduser(r"~\AppData\Local\Programs\OSGeo4W*\bin\python-qgis*.bat")):
            tries += [(p, {}) for p in sorted(glob.glob(pattern), reverse=True)]
        for app in sorted(glob.glob("/Applications/QGIS*.app")
                          + glob.glob(os.path.expanduser("~/Applications/QGIS*.app")), reverse=True):
            pythons, envs = look_inside(Path(app))
            if not pythons:
                print(f"No Python program in {app}")
            tries += [(p, env) for p in pythons for env in envs]
        tries.append(("/usr/bin/python3", {}))
    failed, searched = [], set()
    for python, extra in tries:
        searched.update(p for p in extra.get("PYTHONPATH", "").split(os.pathsep) if p)
        # the names of the extra settings, so that gdal_env can take them out again
        env = {**os.environ, **extra, "PYTHONUTF8": "1", "MAP_BUILD": ",".join(extra)}
        try:
            test = subprocess.run([str(python), "-c", "import qgis.core, yaml"], env=env,
                                  capture_output=True, text=True)
        except OSError as e:
            failed.append(f"  {python}: {e.strerror}")
            continue
        if test.returncode == 0:
            sys.exit(subprocess.run([str(python), str(Path(sys.argv[0]).resolve()), *sys.argv[1:]], env=env).returncode)
        why = (test.stderr.strip().splitlines() or [f"stopped with code {test.returncode}"])[-1]
        failed.append(f"  {python}{' (with PYTHONHOME)' if 'PYTHONHOME' in extra else ''}: {why}")
    sys.exit("QGIS's Python not found. Tried:\n" + "\n".join(failed or ["  nothing, there is no QGIS app"])
             + "\nPyQGIS and PyYAML are in: " + (", ".join(sorted(searched)) or "not found in the app")
             + "\nIf you know where it is, give it with --qgis-python PATH.")


def is_area(tags, area_tags):
    if tags.get("area") == "no":        # GDAL makes it a line, whatever the other tags
        return False
    return tags.get("area") == "yes" or any(
        (tags.get(k.split("=")[0]) == k.split("=")[1]) if "=" in k else k in tags for k in area_tags)


def read_osm(path, area_tags):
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
            yield ("multipolygons" if closed and is_area(tags, area_tags) else "lines"), tags
        elif tags.get("type") in ("multipolygon", "boundary"):
            yield "multipolygons", tags


def write_conf(path, keys, area_tags, notes):
    # a column name can only be there once, whatever its case
    unique = {}
    for k in sorted(keys):
        unique.setdefault(k.lower().replace(":", "_"), k)
    attributes = ",".join(unique.values())
    out = ["# Written by build.py on every run, don't edit.",
           "closed_ways_are_polygons=" + ",".join(area_tags),
           "attribute_name_laundering=yes", ""]
    for table in ("points", "lines", "multipolygons", "multilinestrings", "other_relations"):
        out += [f"[{table}]", "osm_id=yes"]
        if table == "multipolygons":
            out.append("osm_way_id=yes")
        out += ["attributes=" + attributes, "ignore=" + ",".join(sorted(notes)),
                "unsignificant=" + ",".join(sorted(notes)), "other_tags=no", ""]
    path.write_text("\n".join(out), encoding="utf-8")
    return len(unique)


def mark_routes(root):
    """Give every way in a route relation a tag like route:bus=N02;1618, for the rules in style.yaml,
    and route:bus:colour=#ff0000;none with the different colours of those relations (none: no colour
    tag). So a street with several lines, or one relation per direction, is still drawn only once."""
    from qgis.PyQt.QtGui import QColor
    ways = {w.get("id"): w for w in root.findall("way") if w.get("action") != "delete"}
    marks, empty = {}, []
    for rel in root.findall("relation"):
        tags = {t.get("k"): t.get("v") for t in rel.findall("tag")}
        if rel.get("action") == "delete" or tags.get("type") != "route" or "route" not in tags:
            continue
        line, found = tags.get("ref") or tags.get("name") or "yes", False
        colour = QColor(tags.get("colour", "").strip())         # "#rrggbb" or a name like red
        if "colour" in tags and not colour.isValid():
            print(f"\nRoute {line}: colour={tags['colour']} isn't a colour, it gets the one from style.yaml.")
        colour = colour.name() if colour.isValid() else "none"
        for m in rel.findall("member"):
            way = ways.get(m.get("ref")) if m.get("type") == "way" else None
            if way is None or m.get("role", "").startswith(("platform", "stop")) or any(
                    t.get("v") == "platform" for t in way.findall("tag")):
                continue
            found = True
            key = "route:" + tags["route"]
            for k, v in ((key, line), (key + ":colour", colour)):
                values = marks.setdefault((m.get("ref"), k), [])
                if v not in values:
                    values.append(v)
        if not found:
            empty.append(f"  {tags['route']} {tags.get('ref', '')} {tags.get('name', '')}")
    for (way, key), values in marks.items():
        ET.SubElement(ways[way], "tag", k=key, v=";".join(sorted(values)))
    if empty:
        print("\nRoutes without any street or track in the relation, so not drawn:")
        print("\n".join(empty))


def sheet_outline(chart, margin=200):
    """The edge of the sheet and a bit more, as a polygon in degrees."""
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCoordinateTransformContext,
                           QgsGeometry, QgsRectangle)
    box = QgsGeometry.fromRect(QgsRectangle(*chart.extent()).buffered(margin)).densifyByCount(50)
    box.transform(QgsCoordinateTransform(QgsCoordinateReferenceSystem(chart.crs),
                                         QgsCoordinateReferenceSystem("EPSG:4326"), QgsCoordinateTransformContext()))
    return box


def land_on_sheet(box, coast):
    """The sheet cut along the coast, a list of lines; returns the pieces that are land. In OSM the
    land is on the left of the coastline. Without a coast, the whole sheet is land."""
    from qgis.core import QgsGeometry, QgsPoint, QgsPointXY
    edge = QgsGeometry(box.constGet().boundary())
    # the whole lines: cut at the edge first, their ends would miss it by a rounding error
    lines = [QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in line]) for line in coast]
    pieces = QgsGeometry.polygonize([QgsGeometry.unaryUnion([edge, *lines])])
    probes = []                     # a point just left of each bit of coast, and one just right
    for line in coast:
        for (x1, y1), (x2, y2) in zip(line, line[1:]):
            dx, dy = x2 - x1, y2 - y1
            length = (dx * dx + dy * dy) ** 0.5
            if length:
                x, y, k = (x1 + x2) / 2, (y1 + y2) / 2, 1e-7 / length
                probes += [(QgsPoint(x - dy * k, y + dx * k), length), (QgsPoint(x + dy * k, y - dx * k), -length)]
    land = []
    for piece in pieces.asGeometryCollection():
        if not box.contains(piece.pointOnSurface()):        # a loop of the coast outside the sheet
            continue
        engine = QgsGeometry.createGeometryEngine(piece.constGet())
        engine.prepareGeometry()
        if sum(side for point, side in probes if engine.contains(point)) >= 0:
            land.append(piece)
    return land


def add_land(root, pieces):
    """Add polygons to the .osm file as multipolygons natural=coastline."""
    new = -2_000_000_000            # ids that nothing else has
    for piece in pieces:
        members = []
        for i, ring in enumerate(piece.asPolygon()):
            refs = []
            for p in ring[:-1]:
                new -= 1
                ET.SubElement(root, "node", id=str(new), version="1", lat=f"{p.y():.8f}", lon=f"{p.x():.8f}")
                refs.append(str(new))
            new -= 1
            way = ET.SubElement(root, "way", id=str(new), version="1")
            for ref in refs + refs[:1]:
                ET.SubElement(way, "nd", ref=ref)
            members.append((str(new), "inner" if i else "outer"))
        new -= 1
        rel = ET.SubElement(root, "relation", id=str(new), version="1")
        for ref, role in members:
            ET.SubElement(rel, "member", type="way", ref=ref, role=role)
        ET.SubElement(rel, "tag", k="type", v="multipolygon")
        ET.SubElement(rel, "tag", k="natural", v="coastline")
    order = {"node": 1, "way": 2, "relation": 3}        # GDAL reads the file only once
    root[:] = sorted(root, key=lambda el: order.get(el.tag, 0))


def prepare(chart, out):
    """Copy the file with the routes marked, and with the land as areas. A long coast is several ways
    end to end, and GDAL would leave them as lines (the mainland would be sea). So with
    land: coastline they become one multipolygon. With land: sheet, for an extract of a bigger map,
    they are closed along the edge of the sheet."""
    tree = ET.parse(chart.osm)
    root = tree.getroot()
    mark_routes(root)
    ends, ways, coast = Counter(), [], []
    for w in root.findall("way"):
        refs = [n.get("ref") for n in w.findall("nd")]
        if w.get("action") != "delete" and len(refs) > 1 and refs[0] != refs[-1] and any(
                t.get("k") == "natural" and t.get("v") == "coastline" for t in w.findall("tag")):
            ways.append(w.get("id"))
            ends.update((refs[0], refs[-1]))
            coast.append(refs)
    loose = {n for n, count in ends.items() if count % 2}
    box = None
    if chart.land == "sheet":
        from make_project import start_qgis
        start_qgis()
        box = sheet_outline(chart)
        wanted = {ref for refs in coast for ref in refs}
        at = {n.get("id"): (float(n.get("lon")), float(n.get("lat")))
              for n in root.findall("node") if n.get("id") in wanted}
        # an extract can stop in the middle of a way, but not on the sheet
        coast = [refs for refs in ([ref for ref in refs if ref in at] for refs in coast) if len(refs) > 1]
        ends = Counter(ref for refs in coast for ref in (refs[0], refs[-1]))
        loose = {n for n, count in ends.items() if count % 2 and box.contains(*at[n])}
    if loose:
        print("\nThe coastline has a gap, so land may be missing. Loose ends (lat, lon):")
        for n in root.findall("node"):
            if n.get("id") in loose:
                print(f"  {n.get('lat')}, {n.get('lon')}")
    if box:
        add_land(root, land_on_sheet(box, [[at[ref] for ref in refs] for refs in coast]))
    elif ways:
        rel = ET.SubElement(root, "relation", id="-999999999", version="1")
        for w in ways:
            ET.SubElement(rel, "member", type="way", ref=w, role="outer")
        ET.SubElement(rel, "tag", k="type", v="multipolygon")
        ET.SubElement(rel, "tag", k="natural", v="coastline")
    tree.write(out, encoding="utf-8", xml_declaration=True)


def convert(ogr, chart):
    tmp, prepared = (chart.folder / (chart.file.stem + end) for end in (".new.gpkg", ".new.osm"))
    tmp.unlink(missing_ok=True)
    prepare(chart, prepared)
    # JOSM gives new objects negative ids; GDAL only reads those with its own index switched off
    cmd = [ogr, "-f", "GPKG", str(tmp), str(prepared), "points", "lines", "multipolygons",
           "--config", "OSM_USE_CUSTOM_INDEXING", "NO", "--config", "OSM_CONFIG_FILE", str(chart.conf)]
    result = subprocess.run(cmd, env=gdal_env(ogr))
    prepared.unlink()
    if result.returncode or not tmp.exists():
        sys.exit(f"ogr2ogr failed, {chart.gpkg.name} is unchanged.")
    try:
        os.replace(tmp, chart.gpkg)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        sys.exit(f"{chart.gpkg.name} is in use: close the project in QGIS and run this again.")


def report(features, styled, ignored, icon_keys):
    missing, nokind = Counter(), 0
    for table, tags in features:
        kinds = {(k, v) for k, v in tags.items() if k not in ignored}
        if not kinds:
            nokind += 1
        elif not (kinds | {(k, None) for k, _ in kinds}) & styled[table] and not (
                table != "lines" and any((ICONS / k.replace(":", "_") / f"{v}.svg").is_file()
                                     for k, v in kinds if k in icon_keys)):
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
    ap = argparse.ArgumentParser(description="map file + .osm file + style -> QGIS project")
    ap.add_argument("map", nargs="?", type=Path, default=DEFAULT_MAP, help="the map file (default: leonida.yaml)")
    ap.add_argument("--ogr2ogr", help="path to ogr2ogr if it isn't found by itself")
    ap.add_argument("--qgis-python", help="path to QGIS's Python if it isn't found by itself")
    ap.add_argument("--style-only", action="store_true", help="only the style changed, not the map data")
    args = ap.parse_args()
    if not in_qgis_python():
        continue_in_qgis_python(args.qgis_python)

    from make_project import make_project, styled_tags, used_keys
    from maps import Map
    chart = Map(args.map)
    style = chart.style
    area_tags, notes, details = (style["import"][k].split() for k in ("area tags", "notes", "details"))
    features = list(read_osm(chart.osm, area_tags))
    if not args.style_only:
        ogr = args.ogr2ogr or find_ogr2ogr()
        if not ogr:
            sys.exit("ogr2ogr not found. It comes with QGIS; give its path with --ogr2ogr.")
        keys = {k for _, tags in features for k in tags} | used_keys(style)
        n = write_conf(chart.conf, keys - set(notes), area_tags, notes)
        convert(ogr, chart)
        print(f"{chart.gpkg.name}: {len(features)} tagged objects, {n} tag keys as columns")
    make_project(chart)
    if chart.show_unstyled:
        report(features, styled_tags(style), {*notes, *details}, style["icons"]["keys"])


if __name__ == "__main__":
    main()
