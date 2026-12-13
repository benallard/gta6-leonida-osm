#!/usr/bin/env python3
"""
osm_to_top25.py - render a (fictional) .osm file as a TOP25-style paper map.

    python3 osm_to_top25.py leonida.osm -o leonida_top25.pdf --title "Leonida"

Output: one multi-page vector PDF
    page 1      index (overview of all sheets)
    next pages  one sheet each at 1:25 000, 1 km grid, scale bar, neighbour sheets
    last page   legend (only the symbols actually used in your data)

Frame: input coordinates are lon/lat; they are projected to Web Mercator metres,
which equal game metres when the map sits at lat 0 / lon 0 (see make_gtadb_tiles.sh).
Grid labels show kilometres with a false origin of +16 384 m (so the world
corner is 0/0 and all numbers are positive); change it with --false-origin.

Sheets are whole kilometres, aligned to the grid, so sheet edges are grid lines.

What is understood (standard OSM tagging):
  areas  : natural=water/wood/scrub/heath/wetland/beach/sand/bare_rock,
           landuse=forest/residential/commercial/industrial/farmland/meadow/grass,
           leisure=park/garden, building=*, multipolygon relations,
           aeroway=aerodrome/apron/helipad/taxiway/runway on closed ways
           (also area:aeroway=*), place=island/islet on closed ways/relations
  lines  : highway=*, railway=rail (usage=main/branch), railway=subway (dashed when
           tunnel=yes), waterway=river/stream/canal, aeroway=runway/taxiway,
           boundary=administrative, natural=coastline
  labels : name=* on places (nodes, closed ways and multipolygons alike, so
           place=island / place=islet areas get their label), peaks (ele=*),
           roads, waterways and named areas
Coastline: close your coastline ways into rings; the inside is painted as land and
everything else as sea. Closed place=island / place=islet ways without a coastline tag
are drawn as land too (and switch the sea on). If neither exists, the paper stays white.

Not done: contours (no elevation data), hachures, tree symbols, label curving.

Requires: pip3 install reportlab
"""
import argparse
import math
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict

from reportlab.lib import pagesizes
from reportlab.lib.colors import HexColor
from reportlab.lib.units import mm
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.pdfgen.canvas import FILL_EVEN_ODD

R = 6378137.0
WORLD = 32768.0

# --------------------------------------------------------------------------
# Style tables (edit freely). Colours are hex, widths in mm on paper.
# --------------------------------------------------------------------------
SEA = "#d6ecf8"
LAND = "#ffffff"
GRIDCOL = "#4a78b8"
WATERCOL = "#2f86c8"

AREAS = {   # key: (legend label, fill, outline, outline_mm, z-order)
    "farmland": ("Farmland", "#f8f4de", None, 0, 5),
    "grass": ("Meadow / grass", "#e4f2ca", None, 0, 6),
    "park": ("Park / garden", "#d0e9b6", None, 0, 7),
    "scrub": ("Scrub / heath", "#dce9aa", None, 0, 8),
    "forest": ("Forest", "#b9dc9c", None, 0, 9),
    "wetland": ("Wetland", "#cfe7dc", "#8fc4d8", 0.1, 10),
    "sand": ("Beach / sand", "#f9e9b0", None, 0, 11),
    "rock": ("Bare rock", "#dcd6cf", None, 0, 12),
    "urban": ("Built-up area", "#f2d7c9", None, 0, 13),
    "airfield": ("Airfield", "#e8e4ee", "#9a90ab", 0.15, 14),
    "island": ("Island / islet", LAND, WATERCOL, 0.2, 4),
    "apron": ("Apron", "#d9d9d9", "#8a8a8a", 0.12, 15),
    "taxiway": ("Taxiway (area)", "#bdbdbd", "#6a6a6a", 0.12, 16),
    "runway": ("Runway (area)", "#8c8c8c", "#000000", 0.15, 17),
    "water": ("Water", "#a6d8f2", WATERCOL, 0.12, 20),
    "building": ("Building", "#3c3c3c", None, 0, 30),
}

LINES = {   # key: dict(label, fill, casing, w (mm), dash (mm), z, extra)
    "river": dict(label="River / canal", fill=WATERCOL, casing=None, w=0.5, dash=None, z=40),
    "stream": dict(label="Stream", fill=WATERCOL, casing=None, w=0.2, dash=None, z=41),
    "coast": dict(label="Coastline", fill=WATERCOL, casing=None, w=0.2, dash=None, z=42),
    "taxiway": dict(label="Taxiway", fill="#b8b8b8", casing="#606060", w=0.6, dash=None, z=44),
    "runway": dict(label="Runway", fill="#8c8c8c", casing="#000000", w=1.6, dash=None, z=45),
    "path": dict(label="Path", fill="#000000", casing=None, w=0.2, dash=(0.9, 0.7), z=52),
    "track": dict(label="Track", fill="#000000", casing=None, w=0.3, dash=(1.6, 0.8), z=53),
    "service": dict(label="Service road", fill="#ffffff", casing="#555555", w=0.3, dash=None, z=54),
    "minor": dict(label="Minor road", fill="#ffffff", casing="#000000", w=0.5, dash=None, z=55),
    "tertiary": dict(label="Tertiary road", fill="#fff6b0", casing="#000000", w=0.7, dash=None, z=56),
    "secondary": dict(label="Secondary road", fill="#fbe04a", casing="#000000", w=0.9, dash=None, z=57),
    "primary": dict(label="Primary road", fill="#f7a823", casing="#000000", w=1.1, dash=None, z=58),
    "trunk": dict(label="Trunk road", fill="#f0662d", casing="#000000", w=1.3, dash=None, z=59),
    "motorway": dict(label="Motorway", fill="#e8312a", casing="#000000", w=1.5, dash=None, z=60),
    "rail": dict(label="Railway", fill="#000000", casing=None, w=0.5, dash=None, z=65,
                 extra=("#ffffff", 0.3, (1.8, 1.8))),
    "subway": dict(label="Metro / subway", fill="#7a4a8c", casing=None, w=0.25, dash=None, z=66),
    "subway_tunnel": dict(label="Metro / subway (in tunnel)", fill="#9a7aa8", casing=None, w=0.25,
                          dash=(1.2, 0.9), z=66),
    "boundary": dict(label="Boundary", fill="#8a2be2", casing=None, w=0.3, dash=(2.5, 1.0), z=70),
}
CASING_EXTRA = 0.2      # mm added to a road's width for the casing
INDEX_MIN_Z = 56        # in the index page only draw roads from tertiary up

