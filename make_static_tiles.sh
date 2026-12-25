#!/usr/bin/env bash
#
# make_static_tiles.sh - turn gtageolib static-map images (roadmap / satellite)
# into a georeferenced mosaic VRT and Web Mercator XYZ tiles for JOSM / QGIS.
#
# Usage:
#   ./make_static_tiles.sh path/to/gtageolib/images/staticmaps/satellite
#
# The folder must contain files named  <n|s><row><e|w><col>.jpg
# (e.g. n01e01.jpg, s12w07.jpg), the gtageolib static-map grid:
#
#   - each cell covers 512 m x 512 m of the game world, 1024 px (2 px/m)
#   - cell_name(i, j) from gtageolib: column i (e/w from the origin, east
#     positive), row j (n/s from the origin, north positive)
#   - n01e01 covers game x 0..512, y 0..512; s01w01 covers x -512..0, y -512..0
#   - row/col numbering starts at 01 at the origin, so n01w01 is the cell
#     immediately west of it
#
# What this does (same pipeline as make_gtadb_tiles.py):
#   1. Scans the folder, parses every cell name into game-metre coordinates.
#   2. Writes a VRT mosaic placing every tile at its game-metre position in
#      EPSG:3857 (game (0,0) at lat 0, lon 0; 1 Mercator metre = 1 game metre).
#   3. Cuts XYZ tiles with gdal2tiles (default z10-18, 0.5 m/px is z18.3).
#
# Optional environment overrides:
#   OUT=satellite   output basename (VRT <OUT>.vrt, tiles in <OUT>_tiles/)
#   MINZ=10         lowest output zoom
#   MAXZ=18         highest output zoom
#   PROCESSES=4     parallel processes for gdal2tiles
#   GEOTIFF=1       first convert the VRT to a JPEG GeoTIFF (faster tiling,
#                   needs several GB of disk)
#
# Attribution: gtageolib data by rolux and contributors (CC BY 4.0),
# https://github.com/rolux/gtageolib
#
# Requires: GDAL (brew install gdal) and python3.

set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "Usage: $0 <gtageolib-images-staticmaps-folder>" >&2
  exit 1
fi
[ -d "$1" ] || { echo "Error: not a folder: $1" >&2; exit 1; }
SRC="$(cd "$1" && pwd)"

OUT="${OUT:-satellite}"
MINZ="${MINZ:-10}"
MAXZ="${MAXZ:-18}"
PROCESSES="${PROCESSES:-4}"
GEOTIFF="${GEOTIFF:-0}"

CELL=512            # metres per static-map cell
PX=1024             # pixels per cell edge (0.5 m/px)
VRT="${OUT}.vrt"
TILEDIR="${OUT}_tiles"

for tool in gdalinfo gdal_translate python3; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "Error: '$tool' not found. Install with: brew install gdal" >&2
    exit 1
  }
done
if command -v gdal2tiles.py >/dev/null 2>&1; then
  G2T="gdal2tiles.py"
elif command -v gdal2tiles >/dev/null 2>&1; then
  G2T="gdal2tiles"
else
  echo "Error: gdal2tiles(.py) not found in PATH." >&2
  exit 1
fi

# ---------- 1+2. scan cells and write the VRT ----------
python3 - "$SRC" "$VRT" "$CELL" "$PX" <<'PY'
import json, os, re, subprocess, sys
from xml.sax.saxutils import escape

src, out, cell, px = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
mpp = cell / px                     # metres per pixel (0.5)
pat = re.compile(r"^(n|s)(\d+)(e|w)(\d+)\.jpg$", re.I)

def ij(name):
    m = pat.match(name)
    if not m:
        return None
    ns, row, ew, col = m.group(1).lower(), int(m.group(2)), m.group(3).lower(), int(m.group(4))
    j = row - 1 if ns == "n" else -row        # row index: north positive
    i = col - 1 if ew == "e" else -col        # column index: east positive
    return i, j

cells = []
for f in os.listdir(src):
    pos = ij(f)
    if pos:
        cells.append((pos[0], pos[1], f))
if not cells:
    sys.exit(f"No cells named <n|s><row><e|w><col>.jpg found in {src}")

imin = min(c[0] for c in cells); imax = max(c[0] for c in cells)
jmin = min(c[1] for c in cells); jmax = max(c[1] for c in cells)
cols, rows = imax - imin + 1, jmax - jmin + 1
missing = cols * rows - len(cells)

