#!/usr/bin/env python3
"""
leonida_elevation.py - download the elevation of Leonida and save it as relief/elevation.vrt.

    python3 leonida_elevation.py     (once; again with --download if GTADB improves its grid)
    feuille relief                   (then this, to make the relief from it)

It is GTADB's 10 m elevation grid (CC BY 4.0, https://github.com/rolux/gtageolib).
"""
import argparse
import array
import sys
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent / "relief"
URL = "https://raw.githubusercontent.com/rolux/gtageolib/HEAD/data/elevation_10m.bin"

# From gtageolib's data/manifest.json: int16, decimetres, rows north to south; the values sit on
# grid nodes, the first one at x = -10750, y = 10750.
WIDTH, HEIGHT, STEP, WEST, NORTH = 1485, 1997, 10, -10750, 10750


def main():
    ap = argparse.ArgumentParser(description="GTADB's elevation grid -> relief/elevation.vrt")
    ap.add_argument("--download", action="store_true", help="again, even if it is already there")
    args = ap.parse_args()

    OUT.mkdir(exist_ok=True)
    grid = OUT / "elevation_10m.bin"
    if args.download or not grid.exists():
        print("Downloading the elevation grid (6 MB) ...")
        try:
            data = urllib.request.urlopen(URL, timeout=60).read()
        except OSError as e:
            sys.exit(f"Download failed ({e}).\nFetch {URL}\nyourself and save it as {grid}")
        grid.write_bytes(data)
    z = array.array("h", grid.read_bytes())
    if sys.byteorder == "big":
        z.byteswap()
    if len(z) != WIDTH * HEIGHT:
        sys.exit(f"{grid.name} has {len(z)} values instead of {WIDTH * HEIGHT}: has GTADB changed the grid?")

    # Decimetres -> metres, and a small file that tells GDAL where the values are. The game's plane is
    # EPSG:3857 metres around 0/0, like leonida.osm.
    values, half = array.array("f", (v / 10 for v in z)), STEP / 2
    (OUT / "elevation.raw").write_bytes(values.tobytes())
    (OUT / "elevation.vrt").write_text(f"""<VRTDataset rasterXSize="{WIDTH}" rasterYSize="{HEIGHT}">
  <SRS>EPSG:3857</SRS>
  <GeoTransform>{WEST - half}, {STEP}, 0, {NORTH + half}, 0, {-STEP}</GeoTransform>
  <VRTRasterBand dataType="Float32" band="1" subClass="VRTRawRasterBand">
    <SourceFilename relativeToVRT="1">elevation.raw</SourceFilename>
    <ImageOffset>0</ImageOffset>
    <PixelOffset>4</PixelOffset>
    <LineOffset>{4 * WIDTH}</LineOffset>
    <ByteOrder>{"LSB" if sys.byteorder == "little" else "MSB"}</ByteOrder>
  </VRTRasterBand>
</VRTDataset>
""")
    print("Written: relief/elevation.vrt. Now run: feuille relief")


if __name__ == "__main__":
    main()