PLACES = {  # place: (font, size pt, upper, rank, dot)
    "city": ("Helvetica-Bold", 13, True, 1, False),
    "town": ("Helvetica-Bold", 10.5, True, 2, False),
    "village": ("Helvetica-Bold", 8.5, False, 3, True),
    "suburb": ("Helvetica", 7.5, True, 4, False),
    "quarter": ("Helvetica", 7, True, 4, False),
    "neighbourhood": ("Helvetica", 6.5, False, 5, False),
    "hamlet": ("Helvetica", 7.5, False, 4, True),
    "locality": ("Helvetica-Oblique", 6.5, False, 5, False),
    "isolated_dwelling": ("Helvetica", 6, False, 5, True),
    "island": ("Helvetica-Oblique", 8, False, 3, False),
    "islet": ("Helvetica-Oblique", 6.5, False, 4, False),
    "bay": ("Helvetica-Oblique", 8.5, False, 2, False),
    "sea": ("Helvetica-Oblique", 10, False, 2, False),
    "ocean": ("Helvetica-Oblique", 11, False, 1, False),
}
WATER_PLACES = {"bay", "sea", "ocean", "strait"}


# --------------------------------------------------------------------------
# OSM loading
# --------------------------------------------------------------------------
def merc(lon, lat):
    return R * math.radians(lon), R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def tags_of(el):
    return {t.get("k"): t.get("v") for t in el.findall("tag")}


def area_key(t):
    if t.get("building") not in (None, "no"):
        return "building"
    nat, lu, le = t.get("natural"), t.get("landuse"), t.get("leisure")
    if nat == "water" or t.get("waterway") == "riverbank" or lu in ("reservoir", "basin"):
        return "water"
    if nat == "wood" or lu == "forest":
        return "forest"
    if nat in ("scrub", "heath"):
        return "scrub"
    if nat == "wetland":
        return "wetland"
    if nat in ("beach", "sand"):
        return "sand"
    if nat in ("bare_rock", "scree", "rock"):
        return "rock"
    if lu in ("residential", "commercial", "retail", "industrial", "construction", "garages"):
        return "urban"
    if lu in ("farmland", "farm", "orchard", "vineyard"):
        return "farmland"
    if le in ("park", "garden"):
        return "park"
    if lu in ("meadow", "grass", "village_green", "recreation_ground", "cemetery") or nat == "grassland":
        return "grass"
    aw = t.get("aeroway") or t.get("area:aeroway")
    if aw == "runway":
        return "runway"
    if aw == "taxiway":
        return "taxiway"
    if aw in ("apron", "helipad"):
        return "apron"
    if aw == "aerodrome":
        return "airfield"
    if t.get("place") in ("island", "islet"):
        return "island"
    return None


def line_key(t):
    hw = t.get("highway")
    if hw:
        hw = hw.replace("_link", "")
        if hw in ("motorway", "trunk", "primary", "secondary", "tertiary"):
            return hw
        if hw in ("unclassified", "residential", "living_street", "road"):
            return "minor"
        if hw == "service":
            return "service"
        if hw == "track":
            return "track"
        if hw in ("path", "footway", "bridleway", "cycleway", "steps", "pedestrian"):
            return "path"
        return None
    rw = t.get("railway")
    if rw == "subway":
        return "subway_tunnel" if t.get("tunnel") in ("yes", "true", "1") else "subway"
    if rw in ("rail", "light_rail", "narrow_gauge"):
        return "rail"
    ww = t.get("waterway")
    if ww in ("river", "canal"):
        return "river"
    if ww in ("stream", "ditch", "drain"):
        return "stream"
    if t.get("aeroway") == "runway":
        return "runway"
    if t.get("aeroway") == "taxiway":
        return "taxiway"
    if t.get("boundary") == "administrative":
        return "boundary"
    return None


def assemble(segs):
    """Join node-id lists end to end. Returns (closed rings, leftover open lines)."""
    segs = [list(s) for s in segs if len(s) > 1]
    rings, open_ = [], []
    while segs:
        cur = segs.pop()
        while True:
            if cur[0] == cur[-1] and len(cur) >= 4:
                rings.append(cur)
                break
            for i, s in enumerate(segs):
                if s[0] == cur[-1]:
                    cur = cur + s[1:]
                elif s[-1] == cur[-1]:
                    cur = cur + s[::-1][1:]
                elif s[-1] == cur[0]:
                    cur = s[:-1] + cur
                elif s[0] == cur[0]:
                    cur = s[::-1][:-1] + cur
                else:
                    continue
                segs.pop(i)
                break
            else:
                open_.append(cur)
                break
    return rings, open_


class Feat:
    __slots__ = ("kind", "key", "rings", "pts", "name", "bbox", "tags")

    def __init__(self, kind, key, rings=None, pts=None, name=None, tags=None):
        self.kind, self.key, self.rings, self.pts, self.name, self.tags = kind, key, rings, pts, name, tags or {}
        allp = [p for r in rings for p in r] if rings else (pts or [])
        if not allp:
            self.bbox = (0.0, 0.0, 0.0, 0.0)
            return
        xs, ys = [p[0] for p in allp], [p[1] for p in allp]
        self.bbox = (min(xs), min(ys), max(xs), max(ys))


