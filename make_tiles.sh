#!/usr/bin/env bash
#
# make_tiles.sh - georeference a game-map image and cut XYZ tiles for JOSM
#
# Usage:
#   ./make_tiles.sh rockstar_map.jpg
#
# What it does (documented pipeline):
#   1. Reads the image size in pixels with gdalinfo.
#   2. Computes ground resolution r (m/px) from the printed map scale
#      and the print resolution:
#          r = METERS_PER_INCH / PPI
#      Rockstar's Leonida map: 1 inch = 0.5 mile = 804.672 m, 300 ppi
#      (5775 x 7900 px = 19.25 x 26.33 in)  ->  r = 2.68224 m/px
#   3. Centers the image on 0,0 in EPSG:3857 (Web Mercator). At the equator
#      Mercator meters equal real meters, so the scale stays honest.
#   4. Georeferences it into a JPEG-compressed GeoTIFF (gdal_translate).
#   5. Cuts XYZ (slippy-map) tiles with gdal2tiles.
#   6. Prints the TMS URL to add in JOSM (Imagery > Imagery preferences).
#
# Optional environment overrides:
#   PPI=300             pixels per inch of the source image
#   METERS_PER_INCH=804.672   map scale: ground meters per paper inch
#   MINZ=10             lowest zoom level to generate
#   MAXZ=<auto>         highest zoom (auto: closest to native resolution, +1)
#   OUT=<name>          output basename (default: input filename without extension)
#   PROCESSES=4         parallel processes for gdal2tiles
#   JPEG_QUALITY=90     quality of the intermediate GeoTIFF
#
# Examples:
#   ./make_tiles.sh rockstar_map.jpg
#   METERS_PER_INCH=804.672 PPI=300 MAXZ=16 ./make_tiles.sh rockstar_map.jpg
#
# Requires: GDAL (brew install gdal) and python3.

set -euo pipefail

# ---------- arguments ----------
if [ "$#" -ne 1 ]; then
  echo "Usage: $0 <image-file>" >&2
  exit 1
fi
IN="$1"
[ -f "$IN" ] || { echo "Error: file not found: $IN" >&2; exit 1; }

# ---------- parameters ----------
PPI="${PPI:-300}"
METERS_PER_INCH="${METERS_PER_INCH:-804.672}"   # 1 inch = 0.5 mile
MINZ="${MINZ:-10}"
PROCESSES="${PROCESSES:-4}"
JPEG_QUALITY="${JPEG_QUALITY:-90}"
BASE="$(basename "$IN")"
OUT="${OUT:-${BASE%.*}}"
TIF="${OUT}.tif"
TILEDIR="${OUT}_tiles"

# ---------- tool checks ----------
for tool in gdalinfo gdal_translate python3; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "Error: '$tool' not found. Install with: brew install gdal" >&2
    exit 1
  }
done

# gdal2tiles is called gdal2tiles.py in most GDAL builds
if command -v gdal2tiles.py >/dev/null 2>&1; then
  G2T="gdal2tiles.py"
elif command -v gdal2tiles >/dev/null 2>&1; then
  G2T="gdal2tiles"
else
  echo "Error: gdal2tiles(.py) not found in PATH." >&2
  exit 1
fi

# ---------- image size ----------
read -r W H < <(gdalinfo -json "$IN" | python3 -c \
  'import json,sys; s=json.load(sys.stdin)["size"]; print(s[0], s[1])')

# ---------- compute resolution, extent and zoom ----------
# Output: R ULX ULY LRX LRY AUTOZ
read -r R ULX ULY LRX LRY AUTOZ < <(python3 - "$W" "$H" "$PPI" "$METERS_PER_INCH" <<'PY'
import math, sys
W, H, ppi, mpi = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3]), float(sys.argv[4])
r = mpi / ppi                      # ground meters per pixel
hw, hh = W * r / 2, H * r / 2      # half extents, image centered on 0,0
# ground resolution at zoom z on the equator: 156543.03392804097 / 2**z
z = round(math.log2(156543.03392804097 / r))
print(f"{r:.6f} {-hw:.3f} {hh:.3f} {hw:.3f} {-hh:.3f} {z}")
PY
)

# +1 zoom level of slight oversampling is comfortable for tracing
MAXZ="${MAXZ:-$((AUTOZ + 1))}"

echo "Input        : $IN  (${W} x ${H} px)"
echo "Scale        : ${METERS_PER_INCH} m/inch at ${PPI} ppi  ->  r = ${R} m/px"
echo "Ground size  : $(python3 -c "print(f'{$W*$R/1000:.2f} x {$H*$R/1000:.2f} km')")"
echo "Extent 3857  : ulx=${ULX} uly=${ULY} lrx=${LRX} lry=${LRY}"
echo "Zoom levels  : ${MINZ}-${MAXZ} (native resolution is about z${AUTOZ})"
echo

# ---------- 1. georeference ----------
echo ">> Georeferencing -> ${TIF}"
gdal_translate -of GTiff -a_srs EPSG:3857 \
  -a_ullr "$ULX" "$ULY" "$LRX" "$LRY" \
  -co TILED=YES -co COMPRESS=JPEG -co JPEG_QUALITY="$JPEG_QUALITY" \
  "$IN" "$TIF"

# ---------- 2. tile ----------
echo ">> Tiling -> ${TILEDIR}/"
"$G2T" --xyz --profile=mercator -z "${MINZ}-${MAXZ}" \
  --processes="$PROCESSES" -w none "$TIF" "$TILEDIR"

# ---------- 3. how to use ----------
cat <<EOF

Done.

Serve the tiles:
  cd "${TILEDIR}" && python3 -m http.server 8000

Add in JOSM (Imagery > Imagery preferences > TMS):
  URL      : http://localhost:8000/{zoom}/{x}/{y}.png
  Min zoom : ${MINZ}
  Max zoom : ${MAXZ}

The map is centered on lat 0, lon 0. Sanity check scale with JOSM's
measurement tool (Ctrl+Shift+M) on a runway or the map's own scale bar.
If it is off by a constant factor, adjust METERS_PER_INCH or PPI and rerun.
EOF