# sanity check of the tile size with GDAL (skipped if gdalinfo is unavailable)
try:
    info = json.loads(subprocess.check_output(["gdalinfo", "-json", os.path.join(src, cells[0][2])]))
    if info["size"] != [px, px]:
        sys.exit(f"Unexpected tile size {info['size']}, expected {px}x{px}")
except FileNotFoundError:
    pass

W, H = cols * px, rows * px
ulx = imin * cell                 # west edge, game metres
uly = (jmax + 1) * cell           # north edge, game metres
lrx = (imax + 1) * cell
lry = jmin * cell

def lonlat(X, Y):
    import math
    return math.degrees(X / 6378137.0), math.degrees(2 * math.atan(math.exp(Y / 6378137.0)) - math.pi / 2)

lo1, la1 = lonlat(ulx, uly)
lo2, la2 = lonlat(lrx, lry)
print(f"Cells        : {len(cells)} (i {imin}..{imax}, j {jmin}..{jmax})")
if missing:
    print(f"WARNING      : {missing} cells missing inside the rectangle (they will be background)")
print(f"Resolution   : {mpp} m/px")
print(f"Mosaic       : {W} x {H} px = {W*mpp:.0f} x {H*mpp:.0f} m")
print(f"Game metres  : x {ulx:.0f} .. {lrx:.0f}   y {lry:.0f} .. {uly:.0f}")
print(f"Lon/lat      : lon {lo1:.5f} .. {lo2:.5f}   lat {la2:.5f} .. {la1:.5f}")

with open(out, "w") as v:
    v.write(f'<VRTDataset rasterXSize="{W}" rasterYSize="{H}">\n')
    v.write("  <SRS>EPSG:3857</SRS>\n")
    v.write(f"  <GeoTransform>{ulx!r}, {mpp!r}, 0.0, {uly!r}, 0.0, {-mpp!r}</GeoTransform>\n")
    for band, color in ((1, "Red"), (2, "Green"), (3, "Blue")):
        v.write(f'  <VRTRasterBand dataType="Byte" band="{band}">\n')
        v.write(f"    <ColorInterp>{color}</ColorInterp>\n")
        for i, j, f in sorted(cells):
            path = escape(os.path.join(src, f))
            xo, yo = (i - imin) * px, (jmax - j) * px
            v.write(
                "    <SimpleSource>"
                f'<SourceFilename relativeToVRT="0">{path}</SourceFilename>'
                f"<SourceBand>{band}</SourceBand>"
                f'<SrcRect xOff="0" yOff="0" xSize="{px}" ySize="{px}"/>'
                f'<DstRect xOff="{xo}" yOff="{yo}" xSize="{px}" ySize="{px}"/>'
                "</SimpleSource>\n"
            )
        v.write("  </VRTRasterBand>\n")
    v.write("</VRTDataset>\n")
print(f"Wrote        : {out}")
PY

INPUT="$VRT"

# ---------- optional: intermediate GeoTIFF ----------
if [ "$GEOTIFF" = "1" ]; then
  echo ">> Converting VRT to GeoTIFF -> ${OUT}.tif"
  gdal_translate -of GTiff -co TILED=YES -co COMPRESS=JPEG -co JPEG_QUALITY=90 \
    -co BIGTIFF=YES "$VRT" "${OUT}.tif"
  INPUT="${OUT}.tif"
fi

# ---------- 3. tile ----------
echo ">> Tiling ${INPUT} -> ${TILEDIR}/  (z${MINZ}-${MAXZ})"
"$G2T" --xyz --profile=mercator -z "${MINZ}-${MAXZ}" \
  --processes="$PROCESSES" -w none "$INPUT" "$TILEDIR"

cat <<EOF

Done.

Serve the tiles:
  cd "${TILEDIR}" && python3 -m http.server 8000

Add in JOSM (Imagery > Imagery preferences > TMS):
  URL      : http://localhost:8000/{zoom}/{x}/{y}.png
  Min zoom : ${MINZ}
  Max zoom : ${MAXZ}

Coordinates: game metres = EPSG:3857 metres, game (0,0) at lat 0, lon 0 --
the same grid as the gtadb day layer, so both line up in JOSM/QGIS.

Credit when sharing: gtageolib data (CC BY 4.0) - https://github.com/rolux/gtageolib
EOF