def label_point_poly(outer, inners=()):
    """Point inside `outer` and outside every ring in `inners`: the centroid if it qualifies,
    else the nearest qualifying point of a 7x7 grid, else the bbox centre."""
    cx, cy = ring_centroid(outer)
    xs, ys = [p[0] for p in outer], [p[1] for p in outer]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    grid = [(x0 + (i + 0.5) / 7 * (x1 - x0), y0 + (j + 0.5) / 7 * (y1 - y0))
            for i in range(7) for j in range(7)]
    grid.sort(key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
    for x, y in [(cx, cy)] + grid:
        if point_in_ring(x, y, outer) and not any(point_in_ring(x, y, h) for h in inners):
            return x, y
    return (x0 + x1) / 2, (y0 + y1) / 2


def label_point(pts, closed=True):
    """A point to hang a label on: inside a closed ring, else the middle vertex."""
    if closed and len(pts) >= 4:
        return label_point_poly(pts)
    return pts[len(pts) // 2]


def load(path):
    root = ET.parse(path).getroot()
    nodes, points = {}, []
    for n in root.findall("node"):
        if n.get("action") == "delete" or n.get("lat") is None:
            continue
        xy = merc(float(n.get("lon")), float(n.get("lat")))
        nodes[n.get("id")] = xy
        tg = tags_of(n)
        if tg:
            points.append((xy, tg))
    ways = {}
    for w in root.findall("way"):
        if w.get("action") == "delete":
            continue
        ways[w.get("id")] = ([nd.get("ref") for nd in w.findall("nd")], tags_of(w))

    feats, skip = [], set()

    for r in root.findall("relation"):
        if r.get("action") == "delete":
            continue
        tg = tags_of(r)
        if tg.get("type") != "multipolygon":
            continue
        outer = [m.get("ref") for m in r.findall("member") if m.get("type") == "way" and m.get("role") in ("outer", "")]
        inner = [m.get("ref") for m in r.findall("member") if m.get("type") == "way" and m.get("role") == "inner"]
        rt = {k: v for k, v in tg.items() if k != "type"}
        if not rt and outer and outer[0] in ways:
            rt = ways[outer[0]][1]
            skip.update(outer)
        ro, _ = assemble([ways[o][0] for o in outer if o in ways])
        ri, _ = assemble([ways[i][0] for i in inner if i in ways])
        outer_r = [[nodes[n] for n in ring if n in nodes] for ring in ro]
        inner_r = [[nodes[n] for n in ring if n in nodes] for ring in ri]
        outer_r = [x for x in outer_r if len(x) >= 4]
        inner_r = [x for x in inner_r if len(x) >= 4]
        rings = outer_r + inner_r
        if not outer_r:
            continue
        if rt.get("place") in PLACES and rt.get("name"):
            points.append((label_point_poly(max(outer_r, key=len), inner_r), rt))
        key = area_key(rt)
        if key:
            feats.append(Feat("area", key, rings=rings, name=rt.get("name"), tags=rt))

    coast = []
    for wid, (refs, tg) in ways.items():
        if wid in skip:
            continue
        pts = [nodes[n] for n in refs if n in nodes]
        if len(pts) < 2:
            continue
        closed = refs[0] == refs[-1] and len(pts) >= 4
        if tg.get("place") in PLACES and tg.get("name"):
            points.append((label_point(pts, closed), tg))
        if tg.get("natural") == "coastline":
            coast.append(refs)
            continue
        ak, lk = area_key(tg), line_key(tg)
        if ak and (closed or tg.get("area") == "yes"):
            feats.append(Feat("area", ak, rings=[pts], name=tg.get("name"), tags=tg))
        elif lk:
            feats.append(Feat("line", lk, pts=pts, name=tg.get("name"), tags=tg))

    crings, copen = assemble(coast)

    def lonlat(p):
        return math.degrees(p[0] / R), math.degrees(2 * math.atan(math.exp(p[1] / R)) - math.pi / 2)
    if coast:
        print(f"Coastline: {len(coast)} way(s) -> {len(crings)} closed ring(s), {len(copen)} open piece(s)",
              file=sys.stderr)
        for o in copen[:10]:
            ends = [nodes[o[0]], nodes[o[-1]]] if o[0] in nodes and o[-1] in nodes else []
            for p in ends:
                lo, la = lonlat(p)
                print(f"  open end near lon {lo:.5f}, lat {la:.5f}  (game x {p[0]:.0f}, y {p[1]:.0f})",
                      file=sys.stderr)
    land = [[nodes[n] for n in ring if n in nodes] for ring in crings]
    land = [x for x in land if len(x) >= 4]
    for o in copen:
        pts = [nodes[n] for n in o if n in nodes]
        if len(pts) >= 2:
            feats.append(Feat("line", "coast", pts=pts))
    if copen:
        print(f"WARNING: {len(copen)} open coastline piece(s); close them into rings to get a sea fill",
              file=sys.stderr)
    if land:
        landfeat = Feat("land", "land", rings=land)
    elif any(f.key == "island" for f in feats):
        landfeat = Feat("land", "land", rings=[])      # no mainland ring: sea on, islands are the land
    else:
        landfeat = None
    return feats, landfeat, points


# --------------------------------------------------------------------------
# View / drawing helpers
# --------------------------------------------------------------------------
class View:
    def __init__(self, x0, y0, x1, y1, k, ox, oy):
        self.x0, self.y0, self.x1, self.y1, self.k, self.ox, self.oy = x0, y0, x1, y1, k, ox, oy
        self.fw, self.fh = (x1 - x0) * k, (y1 - y0) * k

    def mm(self, x, y):
        return self.ox + (x - self.x0) * self.k, self.oy + (y - self.y0) * self.k

    def pt(self, x, y):
        a, b = self.mm(x, y)
        return a * mm, b * mm

    def hits(self, bb, pad_m):
        return not (bb[2] < self.x0 - pad_m or bb[0] > self.x1 + pad_m or
                    bb[3] < self.y0 - pad_m or bb[1] > self.y1 + pad_m)

    def inside_mm(self, x, y, inset=0.8):
        return (self.ox + inset <= x <= self.ox + self.fw - inset and
                self.oy + inset <= y <= self.oy + self.fh - inset)


def path_of(c, pts, close=False):
    p = c.beginPath()
    p.moveTo(*pts[0])
    for q in pts[1:]:
        p.lineTo(*q)
    if close:
        p.close()
    return p


def stroke_pts(c, pts, width_mm, color, dash=None):
    c.setStrokeColor(HexColor(color))
    c.setLineWidth(width_mm * mm)
    c.setLineCap(1)
    c.setLineJoin(1)
    c.setDash([d * mm for d in dash] if dash else [], 0)
    c.drawPath(path_of(c, pts), stroke=1, fill=0)


def draw_line_style(c, pts, key, wscale=1.0, casing=True):
    st = LINES[key]
    if casing and st["casing"]:
        stroke_pts(c, pts, (st["w"] + CASING_EXTRA) * wscale, st["casing"])
    stroke_pts(c, pts, st["w"] * wscale, st["fill"], st["dash"])
    if "extra" in st:
        col, w, dash = st["extra"]
        stroke_pts(c, pts, w * wscale, col, dash)


def draw_area_group(c, feats, v, key, wscale=1.0):
    _, fill, outline, ow, _ = AREAS[key]
    c.setFillColor(HexColor(fill))
    if outline:
        c.setStrokeColor(HexColor(outline))
        c.setLineWidth(max(ow * wscale, 0.1) * mm)
        c.setLineJoin(1)
        c.setDash([], 0)
    for f in feats:
        p = c.beginPath()
        for ring in f.rings:
            pts = [v.pt(x, y) for x, y in ring]
            p.moveTo(*pts[0])
            for q in pts[1:]:
                p.lineTo(*q)
            p.close()
        c.drawPath(p, stroke=1 if outline else 0, fill=1, fillMode=FILL_EVEN_ODD)


def text_w_mm(text, font, size, cs=0.0):
    return (stringWidth(text, font, size) + cs * max(len(text) - 1, 0)) / mm


def draw_text(c, x, y, text, font, size, color="#000000", angle=0.0, anchor="c", halo=True, cs=0.0):
    """x,y in page mm. Returns the axis-aligned bounding box (mm) of the text."""
    w = text_w_mm(text, font, size, cs)
    h = size * 0.75 / mm
    off = {"c": -w / 2, "l": 0.0, "r": -w}[anchor]
    c.saveState()
    c.translate(x * mm, y * mm)
    c.rotate(angle)
    if halo:
        # stroke-only pass in its own graphics state: the text render mode persists
        # across BT/ET, so it must be reset before the fill pass.
        c.saveState()
        t = c.beginText()
        t.setTextOrigin(off * mm, -h * mm / 3)
        t.setFont(font, size)
        t.setCharSpace(cs)
        t.setTextRenderMode(1)
        c.setStrokeColor(HexColor("#ffffff"))
        c.setLineWidth(size * 0.28)
        c.setLineJoin(1)
        t.textOut(text)
        c.drawText(t)
        c.restoreState()
    t = c.beginText()
    t.setTextOrigin(off * mm, -h * mm / 3)
    t.setFont(font, size)
    t.setCharSpace(cs)
    c.setFillColor(HexColor(color))
    t.textOut(text)
    c.drawText(t)
    c.restoreState()
    a = math.radians(angle)
    xs, ys = [], []
    for dx, dy in ((off, -h / 2), (off + w, -h / 2), (off, h / 2), (off + w, h / 2)):
        xs.append(x + dx * math.cos(a) - dy * math.sin(a))
        ys.append(y + dx * math.sin(a) + dy * math.cos(a))
    return (min(xs), min(ys), max(xs), max(ys))


class Labeler:
    def __init__(self):
        self.boxes = []

    def free(self, b, pad=0.4):
        return not any(not (b[2] + pad < o[0] or b[0] - pad > o[2] or b[3] + pad < o[1] or b[1] - pad > o[3])
                       for o in self.boxes)

    def add(self, b):
        self.boxes.append(b)


def resample(pts, step=1.2):
    out = [pts[0]]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / step))
        for i in range(1, n + 1):
            out.append((x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n))
    return out


