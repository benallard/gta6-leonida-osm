"""
project.py - turn a map's style into its QGIS project. build.py calls this; it runs in QGIS's Python.

The look of the map is in style.yaml. This is the machinery behind it, and only needs a change
when the map has to do something new.
"""
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent      # icons/ and patterns/ are here


# --------------------------------------------------------------------------
# style.yaml: tags -> QGIS filters (no QGIS needed up to here)
# --------------------------------------------------------------------------
def parse_tags(text):
    """'highway=path|steps building=*' -> [('highway', ['path', 'steps']), ('building', ['*'])]"""
    out = []
    for item in text.split():
        key, eq, values = item.partition("=")
        if not eq or not key or not values:
            sys.exit(f"Style: '{item}' should look like key=value (in '{text}')")
        out.append((key, values.split("|")))
    return out


def tag_filter(text):
    parts = []
    for key, values in parse_tags(text):
        col = '"' + key.replace(":", "_") + '"'
        if values == ["*"]:
            parts.append(f"({col} IS NOT NULL AND {col} <> 'no')")
        elif len(values) == 1:
            parts.append(f"{col} = '{values[0]}'")
        else:
            parts.append(f"{col} IN (" + ", ".join(f"'{v}'" for v in values) + ")")
    return " OR ".join(parts)


def rule_filter(entry):
    f = tag_filter(entry["tags"])
    if "when" in entry:
        f = f"({f}) AND ({tag_filter(entry['when'])})"
    if "unless" in entry:
        f = f"({f}) AND NOT coalesce({tag_filter(entry['unless'])}, false)"
    if "block from" in entry:
        f = f"({f}) AND coalesce(\"block_area\", 0) >= {entry['block from']}"
    if "block under" in entry:
        f = f"({f}) AND coalesce(\"block_area\", 0) < {entry['block under']}"
    return f


def block_rules(style):
    """The area rules that depend on the size of the block: build.py measures it for these."""
    return [e for e in style["areas"] if "block from" in e or "block under" in e]


def styled_tags(style):
    """{table: {(key, value) or (key, None) for any value}} of everything that has a rule."""
    out = {}
    for table, sections in (("points", ["points"]), ("lines", ["roads", "lines"]), ("multipolygons", ["areas"])):
        out[table] = {(k, None if v == "*" else v) for s in sections for e in style[s]
                      for k, vs in parse_tags(e["tags"]) for v in vs}
    out["multipolygons"].add(("boundary", "administrative"))
    return out


ADMIN = "\"boundary\" = 'administrative'"


def is_boundary(entry):
    """The line rules that are drawn from the boundary relations."""
    return "admin_level" in entry.get("when", "")


def route_colours(entry):
    """The columns with the colours of the route relations, for a rule like route:bus=*."""
    return [key.replace(":", "_") + "_colour" for key, _ in parse_tags(entry["tags"])]


def used_keys(style):
    """Every key style.yaml mentions: these columns must exist, even while nobody uses the tag."""
    keys = {"name", "ref", "network", "ele", "layer", "bridge", "tunnel", "width"} | set(style["icons"]["keys"])

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("tags", "when", "unless", "leave out") and v:
                    keys.update(key for key, _ in parse_tags(v))
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(style)
    keys.update(key + ":colour" for e in style["lines"] if "alternate" in e for key, _ in parse_tags(e["tags"]))
    return keys


# --------------------------------------------------------------------------
# the project
# --------------------------------------------------------------------------
def start_qgis():
    from qgis.core import QgsApplication
    if QgsApplication.instance() is None:
        start_qgis.app = QgsApplication([], False)      # kept alive until the script ends
        start_qgis.app.initQgis()


