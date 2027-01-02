"""
build.py - make the QGIS project with the poster from a map file, say leonida.yaml.

What it does:
  1. collects every tag key used in the .osm file and writes osmconf.ini, so each
     key becomes a column; nothing to maintain by hand
  2. joins the coastline into land areas, marks the streets and tracks that are in a route
     relation, and converts everything to leonida.gpkg
  3. makes leonida.qgz from the style (project.py)
  4. lists the areas that go over the shore
  5. lists the tags that have neither a rule in the style nor an icon in icons/.
     QGIS draws those in pink.

leonida.qgz is overwritten every time: change the style, not the project. The version before
is kept as leonida.previous.qgz. If it is open in QGIS: Project > Revert.
"""
import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from feuille.tools import gdal_env, need_ogr2ogr

ICONS = Path(__file__).resolve().parent / "icons"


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
    out = ["# Written by feuille build on every run, don't edit.",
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
        from feuille.project import start_qgis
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
    measure_blocks(chart, tmp)
    try:
        for end in ("-wal", "-shm"):        # QGIS can leave these behind; they belong to the old file
            chart.gpkg.with_name(chart.gpkg.name + end).unlink(missing_ok=True)
        os.replace(tmp, chart.gpkg)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        sys.exit(f"{chart.gpkg.name} is in use: close the project in QGIS and run this again.")


def measure_blocks(chart, gpkg):
    """Write the size of its block, in m2, with every building: all the buildings that touch each
    other, together. Town houses are small, but their block is a big mass on the map."""
    from osgeo import gdal, ogr
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCoordinateTransformContext,
                           QgsGeometry, QgsSpatialIndex)
    from feuille.project import block_rules, start_qgis, tag_filter
    rules = block_rules(chart.style)
    if not rules:
        return
    start_qgis()
    # with GDAL and not as a QGIS layer: QGIS would keep the file open, and it is renamed after this
    source = gdal.OpenEx(str(gpkg), gdal.OF_VECTOR | gdal.OF_UPDATE)
    layer = source.GetLayerByName("multipolygons")
    layer.CreateField(ogr.FieldDefn("block_area", ogr.OFTReal))
    to_metres = QgsCoordinateTransform(QgsCoordinateReferenceSystem.fromWkt(layer.GetSpatialRef().ExportToWkt()),
                                       QgsCoordinateReferenceSystem(chart.crs), QgsCoordinateTransformContext())
    layer.SetAttributeFilter(" OR ".join(f"({tag_filter(e['tags'])})" for e in rules))
    shapes = {}
    for f in layer:
        g = QgsGeometry()
        g.fromWkb(bytes(f.GetGeometryRef().ExportToWkb()))
        g.transform(to_metres)
        shapes[f.GetFID()] = g.makeValid().buffer(0.25, 1)      # closes the cracks between neighbours
    layer.SetAttributeFilter(None)
    blocks = QgsGeometry.unaryUnion(list(shapes.values())).asGeometryCollection() if shapes else []
    index = QgsSpatialIndex()
    for i, block in enumerate(blocks):
        index.addFeature(i, block.boundingBox())
    source.StartTransaction()
    for fid, g in shapes.items():
        inside = g.pointOnSurface()
        size = next((blocks[i].area() for i in index.intersects(inside.boundingBox())
                     if blocks[i].intersects(inside)), g.area())
        f = layer.GetFeature(fid)
        f["block_area"] = round(size)
        layer.SetFeature(f)
    source.CommitTransaction()
    f = layer = None
    source = None           # closes the file


def over_the_shore(chart, smallest=100):
    """The areas with "only on" that go further than that, by more than so many m2: a list of
    (m2 too far, rule, name, id, lat, lon), the worst first. The place is in the biggest part outside."""
    from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsCoordinateTransformContext,
                           QgsExpression, QgsFeatureRequest, QgsGeometry, QgsVectorLayer)
    from feuille.project import rule_filter
    layer = QgsVectorLayer(f"{chart.gpkg}|layername=multipolygons", "areas", "ogr")
    to_metres = QgsCoordinateTransform(layer.crs(), QgsCoordinateReferenceSystem(chart.crs),
                                       QgsCoordinateTransformContext())

    def areas(rule):
        for f in layer.getFeatures(QgsFeatureRequest(QgsExpression(rule_filter(rule)))):
            g = f.geometry()
            g.transform(to_metres)
            yield f, g.makeValid()

    rules, grounds, found = {e["name"]: e for e in chart.style["areas"]}, {}, []
    for rule in rules.values():
        name = rule.get("only on")
        if not name:
            continue
        if name not in grounds:
            ground = QgsGeometry.unaryUnion([g for _, g in areas(rules[name])])
            engine = QgsGeometry.createGeometryEngine(ground.constGet())
            engine.prepareGeometry()
            grounds[name] = ground, engine
        ground, engine = grounds[name]
        for f, g in areas(rule):
            if engine.contains(g.constGet()):
                continue
            outside = g.difference(ground)
            if outside.area() <= smallest:
                continue
            part = max(outside.asGeometryCollection(), key=lambda p: p.area()).pointOnSurface()
            part.transform(to_metres, QgsCoordinateTransform.ReverseTransform)
            at = part.asPoint()
            ids = [f"{kind} {f[k]}" for k, kind in (("osm_id", "relation"), ("osm_way_id", "way")) if f[k]]
            found.append((outside.area(), rule["name"], f["name"] or "", " ".join(ids), at.y(), at.x()))
    return sorted(found, reverse=True)


def report_shore(chart):
    found = over_the_shore(chart)
    if found:
        print("\nOver the shore. The map cuts it off, but the area should end there (hectares too far, where):")
        for m2, rule, name, which, lat, lon in found:
            print(f"  {m2 / 10000:6.2f}  {lat:.6f}, {lon:.6f}  {rule}{' ' + name if name else ''}   [{which}]")


def report(features, styled, ignored, icon_keys, left_out=()):
    missing, nokind = Counter(), 0
    for table, tags in features:
        kinds = {(k, v) for k, v in tags.items() if k not in ignored}
        if not kinds:
            nokind += 1
        elif not (kinds | {(k, None) for k, _ in kinds}) & (styled[table] | set(left_out)) and not (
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


def options(parser):
    parser.add_argument("--style-only", action="store_true", help="only the style changed, not the map data")


def run(chart, args):
    from feuille.project import make_project, parse_tags, styled_tags, used_keys
    style = chart.style
    area_tags, notes, details = (style["import"][k].split() for k in ("area tags", "notes", "details"))
    features = list(read_osm(chart.osm, area_tags))
    if not args.style_only:
        ogr = need_ogr2ogr(args.ogr2ogr)
        keys = {k for _, tags in features for k in tags} | used_keys(style)
        n = write_conf(chart.conf, keys - set(notes), area_tags, notes)
        convert(ogr, chart)
        print(f"{chart.gpkg.name}: {len(features)} tagged objects, {n} tag keys as columns")
    make_project(chart)
    if chart.land == "coastline":           # in an extract of a bigger map it isn't ours to repair
        report_shore(chart)
    if chart.show_unstyled:
        left_out = {(k, None if v == "*" else v) for k, vs in parse_tags(style["icons"].get("leave out") or "") for v in vs}
        report(features, styled_tags(style), {*notes, *details}, style["icons"]["keys"], left_out)