def label_along(c, lab, v, pts_mm, text, font, size, color, cs=0.0):
    """Place text along the straightest stretch of the polyline that is long enough and inside."""
    w = text_w_mm(text, font, size, cs) + 1.5
    h = size * 0.75 / mm
    rp = resample(pts_mm)
    ok = [v.inside_mm(x, y, 1.0 + h) for x, y in rp]
    best = None
    step = 2
    for i in range(0, len(rp) - 2, step):
        # extend j until path length >= w
        acc, j = 0.0, i
        while j + 1 < len(rp) and acc < w:
            acc += math.hypot(rp[j + 1][0] - rp[j][0], rp[j + 1][1] - rp[j][1])
            j += 1
        if acc < w or not all(ok[i:j + 1]):
            continue
        (xa, ya), (xb, yb) = rp[i], rp[j]
        cl = math.hypot(xb - xa, yb - ya)
        if cl < 0.85 * w:
            continue
        dev = max(abs((xb - xa) * (ya - y) - (xa - x) * (yb - ya)) / cl for x, y in rp[i:j + 1])
        if dev > h * 0.6:
            continue
        mx, my = (xa + xb) / 2, (ya + yb) / 2
        ang = math.degrees(math.atan2(yb - ya, xb - xa))
        if ang > 90:
            ang -= 180
        elif ang < -90:
            ang += 180
        a = math.radians(ang)
        corners = [(mx + dx * math.cos(a) - dy * math.sin(a), my + dx * math.sin(a) + dy * math.cos(a))
                   for dx, dy in ((-w / 2, -h / 2), (w / 2, -h / 2), (-w / 2, h / 2), (w / 2, h / 2))]
        bb = (min(p[0] for p in corners), min(p[1] for p in corners),
              max(p[0] for p in corners), max(p[1] for p in corners))
        if not lab.free(bb):
            continue
        score = dev
        if best is None or score < best[0]:
            best = (score, mx, my, ang)
    if best is None:
        return False
    _, mx, my, ang = best
    bb = draw_text(c, mx, my, text, font, size, color, angle=ang, cs=cs)
    lab.add(bb)
    return True