def make_project(chart):
    """chart: a Map from maps.py"""
    from qgis.core import (
        Qgis, QgsBilinearRasterResampler, QgsCentroidFillSymbolLayer, QgsColorRampShader,
        QgsCoordinateReferenceSystem, QgsExpression, QgsFillSymbol, QgsGeometryGeneratorSymbolLayer,
        QgsLayoutItemLabel, QgsLayoutItemLegend, QgsLayoutItemMap, QgsLayoutItemMapGrid, QgsLayoutItemScaleBar,
        QgsLayoutMeasurement, QgsLayoutPoint, QgsLayoutSize, QgsLegendRenderer, QgsLegendStyle,
        QgsLinePatternFillSymbolLayer, QgsLineSymbol, QgsMapLayerLegendUtils, QgsMarkerSymbol, QgsPalLayerSettings,
        QgsPrintLayout, QgsProject, QgsProperty, QgsRasterLayer, QgsRasterShader, QgsRectangle,
        QgsReferencedRectangle, QgsRuleBasedLabeling, QgsRuleBasedRenderer, QgsSimpleFillSymbolLayer,
        QgsSimpleLineSymbolLayer, QgsSimpleMarkerSymbolLayer, QgsSingleBandPseudoColorRenderer, QgsSvgMarkerSymbolLayer, QgsSVGFillSymbolLayer,
        QgsSymbolLayer, QgsTextBackgroundSettings, QgsTextBufferSettings, QgsTextFormat, QgsVectorLayer)
    from qgis.PyQt.QtCore import QT_VERSION, QSizeF, Qt
    from qgis.PyQt.QtGui import QColor, QFont, QFontDatabase

    start_qgis()
    style, gpkg = chart.style, chart.gpkg
    project = QgsProject.instance()
    project.clear()
    project.setFileName(str(chart.project))
    project.setTitle(style["poster"]["title"]["text"].title())
    project.setCrs(QgsCoordinateReferenceSystem(chart.crs))
    project.setEllipsoid("NONE")

    FLAT, ROUND = Qt.PenCapStyle.FlatCap, Qt.PenCapStyle.RoundCap
    MM = Qgis.LayoutUnit.Millimeters
    poster = style["poster"]
    PINK = "not styled"

    # ---- small helpers
    def colour(c, opacity=1.0):
        q = QColor(style["colours"].get(c, c))
        if not q.isValid():
            sys.exit(f"Style: unknown colour '{c}'")
        q.setAlphaF(opacity)
        return q

    def expression(text):
        e = QgsExpression(text)
        if e.hasParserError():
            sys.exit(f"QGIS doesn't understand this: {e.parserErrorString()}\n{text}")
        return text

    def data_defined(symbol_layer, prop, text):
        symbol_layer.setDataDefinedProperty(prop, QgsProperty.fromExpression(expression(text)))

    def stroke(col, width, level=0, dash=None, cap=None, opacity=1.0):
        s = QgsSimpleLineSymbolLayer(colour(col, opacity), width)
        s.setPenCapStyle(FLAT if dash or cap == "flat" else ROUND)
        s.setPenJoinStyle(Qt.PenJoinStyle.RoundJoin)
        s.setRenderingPass(level)
        if dash:
            s.setUseCustomDashPattern(True)
            s.setCustomDashVector([float(d) for d in dash])
        return s

    def no_line():
        s = QgsSimpleLineSymbolLayer(QColor(0, 0, 0, 0), 0)
        s.setPenStyle(Qt.PenStyle.NoPen)
        return QgsLineSymbol([s])

    def vector_layer(source, name):
        layer = QgsVectorLayer(source, name, "ogr")
        if not layer.isValid():
            sys.exit(f"Can't read {source}")
        return layer

    def rule_renderer(rules, levels=True):
        """rules: [(name, filter or None for everything else, symbol)]"""
        root = QgsRuleBasedRenderer.Rule(None)
        for name, flt, symbol in rules:
            if flt is None and not chart.show_unstyled:
                continue
            r = QgsRuleBasedRenderer.Rule(symbol, 0, 0, expression(flt) if flt else "", name)
            if flt is None:             # setIsElse(False) would erase the filter
                r.setIsElse(True)
            root.appendChild(r)
        renderer = QgsRuleBasedRenderer(root)
        renderer.setUsingSymbolLevels(levels)
        return renderer

    def by_name(section, name):
        for e in style[section]:
            if e["name"] == name:
                return e
        sys.exit(f"Style: there is no '{name}' in {section}")

    # ---- layers
    areas = vector_layer(f"{gpkg}|layername=multipolygons", "Areas")
    area_icons = vector_layer(f"{gpkg}|layername=multipolygons", "Symbols of areas")
    lines = vector_layer(f"{gpkg}|layername=lines", "Lines")
    bridges = vector_layer(f"{gpkg}|layername=lines|subset=\"bridge\" = 'yes'", "Bridges")
    points = vector_layer(f"{gpkg}|layername=points", "Symbols")

    # boundary relations arrive as areas, not as lines
    boundaries = vector_layer(f"{gpkg}|layername=multipolygons|subset={ADMIN}", "Boundaries")

    if block_rules(style) and areas.fields().indexOf("block_area") < 0:
        sys.exit(f"{gpkg.name} doesn't have the size of the blocks yet: run feuille build without --style-only.")

    def covered_by(area_name):
        """All areas of that kind that touch the object, in one piece. buffer(0) repairs overlaps."""
        return (f"buffer(collect_geometries(overlay_intersects('{areas.id()}', @geometry, "
                f"filter:={rule_filter(by_name('areas', area_name))})), 0)")

    def generated(kind, symbol, text, level):
        g = QgsGeometryGeneratorSymbolLayer.create({"geometryModifier": expression(text), "SymbolType": kind})
        g.setSymbolType(getattr(Qgis.SymbolType, kind))
        g.setSubSymbol(symbol)
        g.setRenderingPass(level)
        return g

    # ---- areas
    def fill(col, level, outline=None):
        s = QgsSimpleFillSymbolLayer(colour(col) if col else QColor(0, 0, 0, 0))
        if not col:
            s.setBrushStyle(Qt.BrushStyle.NoBrush)
        if outline:
            s.setStrokeColor(colour(outline["colour"]))
            s.setStrokeWidth(outline["width"])
        else:
            s.setStrokeStyle(Qt.PenStyle.NoPen)
        s.setRenderingPass(level)
        return s

    def area_symbol(e):
        level, outline = e["level"], e.get("outline")
        own_level = outline and "level" in outline
        parts = [fill(e.get("fill"), level, None if own_level else outline)]
        if "pattern" in e:
            p = e["pattern"]
            svg = HERE / "patterns" / f"{p['svg']}.svg"
            if not svg.is_file():
                sys.exit(f"Style: {e['name']} wants {svg.relative_to(HERE)}, which doesn't exist")
            s = QgsSVGFillSymbolLayer(str(svg), p["size"])
            s.setSvgFillColor(colour(p["colour"]))
            s.setSvgStrokeColor(colour(p["colour"]))
            s.setSubSymbol(no_line())
            s.setRenderingPass(p.get("level", level))
            parts.append(s)
        if "hatch" in e:
            h = e["hatch"]
            s = QgsLinePatternFillSymbolLayer()
            s.setLineAngle(45)
            s.setDistance(h["distance"])
            s.setSubSymbol(QgsLineSymbol([stroke(h["colour"], h["width"], level, cap="flat")]))
            s.setRenderingPass(level)
            parts.append(s)
        if own_level:
            parts.append(stroke(outline["colour"], outline["width"], outline["level"], cap="flat"))
        symbol = QgsFillSymbol(parts)
        if "only on" in e:
            symbol = QgsFillSymbol([generated(
                "Fill", symbol, f"coalesce(intersection(@geometry, {covered_by(e['only on'])}), @geometry)", level)])
        return symbol

    # ---- icons, for points and areas alike
    icons = style["icons"]
    try:            # from the project's folder, so the two can be moved together
        to_icons = "@project_folder || '/" + Path(os.path.relpath(HERE / "icons", chart.folder)).as_posix()
    except ValueError:                                          # on another Windows drive
        to_icons = "'" + (HERE / "icons").as_posix()
    icon_file = ("array_first(array_filter(array_foreach(array(" + ", ".join(f"'{k}'" for k in icons["keys"]) + "), "
                 f"{to_icons}/' || @element || '/' || coalesce(attribute(@feature, @element), '')"
                 " || '.svg'), file_exists(@element)))")
    left_out = f"coalesce({tag_filter(icons['leave out'])}, false)" if icons.get("leave out") else "false"
    other_icons = "".join(f" WHEN {rule_filter(x)} THEN {to_icons}/{x['icon']}.svg'" for x in icons["exceptions"] if "icon" in x)
    if other_icons:
        icon_file = f"(CASE{other_icons} ELSE {icon_file} END)"
    has_icon = f"({icon_file} IS NOT NULL AND NOT {left_out})"

    def icon_symbol():
        def choose(what, show):
            usual = icons.get(what, False)
            cases = "".join(f" WHEN {rule_filter(x)} THEN {show(x.get(what, usual))}" for x in icons["exceptions"])
            return f"CASE{cases} ELSE {show(usual)} END" if cases else show(usual)

        def rgb(c):
            return f"'{colour(c).name()}'"

        disc = QgsSimpleMarkerSymbolLayer()             # a circle, unless told otherwise
        disc.setStrokeWidth(0.18)
        data_defined(disc, QgsSymbolLayer.Property.StrokeStyle, choose("ring", lambda r: "'solid'" if r else "'no'"))
        data_defined(disc, QgsSymbolLayer.Property.StrokeColor, choose("colour", rgb))
        disc.setColor(QColor(255, 255, 255, 205))
        disc.setSize(icons["disc"])
        data_defined(disc, QgsSymbolLayer.Property.Size, choose("disc", str))
        first = next((HERE / "icons").glob("*/*.svg"))
        svg = QgsSvgMarkerSymbolLayer(str(first), icons["size"])
        svg.setFillColor(colour(icons["colour"]))
        svg.setStrokeWidth(0)
        data_defined(svg, QgsSymbolLayer.Property.Name, icon_file)
        data_defined(svg, QgsSymbolLayer.Property.Size, choose("size", str))
        data_defined(svg, QgsSymbolLayer.Property.FillColor, choose("colour", rgb))
        return QgsMarkerSymbol([disc, svg])

    areas.setRenderer(rule_renderer(
        [(e["name"], rule_filter(e), area_symbol(e)) for e in style["areas"]]
        + [("Site with an icon", has_icon, QgsFillSymbol([fill(None, 29, {"colour": "#888888", "width": 0.12})])),
           ("Boundary relation", ADMIN, QgsFillSymbol([fill(None, 0)])),    # drawn by its own layer
           ("Left out", left_out, QgsFillSymbol([fill(None, 0)])),
           ("NOT STYLED YET", None, QgsFillSymbol([fill("#ffb3e0", 90, {"colour": PINK, "width": 0.4})]))]))

    centroid = QgsCentroidFillSymbolLayer()
    centroid.setSubSymbol(icon_symbol())
    centroid.setPointOnSurface(True)
    centroid.setPointOnAllParts(False)
    area_icons.setRenderer(rule_renderer([("Icon", has_icon, QgsFillSymbol([centroid]))]))

    # ---- boundaries: the outlines of the relations, the tinted bands half transparent
    boundaries.setRenderer(rule_renderer(
        [(e["name"], rule_filter(e), QgsFillSymbol(
            [stroke(s["colour"], s["width"], s["level"], s.get("dash"), s.get("cap"),
                    opacity=1.0 if s.get("dash") else 0.5) for s in e["strokes"]]))
         for e in style["lines"] if is_boundary(e)]))

    # ---- lines
    def road_symbol(e, rank):
        edge = stroke(e.get("edge colour", "#000000"), e["width"] + e["edge"], 10 + rank, cap="flat")
        data_defined(edge, QgsSymbolLayer.Property.StrokeStyle, "if(\"tunnel\" = 'yes', 'dash', 'solid')")
        top = stroke(e["colour"], e["width"], 20 + rank)
        data_defined(top, QgsSymbolLayer.Property.StrokeColor,
                     f"if(\"tunnel\" = 'yes', '#ffffff', '{colour(e['colour']).name()}')")
        return QgsLineSymbol([edge, top])

    def road_bridge(e, rank):
        dark, w = e.get("edge colour", "#000000"), e["width"]
        return QgsLineSymbol([stroke(dark, w + 0.7, 30, cap="flat"), stroke("#ffffff", w + 0.42, 31, cap="flat"),
                              stroke(dark, w + e["edge"], 32, cap="flat"), stroke(e["colour"], w, 40 + rank)])

    def route_strokes(e, level=None):
        """In the colours of the route relations. Where lines with different colours share a way,
        the colours take turns along it: one dashed stroke for each, moved along by its turn."""
        fields = route_colours(e)
        found = "string_to_array(coalesce(" + ", ".join(f"try(\"{f}\")" for f in fields) + ", 'none'), ';')"
        most = max([1] + [len(f[c].split(";")) for c in fields for f in lines.getFeatures(f'"{c}" IS NOT NULL')])
        count, parts = f"array_length({found})", []
        for s in e["strokes"]:
            own, opacity = colour(s["colour"]).name(), s.get("opacity", 1.0)
            on, off = s.get("dash") or (e["alternate"], 0)
            for turn in range(-1, most if most > 1 else 0):         # -1: the only colour here
                one = turn < 0
                part = stroke(s["colour"], s["width"], level or s["level"], s.get("dash") if one else [on, off],
                              s.get("cap"), opacity)
                this = f"array_get({found}, {max(turn, 0)})"
                data_defined(part, QgsSymbolLayer.Property.StrokeColor,
                             f"set_color_part(if({this} = 'none', '{own}', {this}), 'alpha', {round(opacity * 255)})")
                data_defined(part, QgsSymbolLayer.Property.LayerEnabled,
                             f"{count} = 1" if one else f"{count} > {max(turn, 1)}")
                if not one:
                    data_defined(part, QgsSymbolLayer.Property.CustomDash,
                                 f"'{on};' || ({count} * {on + off} - {on})")
                    data_defined(part, QgsSymbolLayer.Property.DashPatternOffset, str(turn * (on + off)))
                parts.append(part)
        return QgsLineSymbol(parts)

    def line_symbol(e):
        if e.get("hidden"):
            return no_line()
        if "alternate" in e:
            return route_strokes(e)
        parts = [stroke(s["colour"], s["width"], s["level"], s.get("dash"), s.get("cap"), s.get("opacity", 1.0))
                 for s in e["strokes"]]
        if "width in metres" in e:
            narrowest = min(s["width"] for s in e["strokes"])
            for part, s in zip(parts, e["strokes"]):
                data_defined(part, QgsSymbolLayer.Property.StrokeWidth,
                             f"coalesce(to_real(regexp_substr(\"width\", '([0-9.]+)')), {e['width in metres']})"
                             f" * 1000 / {poster['scale']} + {s['width'] - narrowest:.3f}")
        symbol = QgsLineSymbol(parts)
        if "hidden under" in e:
            symbol = QgsLineSymbol([generated(
                "Line", symbol, f"coalesce(difference(@geometry, {covered_by(e['hidden under'])}), @geometry)",
                e["strokes"][0]["level"])])
        return symbol

    def line_bridge(e):
        if e["bridge"] is True:         # lies on a road: above the road's own bridge, below the railway's
            return route_strokes(e, 50)
        dark, light = e["bridge"]
        return QgsLineSymbol(
            [stroke("#000000", dark, 60, cap="flat"), stroke("#ffffff", light, 60, cap="flat")]
            + [stroke(s["colour"], s["width"], 61 + i, s.get("dash"), s.get("cap")) for i, s in enumerate(e["strokes"])])

    roads = [(e, len(style["roads"]) - i) for i, e in enumerate(style["roads"])]
    lines.setRenderer(rule_renderer(
        [(e["name"], rule_filter(e), road_symbol(e, rank)) for e, rank in roads]
        + [(e["name"], rule_filter(e), line_symbol(e)) for e in style["lines"] if not is_boundary(e)]
        + [("NOT STYLED YET", None, QgsLineSymbol([stroke(PINK, 0.8, 90)]))]))
    bridges.setRenderer(rule_renderer(
        [(e["name"], rule_filter(e), road_bridge(e, rank)) for e, rank in roads]
        + [(e["name"], tag_filter(e["tags"]), line_bridge(e)) for e in style["lines"] if "bridge" in e and not e.get("hidden")]))

    # ---- points
    def dot(e):
        outline = e.get("outline")
        s = QgsMarkerSymbol.createSimple({
            "name": e.get("shape", "circle"), "size": str(e.get("size", 1)),
            "color": colour(e.get("colour", "#ffffff")).name(),
            **({"outline_color": colour(outline["colour"]).name(), "outline_width": str(outline["width"])}
               if outline else {"outline_style": "no"})})
        if e.get("hidden"):
            s.setOpacity(0)
        return s

    plain = " OR ".join(tag_filter(e["tags"]) for e in style["points"] if e.get("instead of icon"))
    not_plain = f" AND NOT coalesce({plain}, false)" if plain else ""
    points.setRenderer(rule_renderer(
        [("Icon", has_icon + not_plain, icon_symbol())]
        + [(e["name"], f"({rule_filter(e)}) AND NOT {left_out}", dot(e)) for e in style["points"]]
        + [("Left out", left_out, dot({"hidden": True}))]
        + [("NOT STYLED YET", None, dot({"colour": PINK, "size": 2.5}))]))

    # ---- text
    def font_family(name):
        """The first font of the list in the style that this computer has."""
        wanted = style["fonts"][name]
        wanted = wanted if isinstance(wanted, list) else [wanted]
        return next((f for f in wanted if f in installed), wanted[-1])

    installed = set(QFontDatabase.families() if QT_VERSION >= 0x060000 else QFontDatabase().families())
    if font_family("names") not in installed:
        print(f"The font {font_family('names')} isn't installed, so the names will look different.")

    def text_format(size, col="ink", font="sans", bold=False, italic=False, halo=0.0, halo_opacity=0.92, spacing=0.0):
        f = QFont(font_family(font))
        f.setBold(bold)
        f.setItalic(italic)
        if spacing:
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
        t = QgsTextFormat()
        t.setFont(f)
        t.setSize(size)
        t.setSizeUnit(Qgis.RenderUnit.Points)
        t.setColor(colour(col))
        b = QgsTextBufferSettings()
        b.setEnabled(halo > 0)
        b.setSize(halo)
        b.setColor(colour("#ffffff", halo_opacity))
        b.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        t.setBuffer(b)
        return t

    def label(e):
        size, by_area = e["size"], isinstance(e["size"], list)
        s = QgsPalLayerSettings()
        t = text_format(size[0] if by_area else size, e.get("colour", "ink"), e.get("font", "names"),
                        e.get("bold", False), e.get("italic", False), e.get("halo", 0), spacing=e.get("spacing", 0))
        text = f'"{e.get("text", "name")}"'
        if e.get("upper"):
            text = f"upper({text})"
        if "second line" in e:
            text += f" || coalesce('\\n' || \"{e['second line']}\", '')"
        s.fieldName, s.isExpression = expression(text), True
        s.priority = 5
        props = s.dataDefinedProperties()
        props.setProperty(QgsPalLayerSettings.Property.Priority, QgsProperty.fromExpression(str(e["priority"])))
        if by_area:
            props.setProperty(QgsPalLayerSettings.Property.Size, QgsProperty.fromExpression(expression(
                f"scale_linear(ln(area(transform($geometry, 'EPSG:4326', '{chart.crs}'))), 9, 16, "
                f"{size[0]}, {size[1]})")))
        elif "exceptions" in e:
            cases = " ".join("WHEN \"name\" = {} THEN {}".format(QgsExpression.quotedString(n), v)
                             for n, v in e["exceptions"].items())
            props.setProperty(QgsPalLayerSettings.Property.Size,
                              QgsProperty.fromExpression(expression(f"CASE {cases} ELSE {size} END")))
        s.setDataDefinedProperties(props)
        s.dist = e.get("distance", 0)
        s.repeatDistance = e.get("repeat", 0)
        on_line = s.lineSettings()
        place = "shield" if "shield" in e else e["place"]
        if place == "over":
            s.placement = Qgis.LabelPlacement.OverPoint
        elif place == "around":
            s.placement = Qgis.LabelPlacement.OrderedPositionsAroundPoint
        elif place == "inside":
            s.placement = Qgis.LabelPlacement.Horizontal
            s.multilineAlign = Qgis.LabelMultiLineAlignment.Center
        elif place == "along":
            s.placement = Qgis.LabelPlacement.Curved
            on_line.setPlacementFlags(Qgis.LabelLinePlacementFlag.AboveLine)
            on_line.setMergeLines(True)
            s.dist = 0.6
        elif place == "shield":
            s.placement = Qgis.LabelPlacement.Horizontal
            on_line.setMergeLines(True)
            thin = s.thinningSettings()
            thin.setAllowDuplicateRemoval(True)
            thin.setMinimumDistanceToDuplicate(35)
            s.setThinningSettings(thin)
            b = QgsTextBackgroundSettings()
            b.setEnabled(True)
            b.setType(QgsTextBackgroundSettings.ShapeType.ShapeRectangle)
            b.setSizeType(QgsTextBackgroundSettings.SizeType.SizeBuffer)
            b.setSize(QSizeF(0.7, 0.35))
            b.setRadii(QSizeF(0.6, 0.6))
            b.setFillSymbol(QgsFillSymbol.createSimple({
                "color": colour(e["shield"]["fill"]).name(), "outline_color": colour(e["shield"]["edge"]).name(),
                "outline_width": "0.15"}))
            t.setBackground(b)
        else:
            sys.exit(f"Style: label '{e['name']}': place can be over, around, inside or along, not '{place}'")
        s.setLineSettings(on_line)
        if place in ("over", "around", "inside"):
            s.autoWrapLength = 16
        s.setFormat(t)
        return s

    def set_labels(layer, entries, never=""):
        root, seen = QgsRuleBasedLabeling.Rule(None), [never] if never else []
        for e in entries:
            if e.get("others"):
                flt = f"NOT coalesce({' OR '.join(seen)}, false)"
            else:
                flt = f"({rule_filter(e)}) AND NOT coalesce({never or 'false'}, false)"
                seen.append(f"({rule_filter(e)})")
            root.appendChild(QgsRuleBasedLabeling.Rule(label(e), 0, 0, expression(flt), e["name"]))
        layer.setLabeling(QgsRuleBasedLabeling(root))
        layer.setLabelsEnabled(True)

    def nameless(section, *more):
        """What gets no name: left out, "names: no", or without any rule while those are hidden."""
        out = [f"({x})" for x in more if x] + [left_out]
        out += [f"(({rule_filter(e)}) AND NOT {has_icon})" for e in style[section] if e.get("names") is False]
        if not chart.show_unstyled:
            known = " OR ".join([has_icon, *(f"({rule_filter(e)})" for e in style[section])])
            out.append(f"NOT coalesce({known}, false)")
        return " OR ".join(out)

    set_labels(points, style["labels"]["points"], never=nameless("points", plain))
    set_labels(areas, style["labels"]["areas"], never=nameless("areas", ADMIN))
    set_labels(lines, style["labels"]["lines"])

    # ---- relief
    def label_contours(layer, lb, which, name):
        s = QgsPalLayerSettings()
        s.fieldName, s.isExpression, s.priority = 'abs(round("elev"))', True, 1
        s.setFormat(text_format(lb["size"], lb["colour"], halo=lb["halo"], halo_opacity=0.78))
        s.placement = Qgis.LabelPlacement.Curved
        on_line = s.lineSettings()
        on_line.setPlacementFlags(Qgis.LabelLinePlacementFlag.OnLine)
        s.setLineSettings(on_line)
        s.repeatDistance = lb["repeat"]
        root = QgsRuleBasedLabeling.Rule(None)
        root.appendChild(QgsRuleBasedLabeling.Rule(
            s, 0, 0, expression(f"{which} AND length(@geometry) > {lb['shortest']}"), name))
        layer.setLabeling(QgsRuleBasedLabeling(root))
        layer.setLabelsEnabled(True)

    relief = []
    contour_file, shade_file = chart.relief / "contours.gpkg", chart.relief / "hillshade.tif"
    contours = None
    if contour_file.exists() and shade_file.exists():
        c = style["relief"]["contours"]
        contours = vector_layer(f"{contour_file}|layername=contours", "Contours")
        every, keep = c["index"]["every"], f"round(\"elev\") > 0 AND length(@geometry) > {c['shortest']}"
        contours.setRenderer(rule_renderer([
            (c[k]["name"], f"round(\"elev\") % {every} {op} 0 AND {keep}",
             QgsLineSymbol([stroke(c["colour"], c[k]["width"], opacity=c[k]["opacity"])]))
            for op, k in (("=", "index"), ("<>", "others"))],
            levels=False))
        label_contours(contours, c["label"], f"round(\"elev\") % {every} = 0", "Heights")

        shade = QgsRasterLayer(str(shade_file), "Hillshade")
        ramp = QgsColorRampShader(0, 255)
        ramp.setColorRampType(Qgis.ShaderInterpolationMethod.Linear)
        ramp.setColorRampItemList([QgsColorRampShader.ColorRampItem(v, colour(col, op))
                                   for v, (col, op) in sorted(style["relief"]["hillshade"].items())])
        shader = QgsRasterShader(0, 255)
        shader.setRasterShaderFunction(ramp)
        shade.setRenderer(QgsSingleBandPseudoColorRenderer(shade.dataProvider(), 1, shader))
        shade.resampleFilter().setZoomedInResampler(QgsBilinearRasterResampler())
        shade.resampleFilter().setZoomedOutResampler(QgsBilinearRasterResampler())
        relief = [shade, contours]
    elif chart.elevation:
        print("No relief yet: run feuille relief once, then this again.")

    # ---- the sea, under the areas: so the traced coastline cuts it off, not the coarse grid
    sea, open_sea = [], "sea"
    depth_file = chart.relief / "depth.gpkg"
    if chart.seabed and depth_file.exists():
        d = style["relief"]["depth"]
        tints = sorted(d["tints"], key=lambda t: t["from"])
        open_sea = tints[-1]["colour"]
        bands = vector_layer(f"{depth_file}|layername=bands", "Sea depth")
        rules = []
        for t, deeper in zip(tints, tints[1:] + [None]):
            top, end = t["from"], deeper and deeper["from"]
            limits = ([f"round(\"high\") <= {-top}"] if top else []) + ([f"round(\"high\") > {-end}"] if end else [])
            rules.append((f"Sea, {top} to {end} m deep" if end else f"Sea, deeper than {top} m",
                          " AND ".join(limits) or "true",
                          # the thin outline closes the seams between the bands
                          QgsFillSymbol([fill(t["colour"], 0, {"colour": t["colour"], "width": 0.1})])))
        bands.setRenderer(rule_renderer(rules, levels=False))
        depths = vector_layer(f"{depth_file}|layername=lines", "Depth contours")
        ln = d["lines"]

        def at(values):
            return "round(\"elev\") IN (" + ", ".join(str(-v) for v in values) + ")"
        depths.setRenderer(rule_renderer(
            [(ln["name"], f"{at(ln['depths'])} AND length(@geometry) > {d['shortest']}",
              QgsLineSymbol([stroke(ln["colour"], ln["width"], opacity=ln["opacity"])]))], levels=False))
        label_contours(depths, d["label"], at(d["label"]["depths"]), "Depths")
        sea = [bands, depths]
    elif chart.seabed:
        print("No sea depths yet: run feuille relief, then this again.")

    for layer in [*sea, areas, *relief, lines, bridges, boundaries, area_icons, points]:       # bottom to top
        project.addMapLayer(layer)

    # ---- the sheet
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName(f"Poster 1:{poster['scale']}")
    project.layoutManager().addLayout(layout)
    layout.pageCollection().page(0).setPageSize(QgsLayoutSize(*poster["page"]))
    layout.renderContext().setDpi(300)

    def put(item, name, x, y, w=None, h=None):
        item.setId(name)
        layout.addLayoutItem(item)
        item.attemptMove(QgsLayoutPoint(x, y, MM))
        if w:
            item.attemptResize(QgsLayoutSize(w, h, MM))
        return item

    frame = poster["map"]
    m = put(QgsLayoutItemMap(layout), "Map", frame["x"], frame["y"], frame["width"], frame["height"])
    extent = QgsRectangle(*chart.extent())
    m.setExtent(extent)
    m.setBackgroundColor(colour(open_sea))
    m.setFrameEnabled(True)
    m.setFrameStrokeWidth(QgsLayoutMeasurement(0.5))
    project.setBackgroundColor(colour(open_sea))
    project.viewSettings().setDefaultViewExtent(QgsReferencedRectangle(extent, project.crs()))

    g = poster["grid"]
    grid = QgsLayoutItemMapGrid("Grid", m)
    grid.setIntervalX(g["every"])
    grid.setIntervalY(g["every"])
    grid.setOffsetX(-g["false origin"] % g["every"])
    grid.setOffsetY(-g["false origin"] % g["every"])
    grid.setLineSymbol(QgsLineSymbol([stroke(g["colour"], g["width"], opacity=g["opacity"])]))
    grid.setAnnotationEnabled(True)
    grid.setAnnotationFormat(Qgis.MapGridAnnotationFormat.CustomFormat if hasattr(Qgis, "MapGridAnnotationFormat")
                             else QgsLayoutItemMapGrid.AnnotationFormat.CustomFormat)
    grid.setAnnotationExpression(f"round((@grid_number + {g['false origin']}) / 1000)")
    grid.setAnnotationTextFormat(text_format(8, g["colour"]))
    grid.setAnnotationFrameDistance(1.5)
    m.grids().addGrid(grid)

    def text_item(name, e, w, h, **fmt):
        item = QgsLayoutItemLabel(layout)
        item.setText(e["text"])
        item.setTextFormat(text_format(e["size"], **fmt))
        item.setMarginX(0)
        item.setMarginY(0)
        put(item, name, e["x"], e["y"], w, h)

    room = poster["legend"]["x"] - 28
    text_item("Title", poster["title"], room, 20, col=poster["title"]["colour"], bold=True, spacing=4)
    text_item("Subtitle", poster["subtitle"], room, 6)
    text_item("Credits", poster["credits"], room, 14, col="#555555")

    bar = QgsLayoutItemScaleBar(layout)
    bar.setStyle("Single Box")
    bar.setLinkedMap(m)
    bar.setUnits(Qgis.DistanceUnit.Kilometers)
    bar.setUnitLabel("km")
    bar.setMapUnitsPerScaleBarUnit(1)
    bar.setUnitsPerSegment(0.5)
    bar.setNumberOfSegments(4)
    bar.setNumberOfSegmentsLeft(0)
    bar.setHeight(2)
    bar.setTextFormat(text_format(9))
    put(bar, "Scale bar", poster["scale bar"]["x"], poster["scale bar"]["y"], 100, 12)

    lg = poster["legend"]
    part = Qgis.LegendComponent if hasattr(Qgis, "LegendComponent") else QgsLegendStyle.Style
    legend = QgsLayoutItemLegend(layout)
    put(legend, "Legend", lg["x"], lg["y"])
    legend.setLinkedMap(m)
    legend.setAutoUpdateModel(False)
    root = legend.model().rootGroup()
    root.clear()
    hidden = {"NOT STYLED YET", "Site with an icon", "Boundary relation", "Left out"} | {
        e["name"] for s in ("areas", "roads", "lines") for e in style[s] if e.get("legend") is False or e.get("hidden")}
    for layer in [lines, boundaries, *([contours] if contours else []), *reversed(sea), areas]:
        node = root.addLayer(layer)
        QgsLegendRenderer.setNodeLegendStyle(node, part.Hidden)
        names = [r.label() for r in layer.renderer().rootRule().children()]
        QgsMapLayerLegendUtils.setLegendNodeOrder(node, [i for i, n in enumerate(names) if n not in hidden])
        legend.model().refreshLayerLegend(node)
    legend.setLegendFilterByMapEnabled(True)          # only what is on the map
    legend.setColumnCount(lg["columns"])
    legend.setSplitLayer(True)
    legend.setEqualColumnWidth(True)
    legend.setColumnSpace(5)
    legend.setSymbolWidth(9)
    legend.setSymbolHeight(4)
    look = legend.style(part.SymbolLabel)
    look.setTextFormat(text_format(lg["size"]))
    look.setMargin(QgsLegendStyle.Side.Left, 2)
    legend.setStyle(part.SymbolLabel, look)
    legend.setBackgroundEnabled(False)
    legend.setResizeToContents(True)
    legend.adjustBoxSize()

    # ---- save
    project.setFilePathStorage(Qgis.FilePathType.Relative)
    if chart.project.exists():
        shutil.copyfile(chart.project, chart.previous)
    if not project.write():
        sys.exit(f"Can't write {chart.project.name}: {project.error()}")
    print(f"{chart.project.name}: made from {chart.file.name}")
