#!/usr/bin/env bash
#
# make_gtadb_tiles.sh - turn the gtadb.org top-zoom tiles into a georeferenced
# mosaic and Web Mercator XYZ tiles that JOSM / QGIS can load.
#
# Usage:
#   ./make_gtadb_tiles.sh path/to/tiles/6/gtadb,1/6
#
# The folder must contain files named  <z>,<y>,<x>.jpg  (row y, column x).
#
# Grid facts (from the gtadb tile script, tiles/render script):
#   - tile size 256 px, n = 2^(z+2) tiles per side
#   - the grid covers the 32768 m x 32768 m game world, centred on (0, 0)
#   - row 0 is the NORTH edge, column 0 is the WEST edge
#   - at z6: 256 x 256 tiles, 2 px/m = 0.5 m/px
#   - game coordinates are in metres, x east, y north
#
# What this does:
#   1. Scans the folder, finds the min/max row and column that exist.
#   2. Writes a VRT (virtual mosaic) that places every tile at its game-metre
#      position. Game metres are treated as EPSG:3857 metres, i.e. game (0, 0)
#      sits at lat 0, lon 0. At the equator 1 Mercator metre = 1 real metre.
#      No stitched image is created, so nothing huge is written to disk.
#   3. Cuts XYZ tiles with gdal2tiles for use as a TMS layer.
#
# Optional environment overrides:
#   Z=6            zoom level of the input tiles
#   OUT=gtadb      output basename (VRT <OUT>.vrt, tiles in <OUT>_tiles/)
#   MINZ=10        lowest output zoom
#   MAXZ=18        highest output zoom (native 0.5 m/px is z18.3; 19 oversamples)
#   PROCESSES=4    parallel processes for gdal2tiles
#   GEOTIFF=1      first convert the VRT to a JPEG-compressed GeoTIFF
#                  (faster tiling, needs several GB of disk)
#
# Attribution: GTA VI Map Tiles (CC BY 4.0) - https://map.gtadb.org
#
# Requires: GDAL (brew install gdal) and python3.

set -euo pipefail

if [ "$#" -ne 1 ]; then
  echo "Usage: $0 <folder-with-z,y,x.jpg-tiles>" >&2
  exit 1
fi
[ -d "$1" ] || { echo "Error: not a folder: $1" >&2; exit 1; }
SRC="$(cd "$1" && pwd)"

Z="${Z:-6}"
OUT="${OUT:-gtadb}"
MINZ="${MINZ:-10}"
MAXZ="${MAXZ:-18}"
PROCESSES="${PROCESSES:-4}"
GEOTIFF="${GEOTIFF:-0}"
WORLD=32768
VRT="${OUT}.vrt"
TILEDIR="${OUT}_tiles"

for tool in gdal_translate python3; do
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

# ---------- 1+2. scan tiles and write the VRT ----------
python3 - "$SRC" "$Z" "$VRT" "$WORLD" <<'PY'
import json, math, os, re, subprocess, sys
from xml.sax.saxutils import escape

src, z, out, world = sys.argv[1], int(sys.argv[2]), sys.argv[3], float(sys.argv[4])
TS = 256
pat = re.compile(r"^(\d+),(\d+),(\d+)\.jpg$")

tiles = []
for f in os.listdir(src):
    m = pat.match(f)
    if m and int(m.group(1)) == z:
        tiles.append((int(m.group(2)), int(m.group(3)), f))   # (row y, col x, file)
if not tiles:
    sys.exit(f"No tiles named {z},<y>,<x>.jpg found in {src}")

ymin = min(t[0] for t in tiles); ymax = max(t[0] for t in tiles)
xmin = min(t[1] for t in tiles); xmax = max(t[1] for t in tiles)
cols, rows = xmax - xmin + 1, ymax - ymin + 1
missing = cols * rows - len(tiles)

# sanity check of the tile size with GDAL (skipped if gdalinfo is unavailable)
try:
    info = json.loads(subprocess.check_output(["gdalinfo", "-json", os.path.join(src, tiles[0][2])]))
    if info["size"] != [TS, TS]:
        sys.exit(f"Unexpected tile size {info['size']}, expected {TS}x{TS}")
except FileNotFoundError:
    pass

n = 2 ** (z + 2)                 # tiles per side at this zoom
mpp = world / (n * TS)           # metres per pixel
half = world / 2
ulx = -half + xmin * TS * mpp    # west edge, game metres
uly = half - ymin * TS * mpp     # north edge, game metres
lrx = ulx + cols * TS * mpp
lry = uly - rows * TS * mpp
W, H = cols * TS, rows * TS

def lonlat(X, Y):
    lon = math.degrees(X / 6378137.0)
    lat = math.degrees(2 * math.atan(math.exp(Y / 6378137.0)) - math.pi / 2)
    return lon, lat

lo1, la1 = lonlat(ulx, uly)
lo2, la2 = lonlat(lrx, lry)
print(f"Tiles        : {len(tiles)} (rows {ymin}-{ymax}, columns {xmin}-{xmax})")
if missing:
    print(f"WARNING      : {missing} tiles missing inside the rectangle (they will be black)")
print(f"Resolution   : {mpp} m/px at z{z}")
print(f"Mosaic       : {W} x {H} px = {cols*TS*mpp:.0f} x {rows*TS*mpp:.0f} m")
print(f"Game metres  : x {ulx:.0f} .. {lrx:.0f}   y {lry:.0f} .. {uly:.0f}")
print(f"Lon/lat      : lon {lo1:.5f} .. {lo2:.5f}   lat {la2:.5f} .. {la1:.5f}")

with open(out, "w") as v:
    v.write(f'<VRTDataset rasterXSize="{W}" rasterYSize="{H}">\n')
    v.write("  <SRS>EPSG:3857</SRS>\n")
    v.write(f"  <GeoTransform>{ulx!r}, {mpp!r}, 0.0, {uly!r}, 0.0, {-mpp!r}</GeoTransform>\n")
    for band, color in ((1, "Red"), (2, "Green"), (3, "Blue")):
        v.write(f'  <VRTRasterBand dataType="Byte" band="{band}">\n')
        v.write(f"    <ColorInterp>{color}</ColorInterp>\n")
        for y, x, f in sorted(tiles):
            path = escape(os.path.join(src, f))
            xo, yo = (x - xmin) * TS, (y - ymin) * TS
            v.write(
                "    <SimpleSource>"
                f'<SourceFilename relativeToVRT="0">{path}</SourceFilename>'
                f"<SourceBand>{band}</SourceBand>"
                f'<SrcRect xOff="0" yOff="0" xSize="{TS}" ySize="{TS}"/>'
                f'<DstRect xOff="{xo}" yOff="{yo}" xSize="{TS}" ySize="{TS}"/>'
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

Coordinates: game metres = EPSG:3857 metres, game (0,0) at lat 0, lon 0.
A landmark at game (x, y) sits at lon = x / 111319.49 degrees, and
lat = degrees(2*atan(exp(y/6378137)) - pi/2).

Credit when sharing: GTA VI Map Tiles (CC BY 4.0) - https://map.gtadb.org
EOF