def ring_centroid(ring):
    a = cx = cy = 0.0
    for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
        cr = x0 * y1 - x1 * y0
        a += cr
        cx += (x0 + x1) * cr
        cy += (y0 + y1) * cr
    if abs(a) < 1e-9:
        xs, ys = [p[0] for p in ring], [p[1] for p in ring]
        return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    return cx / (3 * a), cy / (3 * a)


def point_in_ring(x, y, ring):
    inside = False
    for (x0, y0), (x1, y1) in zip(ring, ring[1:]):
        if (y0 > y) != (y1 > y) and x < (x1 - x0) * (y - y0) / (y1 - y0) + x0:
            inside = not inside
    return inside


# --------------------------------------------------------------------------
# Map body (fills + lines)
# --------------------------------------------------------------------------
def draw_body(c, feats, landfeat, v, index=False):
    wscale = 0.3 if index else 1.0
    pad = 3.0 / v.k
    c.saveState()
    clip = c.beginPath()
    clip.rect(v.ox * mm, v.oy * mm, v.fw * mm, v.fh * mm)
    c.clipPath(clip, stroke=0, fill=0)

    if landfeat:
        c.setFillColor(HexColor(SEA))
        c.rect(v.ox * mm, v.oy * mm, v.fw * mm, v.fh * mm, stroke=0, fill=1)
        if landfeat.rings and v.hits(landfeat.bbox, pad):
            p = c.beginPath()
            for ring in landfeat.rings:
                pts = [v.pt(x, y) for x, y in ring]
                p.moveTo(*pts[0])
                for q in pts[1:]:
                    p.lineTo(*q)
                p.close()
            c.setFillColor(HexColor(LAND))
            c.setStrokeColor(HexColor(WATERCOL))
            c.setLineWidth((0.12 if index else 0.2) * mm)
            c.setLineJoin(1)
            c.drawPath(p, stroke=1, fill=1, fillMode=FILL_EVEN_ODD)

    vis = [f for f in feats if v.hits(f.bbox, pad)]
    byk = defaultdict(list)
    for f in vis:
        byk[(f.kind, f.key)].append(f)

    for key in sorted(AREAS, key=lambda k: AREAS[k][4]):
        if index and key == "building":
            continue
        g = byk.get(("area", key))
        if g:
            draw_area_group(c, g, v, key, wscale)

    for key in sorted(LINES, key=lambda k: LINES[k]["z"]):
        if index and LINES[key]["z"] >= 50 and LINES[key]["z"] < INDEX_MIN_Z:
            continue
        g = byk.get(("line", key))
        if not g:
            continue
        st = LINES[key]
        if st["casing"] and not index:
            for f in g:
                stroke_pts(c, [v.pt(x, y) for x, y in f.pts], (st["w"] + CASING_EXTRA), st["casing"])
        for f in g:
            pts = [v.pt(x, y) for x, y in f.pts]
            stroke_pts(c, pts, max(st["w"] * wscale, 0.1), st["fill"], st["dash"])
            if "extra" in st and not index:
                col, w, dash = st["extra"]
                stroke_pts(c, pts, w, col, dash)
    c.restoreState()
    return vis


# --------------------------------------------------------------------------
# Grid, labels, furniture
# --------------------------------------------------------------------------
def draw_grid(c, v, fo):
    c.saveState()
    c.setStrokeColor(HexColor(GRIDCOL))
    c.setLineWidth(0.12 * mm)
    c.setDash([], 0)
    e = math.ceil((v.x0 + fo) / 1000.0 - 1e-9)
    while e * 1000.0 - fo <= v.x1 + 1e-6:
        x = v.mm(e * 1000.0 - fo, 0)[0]
        c.line(x * mm, v.oy * mm, x * mm, (v.oy + v.fh) * mm)
        e += 1
    n = math.ceil((v.y0 + fo) / 1000.0 - 1e-9)
    while n * 1000.0 - fo <= v.y1 + 1e-6:
        y = v.mm(0, n * 1000.0 - fo)[1]
        c.line(v.ox * mm, y * mm, (v.ox + v.fw) * mm, y * mm)
        n += 1
    c.restoreState()


def grid_labels(c, v, fo):
    e = math.ceil((v.x0 + fo) / 1000.0 - 1e-9)
    while e * 1000.0 - fo <= v.x1 + 1e-6:
        x = v.mm(e * 1000.0 - fo, 0)[0]
        draw_text(c, x, v.oy - 2.6, str(e), "Helvetica", 6.5, GRIDCOL, halo=False)
        draw_text(c, x, v.oy + v.fh + 2.6, str(e), "Helvetica", 6.5, GRIDCOL, halo=False)
        e += 1
    n = math.ceil((v.y0 + fo) / 1000.0 - 1e-9)
    while n * 1000.0 - fo <= v.y1 + 1e-6:
        y = v.mm(0, n * 1000.0 - fo)[1]
        draw_text(c, v.ox - 2.6, y, str(n), "Helvetica", 6.5, GRIDCOL, angle=90, halo=False)
        draw_text(c, v.ox + v.fw + 2.6, y, str(n), "Helvetica", 6.5, GRIDCOL, angle=90, halo=False)
        n += 1


