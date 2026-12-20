#!/usr/bin/env python3
"""Prepare GTADB landmark photos for JOSM's photo layer.

Copies photos from the GTADB checkout (photos/<v>/L<id>,{ig,rl}.jpg) next
to landmarks.json, injects GPS EXIF from the in-game coordinates (same
unit-sphere Web Mercator transform as leonida.osm / trace_coast.py), and
prefixes filenames with the landmark name so JOSM's image layer popups
identify them.

By default only the in-game (ig) photos are copied; pass --rl to also
include the real-life (rl) reference photos.

Then, in JOSM: open the folder (File > Open, select all images, or drag
the folder onto the map) to get one photo layer with thumbnails placed at
the landmarks. "Photo layer > Select images" syncs with the data layer.

Usage: python3 landmark_photos.py [--rl] [gtadb_photos_dir] [landmarks.json] [out_dir]
Defaults: ../gtadb.org/map/photos/6  landmarks.json  photos
"""

import json
import math
import os
import shutil
import struct
import sys

R = 6378137.0


def to_latlon(x, y):
    return (math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2),
            math.degrees(x / R))


# --- minimal EXIF writer: injects a GPS IFD into a JPEG --------------------

def rational(n, d=1):
    return struct.pack("<II", n, d)  # little-endian: TIFF header is "II"


def gps_ifd(lat, lon, base=26):
    """Build a little-endian GPS IFD placed at TIFF offset `base`.

    All value offsets are relative to the TIFF header start.
    """
    lat_abs = abs(lat)
    lon_abs = abs(lon)
    # data area starts after the IFD itself: 2 + 5*12 + 4 = 66 bytes
    # version(BYTE[4]) + latRef(ASCII[2]+pad) + lonRef(ASCII[2]+pad) = 12 bytes,
    # then lat 3x8 and lon 3x8 rationals
    data = (b"\x02\x03\x00\x00"
            + (b"N\x00\x00\x00" if lat >= 0 else b"S\x00\x00\x00")
            + (b"W\x00\x00\x00" if lon < 0 else b"E\x00\x00\x00"))
    lat_off = base + 66 + 12
    lon_off = lat_off + 24
    def dms(v):
        deg = int(v)
        minutes = int((v - deg) * 60)
        seconds = ((v * 60) - deg * 60 - minutes) * 60
        return deg, minutes, seconds

    lat_rat = b"".join(rational(int(round(v * 10000)), 10000) for v in dms(lat_abs))
    lon_rat = b"".join(rational(int(round(v * 10000)), 10000) for v in dms(lon_abs))
    data = data + lat_rat + lon_rat

    def entry(tag, typ, count, value_bytes):
        return struct.pack("<HHI", tag, typ, count) + value_bytes.ljust(4, b"\0")

    # version BYTE[4], latRef ASCII[2], lat RATIONAL[3], lonRef ASCII[2],
    # lon RATIONAL[3]
    entries = [
        entry(0x0000, 1, 4, data[0:4]),                 # version
        entry(0x0001, 2, 2, data[4:6]),                 # lat ref
        entry(0x0002, 5, 3, struct.pack("<I", lat_off)),
        entry(0x0003, 2, 2, data[8:10]),                # lon ref
        entry(0x0004, 5, 3, struct.pack("<I", lon_off)),
    ]
    ifd = struct.pack("<H", len(entries)) + b"".join(entries) + struct.pack("<I", 0)
    return ifd + data


def exif_app1(lat, lon):
    # layout inside the TIFF block: header (8 bytes) + IFD0 (2 + 12 + 4 = 18)
    # -> GPS IFD at offset 26
    ifd0 = (struct.pack("<H", 1)
            + struct.pack("<HHI", 0x8825, 4, 1) + struct.pack("<I", 26)
            + struct.pack("<I", 0))
    tiff = b"II" + struct.pack("<H", 42) + struct.pack("<I", 8) + ifd0
    tiff += gps_ifd(lat, lon, base=26)
    body = b"Exif\x00\x00" + tiff
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


def inject_gps(jpeg_bytes, lat, lon):
    """Insert an APP1 EXIF segment right after SOI (replacing any EXIF)."""
    if jpeg_bytes[:2] != b"\xff\xd8":
        raise ValueError("not a JPEG")
    rest = jpeg_bytes[2:]
    # strip existing APP1/APP0/APP segments until first non-APP marker,
    # dropping any pre-existing EXIF
    out = b"\xff\xd8"
    while rest[:2] in (b"\xff\xe0", b"\xff\xe1"):
        seglen = struct.unpack(">H", rest[2:4])[0]
        rest = rest[2 + seglen:]
    return out + exif_app1(lat, lon) + rest


# --- main -------------------------------------------------------------------

def main():
    args = [a for a in sys.argv[1:] if a != "--rl"]
    kinds = ("ig", "rl") if "--rl" in sys.argv[1:] else ("ig",)
    base = os.path.dirname(os.path.abspath(__file__))
    photos_src = (args[0] if len(args) > 0
                  else os.path.join(base, "..", "gtadb.org", "map", "photos", "6"))
    src_json = (args[1] if len(args) > 1
                else os.path.join(base, "..", "gtadb.org", "map", "data", "6", "landmarks.json"))
    out_dir = args[2] if len(args) > 2 else os.path.join(base, "photos")

    with open(src_json, encoding="utf-8") as f:
        landmarks = json.load(f)

    os.makedirs(out_dir, exist_ok=True)
    copied = missing_ig = no_photo = 0
    for key in sorted(landmarks, key=lambda k: int(k[1:])):
        item = landmarks[key]
        name = item[0].split(", ")[0]
        if name in ("", "?"):
            name = "unknown"
        safe_name = "".join(c if c.isalnum() or c in " -_." else "_"
                            for c in name).strip("_ ")[:80]
        if not item[1]:
            missing_ig += 1
            continue
        lat, lon = to_latlon(*item[1])
        for kind in kinds:
            src = os.path.join(photos_src, f"{key},{kind}.jpg")
            if not os.path.exists(src):
                no_photo += 1
                continue
            dst = os.path.join(out_dir, f"{key} {safe_name} ({kind}).jpg")
            with open(src, "rb") as fh:
                data = fh.read()
            try:
                data = inject_gps(data, lat, lon)
            except ValueError as e:
                print(f"skip {src}: {e}", file=sys.stderr)
                continue
            with open(dst, "wb") as fh:
                fh.write(data)
            copied += 1

    print(f"wrote {copied} geotagged photos to {out_dir} "
          f"({missing_ig} landmarks without IG coordinates, "
          f"{no_photo} referenced photo files missing)")


if __name__ == "__main__":
    main()
