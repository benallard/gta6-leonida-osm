#!/usr/bin/env python3
"""
gcp_tools.py - realign a poster-based map onto the gtadb frame using control points.

Frame: gtadb game metres == EPSG:3857 metres, game (0,0) at lat 0 / lon 0.

Control points file (one pair per line), either
  - a QGIS Georeferencer .points file (target CRS must be EPSG:3857), or
  - a simple CSV:  px,py,X,Y
        px,py = pixel column/row in the ORIGINAL poster image
        X,Y   = EPSG:3857 metres of the same feature on the gtadb map

The "old" position of a pixel is where the first make_tiles.sh run placed it
(image centred on 0,0, r = 2.68224 m/px). The "new" position is X,Y.
Use --W/--H/--r if your poster values differ.

Commands:
  report    points               leave-one-out error of each model (choose with this)
  gcp-args  points               print "-gcp px py X Y ..." for gdal_translate
  warp-osm  points in.osm out.osm [--model affine|poly2|poly3|tps]

Models: affine = order-1 polynomial, poly2/poly3 = polynomials, tps = thin plate
spline (exact at every point; needs correct points, extrapolates poorly).

Needs: numpy, and scipy for tps  (pip3 install numpy scipy)
"""
import argparse
import sys
import xml.etree.ElementTree as ET

import numpy as np

R = 6378137.0
NTERMS = {"affine": 3, "poly2": 6, "poly3": 10}
ORDER = {"affine": 1, "poly2": 2, "poly3": 3}


def read_points(path):
    pts, qgis = [], False
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split(",")]
            if parts[0].lower() == "mapx":
                qgis = True
                continue
            if parts[0].lower() == "px":
                continue
            try:
                vals = [float(p) for p in parts]
            except ValueError:
                continue
            if qgis:
                X, Y, sx, sy = vals[:4]
                if len(vals) > 4 and vals[4] == 0:      # disabled point
                    continue
                pts.append((sx, abs(sy), X, Y))          # QGIS stores rows negative
            elif len(vals) >= 4:
                pts.append(tuple(vals[:4]))
    if len(pts) < 3:
        sys.exit(f"Need at least 3 control points, found {len(pts)}")
    return np.array(pts)


def old_new(pts, W, H, r):
    px, py, X, Y = pts.T
    old = np.stack([-W * r / 2 + px * r, H * r / 2 - py * r], axis=1)
    new = np.stack([X, Y], axis=1)
    return old, new


def poly_terms(xy, order):
    x, y = xy[:, 0], xy[:, 1]
    return np.stack([x**i * y**j for i in range(order + 1) for j in range(order + 1 - i)], axis=1)


def fit(old, new, model):
    """Return f(xy_array) -> xy_array, fitted on old -> new."""
    c, s = old.mean(axis=0), 1e4
    o = (old - c) / s
    d = (new - c) / s
    if model == "tps":
        from scipy.interpolate import RBFInterpolator
        rbf = RBFInterpolator(o, d, kernel="thin_plate_spline")
        return lambda q: rbf((q - c) / s) * s + c
    coef, *_ = np.linalg.lstsq(poly_terms(o, ORDER[model]), d, rcond=None)
    return lambda q: (poly_terms((q - c) / s, ORDER[model]) @ coef) * s + c


def usable(model, n):
    need = NTERMS.get(model, 4) + 1            # keep one degree of freedom spare
    return n - 1 >= need


def cmd_report(a):
    old, new = old_new(read_points(a.points), a.W, a.H, a.r)
    n = len(old)
    print(f"{n} control points")
    shift = new - old
    print(f"raw offset old -> new: mean dx={shift[:,0].mean():.1f} m, dy={shift[:,1].mean():.1f} m")
    print("\nLeave-one-out error (metres): how well each model predicts a held-out point")
    for model in ("affine", "poly2", "poly3", "tps"):
        if not usable(model, n):
            print(f"  {model:7s} skipped (too few points)")
            continue
        try:
            errs = []
            for i in range(n):
                keep = np.arange(n) != i
                f = fit(old[keep], new[keep], model)
                errs.append(np.hypot(*(f(old[i:i+1])[0] - new[i])))
        except ImportError:
            print(f"  {model:7s} skipped (scipy missing)")
            continue
        errs = np.array(errs)
        worst = int(errs.argmax()) + 1
        print(f"  {model:7s} RMS {np.sqrt((errs**2).mean()):7.1f}   max {errs.max():7.1f}  (point #{worst})")
    print("\nPick the lowest RMS. A single huge 'max' usually means one bad point: recheck it.")


def cmd_gcp_args(a):
    pts = read_points(a.points)
    print(" ".join(f"-gcp {p[0]:.3f} {p[1]:.3f} {p[2]:.3f} {p[3]:.3f}" for p in pts))


def cmd_warp_osm(a):
    pts = read_points(a.points)
    old, new = old_new(pts, a.W, a.H, a.r)
    if not usable(a.model, len(old)) and a.model != "tps":
        sys.exit(f"Not enough points for {a.model}")
    f = fit(old, new, a.model)

    tree = ET.parse(a.in_osm)
    root = tree.getroot()
    nodes = [n for n in root.iter("node") if "lat" in n.attrib and "lon" in n.attrib]
    if not nodes:
        sys.exit("No nodes found")
    lon = np.array([float(n.get("lon")) for n in nodes])
    lat = np.array([float(n.get("lat")) for n in nodes])
    X = R * np.radians(lon)
    Y = R * np.log(np.tan(np.pi / 4 + np.radians(lat) / 2))
    q = np.stack([X, Y], axis=1)

    lo, hi = old.min(axis=0), old.max(axis=0)
    outside = int(((q < lo) | (q > hi)).any(axis=1).sum())

    out = f(q)
    lon2 = np.degrees(out[:, 0] / R)
    lat2 = np.degrees(2 * np.arctan(np.exp(out[:, 1] / R)) - np.pi / 2)
    for n, lo_, la_ in zip(nodes, lon2, lat2):
        n.set("lon", f"{lo_:.7f}")
        n.set("lat", f"{la_:.7f}")
    for b in root.findall("bounds"):                # JOSM recomputes these
        root.remove(b)
    tree.write(a.out_osm, encoding="UTF-8", xml_declaration=True)

    moved = np.hypot(*(out - q).T)
    print(f"{len(nodes)} nodes warped with {a.model}: shift min {moved.min():.1f} m, "
          f"mean {moved.mean():.1f} m, max {moved.max():.1f} m")
    if outside:
        print(f"WARNING: {outside} nodes lie outside the control-point area; "
              "extrapolation is less reliable there (add points near them).")
    print(f"Wrote {a.out_osm}  (any upload='never' flag is preserved)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--W", type=float, default=5775, help="poster width in px")
    p.add_argument("--H", type=float, default=7900, help="poster height in px")
    p.add_argument("--r", type=float, default=2.68224, help="m/px used in the first placement")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("report"); s.add_argument("points"); s.set_defaults(fn=cmd_report)
    s = sub.add_parser("gcp-args"); s.add_argument("points"); s.set_defaults(fn=cmd_gcp_args)
    s = sub.add_parser("warp-osm")
    s.add_argument("points"); s.add_argument("in_osm"); s.add_argument("out_osm")
    s.add_argument("--model", choices=["affine", "poly2", "poly3", "tps"], default="tps")
    s.set_defaults(fn=cmd_warp_osm)

    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()