def draw_labels(c, feats, points, v):
    lab = Labeler()
    c.saveState()
    clip = c.beginPath()
    clip.rect(v.ox * mm, v.oy * mm, v.fw * mm, v.fh * mm)
    c.clipPath(clip, stroke=0, fill=0)
    pad = 6.0 / v.k

    # 1) places and peaks
    items = []
    for (x, y), tg in points:
        if not v.hits((x, y, x, y), pad):
            continue
        if "place" in tg and tg["place"] in PLACES and tg.get("name"):
            items.append((PLACES[tg["place"]][3], x, y, tg, "place"))
        elif tg.get("natural") == "peak" and tg.get("name"):
            items.append((4, x, y, tg, "peak"))
    items.sort(key=lambda t: t[0])
    for _, x, y, tg, kind in items:
        mx, my = v.mm(x, y)
        if not v.inside_mm(mx, my, 1.0):
            continue
        if kind == "peak":
            s = 1.5
            c.setFillColor(HexColor("#000000"))
            p = c.beginPath()
            p.moveTo(mx * mm, (my + s * 0.6) * mm)
            p.lineTo((mx - s / 2) * mm, (my - s * 0.4) * mm)
            p.lineTo((mx + s / 2) * mm, (my - s * 0.4) * mm)
            p.close()
            c.drawPath(p, stroke=0, fill=1)
            txt = tg["name"] + (f" {tg['ele']}" if tg.get("ele") else "")
            bb = draw_text(c, mx + 1.2, my - 0.2, txt, "Helvetica", 6, "#000000", anchor="l")
            lab.add((min(bb[0], mx - s / 2), bb[1], bb[2], max(bb[3], my + s)))
            continue
        font, size, upper, rank, dot = PLACES[tg["place"]]
        txt = tg["name"].upper() if upper else tg["name"]
        water = tg["place"] in WATER_PLACES
        color = WATERCOL if water or tg["place"] in ("island", "islet") and False else "#000000"
        if water:
            color = WATERCOL
        cs = 2.0 if water else (0.6 if upper and rank <= 2 else 0.0)
        if dot:
            c.setFillColor(HexColor("#000000"))
            c.circle(mx * mm, my * mm, 0.45 * mm, stroke=0, fill=1)
            w = text_w_mm(txt, font, size, cs)
            h = size * 0.75 / mm
            b = (mx + 0.8, my - h / 2, mx + 0.8 + w, my + h / 2)
            if lab.free(b):
                draw_text(c, mx + 0.8, my, txt, font, size, color, anchor="l", cs=cs)
                lab.add(b)
        else:
            w = text_w_mm(txt, font, size, cs)
            h = size * 0.75 / mm
            b = (mx - w / 2, my - h / 2, mx + w / 2, my + h / 2)
            if lab.free(b) or rank == 1:
                draw_text(c, mx, my, txt, font, size, color, cs=cs)
                lab.add(b)

    # 2) named areas
    for f in feats:
        if f.kind != "area" or not f.name or f.key == "building" or not v.hits(f.bbox, pad):
            continue
        ring = max(f.rings, key=len)
        cx, cy = label_point_poly(ring, [r for r in f.rings if r is not ring])
        mx, my = v.mm(cx, cy)
        if not v.inside_mm(mx, my, 2.0):
            continue
        col = WATERCOL if f.key == "water" else ("#3f7a2c" if f.key in ("forest", "park", "scrub", "grass") else "#444444")
        size = 7.0
        w = text_w_mm(f.name, "Helvetica-Oblique", size)
        if w > (f.bbox[2] - f.bbox[0]) * v.k * 1.3:
            continue
        h = size * 0.75 / mm
        b = (mx - w / 2, my - h / 2, mx + w / 2, my + h / 2)
        if not (v.inside_mm(b[0], b[1], 1.0) and v.inside_mm(b[2], b[3], 1.0)):
            continue
        if lab.free(b):
            draw_text(c, mx, my, f.name, "Helvetica-Oblique", size, col)
            lab.add(b)

    # 3) waterways, 4) roads
    counts = defaultdict(int)
    def along(keys, font, size, colfn, maxn=2):
        cand = [f for f in feats if f.kind == "line" and f.key in keys and f.name and v.hits(f.bbox, pad)]
        cand.sort(key=lambda f: -LINES[f.key]["z"])
        for f in cand:
            if counts[(f.name, f.key)] >= maxn:
                continue
            pts = [v.mm(x, y) for x, y in f.pts]
            if label_along(c, lab, v, pts, f.name, font, size, colfn(f)):
                counts[(f.name, f.key)] += 1
    along({"river", "stream"}, "Helvetica-Oblique", 6.5, lambda f: WATERCOL)
    along({"motorway", "trunk", "primary", "secondary", "tertiary"}, "Helvetica-Bold", 6, lambda f: "#000000")
    along({"minor", "service"}, "Helvetica", 5.5, lambda f: "#000000", maxn=1)
    c.restoreState()


def nice_bar_km(max_mm, mm_per_km):
    for km in (20, 10, 5, 2, 1, 0.5, 0.2, 0.1):
        if km * mm_per_km <= max_mm:
            return km
    return 0.1


def draw_scale_bar(c, ox, y, mm_per_km, max_mm):
    km = nice_bar_km(max_mm, mm_per_km)
    L = km * mm_per_km
    seg = L / 4
    for i in range(4):
        c.setFillColor(HexColor("#000000" if i % 2 == 0 else "#ffffff"))
        c.setStrokeColor(HexColor("#000000"))
        c.setLineWidth(0.2 * mm)
        c.rect((ox + i * seg) * mm, y * mm, seg * mm, 1.6 * mm, stroke=1, fill=1)
    lbl = lambda v_: (f"{v_:g} km" if v_ >= 1 else f"{v_*1000:g} m")
    for i, val in enumerate((0, km / 2, km)):
        t = "0" if i == 0 else lbl(val)
        draw_text(c, ox + i * L / 2, y - 2.6, t, "Helvetica", 6.5, "#000000", halo=False)


def fmt_scale(s):
    return "1:" + f"{s:,}".replace(",", " ")


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------
def sheet_page(c, args, feats, landfeat, points, geom, i, j, name, neigh):
    pw, ph, fw_mm, fh_mm, ox, oy, k, cw, ch, fo, rows_total = geom
    x0 = i * cw * 1000.0 - fo
    y0 = j * ch * 1000.0 - fo
    v = View(x0, y0, x0 + cw * 1000.0, y0 + ch * 1000.0, k, ox, oy)
    draw_body(c, feats, landfeat, v)
    draw_grid(c, v, fo)
    draw_labels(c, feats, points, v)
    # frame
    c.setStrokeColor(HexColor("#000000"))
    c.setLineWidth(0.4 * mm)
    c.setDash([], 0)
    c.rect(ox * mm, oy * mm, v.fw * mm, v.fh * mm, stroke=1, fill=0)
    grid_labels(c, v, fo)
    # neighbours
    for key, (nx, ny, ang) in {
        "N": (ox + v.fw / 2, oy + v.fh + 6.4, 0), "S": (ox + v.fw / 2, oy - 6.4, 0),
        "W": (ox - 6.4, oy + v.fh / 2, 90), "E": (ox + v.fw + 6.4, oy + v.fh / 2, 90)}.items():
        if neigh.get(key):
            draw_text(c, nx, ny, f"{key}: {neigh[key]}", "Helvetica", 6.5, "#000000", angle=ang, halo=False)
    # header / footer
    top = oy + v.fh
    draw_text(c, ox, top + 11.5, args.title, "Helvetica-Bold", 15, "#000000", anchor="l", halo=False)
    draw_text(c, ox + v.fw, top + 11.5, f"Sheet {name}", "Helvetica-Bold", 12, "#000000", anchor="r", halo=False)
    if args.subtitle:
        draw_text(c, ox, top + 8.2, args.subtitle, "Helvetica", 7.5, "#444444", anchor="l", halo=False)
    mm_per_km = 1e6 / args.scale
    y = oy - 12.5
    draw_scale_bar(c, ox, y, mm_per_km, v.fw * 0.5)
    draw_text(c, ox + v.fw, y + 0.8, f"Scale {fmt_scale(args.scale)}", "Helvetica-Bold", 8, "#000000", anchor="r", halo=False)
    draw_text(c, ox + v.fw, y - 2.6, f"Grid: 1 km, game metres {fo:+.0f} m", "Helvetica", 6, "#444444", anchor="r", halo=False)
    draw_text(c, ox, y - 8.0, args.credit, "Helvetica", 6, "#666666", anchor="l", halo=False)
    c.showPage()


def index_page(c, args, feats, landfeat, geom, sheets, ncols_names):
    pw, ph, fw_mm, fh_mm, ox, oy, k, cw, ch, fo, rows_total = geom
    xs = [s[0] for s in sheets]
    ys = [s[1] for s in sheets]
    x0 = min(xs) * cw * 1000.0 - fo
    x1 = (max(xs) + 1) * cw * 1000.0 - fo
    y0 = min(ys) * ch * 1000.0 - fo
    y1 = (max(ys) + 1) * ch * 1000.0 - fo
    availw, availh = pw - 2 * 14, ph - 18 - 22 - 10
    ik = min(availw / (x1 - x0), availh / (y1 - y0))
    iox = (pw - (x1 - x0) * ik) / 2
    ioy = 22 + (availh - (y1 - y0) * ik) / 2
    v = View(x0, y0, x1, y1, ik, iox, ioy)
    draw_body(c, feats, landfeat, v, index=True)
    c.setStrokeColor(HexColor("#000000"))
    c.setLineWidth(0.3 * mm)
    c.rect(iox * mm, ioy * mm, v.fw * mm, v.fh * mm, stroke=1, fill=0)
    for (i, j, name) in sheets:
        sx, sy = i * cw * 1000.0 - fo, j * ch * 1000.0 - fo
        a, b = v.mm(sx, sy)
        c.setStrokeColor(HexColor("#c0392b"))
        c.setLineWidth(0.4 * mm)
        c.rect(a * mm, b * mm, cw * 1000.0 * ik * mm, ch * 1000.0 * ik * mm, stroke=1, fill=0)
        draw_text(c, a + cw * 500.0 * ik, b + ch * 500.0 * ik, name, "Helvetica-Bold", 18, "#c0392b")
    draw_text(c, 14, ph - 18, args.title, "Helvetica-Bold", 22, "#000000", anchor="l", halo=False)
    sub = args.subtitle or "Topographic map"
    draw_text(c, 14, ph - 25, f"{sub} - {fmt_scale(args.scale)} - {len(sheets)} sheets "
              f"of {cw} x {ch} km", "Helvetica", 9, "#444444", anchor="l", halo=False)
    draw_text(c, 14, 12, args.credit, "Helvetica", 6.5, "#666666", anchor="l", halo=False)
    c.showPage()


def legend_page(c, args, feats, landfeat, points, pw, ph):
    used_a = {f.key for f in feats if f.kind == "area"}
    used_l = {f.key for f in feats if f.kind == "line"}
    if landfeat:
        used_l.add("coast")
    draw_text(c, 14, ph - 18, "Legend", "Helvetica-Bold", 20, "#000000", anchor="l", halo=False)
    y = ph - 34
    for key in sorted(used_a, key=lambda k: -AREAS[k][4]):
        label, fill, outline, ow, _ = AREAS[key]
        c.setFillColor(HexColor(fill))
        if outline:
            c.setStrokeColor(HexColor(outline))
            c.setLineWidth(max(ow, 0.12) * mm)
        c.rect(14 * mm, (y - 2.5) * mm, 14 * mm, 6 * mm, stroke=1 if outline else 0, fill=1)
        draw_text(c, 32, y + 0.5, label, "Helvetica", 9, "#000000", anchor="l", halo=False)
        y -= 9
    y -= 4
    for key in sorted(used_l, key=lambda k: -LINES[k]["z"]):
        draw_line_style(c, [(14 * mm, (y + 0.5) * mm), (28 * mm, (y + 0.5) * mm)], key)
        draw_text(c, 32, y + 0.5, LINES[key]["label"], "Helvetica", 9, "#000000", anchor="l", halo=False)
        y -= 8
    y -= 4
    has_peak = any(tg.get("natural") == "peak" for _, tg in points)
    if has_peak:
        c.setFillColor(HexColor("#000000"))
        p = c.beginPath()
        p.moveTo(21 * mm, (y + 2.5) * mm)
        p.lineTo(19 * mm, (y - 1) * mm)
        p.lineTo(23 * mm, (y - 1) * mm)
        p.close()
        c.drawPath(p, stroke=0, fill=1)
        draw_text(c, 32, y + 0.5, "Peak (name, elevation in m)", "Helvetica", 9, "#000000", anchor="l", halo=False)
        y -= 8
    c.setStrokeColor(HexColor(GRIDCOL))
    c.setLineWidth(0.12 * mm)
    c.line(14 * mm, (y + 0.5) * mm, 28 * mm, (y + 0.5) * mm)
    draw_text(c, 32, y + 0.5, "1 km grid (labels in km)", "Helvetica", 9, "#000000", anchor="l", halo=False)
    c.showPage()


# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Render an .osm file as a TOP25-style multi-sheet PDF",
                                 formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("osm")
    ap.add_argument("-o", "--out", default="top25.pdf")
    ap.add_argument("--title", default="Leonida")
    ap.add_argument("--subtitle", default="Topographic map")
    ap.add_argument("--credit", default="Fictional map for personal use - not for upload to OpenStreetMap.")
    ap.add_argument("--scale", type=int, default=25000)
    ap.add_argument("--paper", default="A3", choices=["A0", "A1", "A2", "A3", "A4"])
    ap.add_argument("--landscape", action="store_true")
    ap.add_argument("--false-origin", type=float, default=WORLD / 2, help="added to X and Y for the grid labels (m)")
    ap.add_argument("--only", help="comma separated sheet names to render, e.g. B2,C3")
    ap.add_argument("--no-index", action="store_true")
    ap.add_argument("--no-legend", action="store_true")
    args = ap.parse_args()

    feats, landfeat, points = load(args.osm)
    if not feats and not landfeat:
        sys.exit("Nothing to draw: no known area/line features found in the file.")

    pw, ph = getattr(pagesizes, args.paper)
    pw, ph = pw / mm, ph / mm
    if args.landscape:
        pw, ph = ph, pw
    T, B, S = 18.0, 22.0, 14.0
    mm_per_km = 1e6 / args.scale
    cw = int((pw - 2 * S) // mm_per_km)
    ch = int((ph - T - B) // mm_per_km)
    if cw < 1 or ch < 1:
        sys.exit("Paper too small for this scale")
    fw_mm, fh_mm = cw * mm_per_km, ch * mm_per_km
    ox = (pw - fw_mm) / 2
    oy = B + ((ph - T - B) - fh_mm) / 2
    k = 1000.0 / args.scale
    fo = args.false_origin
    geom = (pw, ph, fw_mm, fh_mm, ox, oy, k, cw, ch, fo, None)

    # data extent -> sheet grid
    allbb = [f.bbox for f in feats] + ([landfeat.bbox] if landfeat and landfeat.rings else [])
    minx = min(b[0] for b in allbb)
    miny = min(b[1] for b in allbb)
    maxx = max(b[2] for b in allbb)
    maxy = max(b[3] for b in allbb)
    i0 = int(math.floor((minx + fo) / (cw * 1000.0)))
    i1 = int(math.floor((maxx + fo) / (cw * 1000.0)))
    j0 = int(math.floor((miny + fo) / (ch * 1000.0)))
    j1 = int(math.floor((maxy + fo) / (ch * 1000.0)))
    rows_total = int(math.ceil(WORLD / (ch * 1000.0)))

    def sname(i, j):
        return f"{chr(ord('A') + i)}{rows_total - j}"

    cand = {}
    for j in range(j1, j0 - 1, -1):          # north to south
        for i in range(i0, i1 + 1):
            v = View(i * cw * 1000.0 - fo, j * ch * 1000.0 - fo, (i + 1) * cw * 1000.0 - fo,
                     (j + 1) * ch * 1000.0 - fo, k, 0, 0)
            if any(v.hits(f.bbox, 0) for f in feats) or (landfeat and landfeat.rings and v.hits(landfeat.bbox, 0)):
                cand[(i, j)] = sname(i, j)
    if not cand:
        sys.exit("No sheets cover the data")
    only = set(args.only.upper().split(",")) if args.only else None
    sheets = [(i, j, n) for (i, j), n in cand.items()]

    c = rl_canvas.Canvas(args.out, pagesize=(pw * mm, ph * mm))
    c.setTitle(f"{args.title} - {args.subtitle}")
    c.setAuthor("osm_to_top25.py")

    print(f"Paper {args.paper} {'landscape' if args.landscape else 'portrait'}, {fmt_scale(args.scale)}: "
          f"sheet = {cw} x {ch} km, {len(sheets)} sheets ({sheets[0][2]} ... {sheets[-1][2]})")
    if not args.no_index and not only:
        index_page(c, args, feats, landfeat, geom, sheets, None)
    for (i, j, name) in sheets:
        if only and name not in only:
            continue
        neigh = {"N": cand.get((i, j + 1)), "S": cand.get((i, j - 1)),
                 "W": cand.get((i - 1, j)), "E": cand.get((i + 1, j))}
        print(f"  rendering {name}")
        sheet_page(c, args, feats, landfeat, points, geom, i, j, name, neigh)
    if not args.no_legend and not only:
        legend_page(c, args, feats, landfeat, points, pw, ph)
    c.save()
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
