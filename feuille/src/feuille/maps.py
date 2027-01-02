"""
maps.py - read a map file and the style it builds on.

The map file says what is special about one map: where its data is, its projection, its sheet, and
whatever differs from the base style. Everything that is made goes in the folder of the map file, so
give each map its own folder.
"""
import sys
from pathlib import Path

import yaml

STYLE = Path(__file__).resolve().parent / "style.yaml"
LAND = ("coastline", "sheet")
UNSTYLED = ("pink", "hidden")


def read_yaml(path):
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as e:
        sys.exit(f"Can't read {path}: {e.strerror}")
    except yaml.YAMLError as e:
        sys.exit(f"{path.name} isn't valid YAML:\n{e}")


def named(x):
    return isinstance(x, list) and all(isinstance(e, dict) and "name" in e for e in x)


def merge(base, own):
    """The base style with a map's own settings over it. In a list of rules, the one with the same
    name is changed; a new one goes in front of the others. Any other list is replaced."""
    if isinstance(base, dict) and isinstance(own, dict):
        return {**base, **{k: merge(base[k], v) if k in base else v for k, v in own.items()}}
    if named(base) and named(own):
        changes, known = {e["name"]: e for e in own}, {e["name"] for e in base}
        return ([e for e in own if e["name"] not in known]
                + [merge(e, changes[e["name"]]) if e["name"] in changes else e for e in base])
    return own


class Map:
    def __init__(self, path):
        path = Path(path).resolve()
        own = read_yaml(path)
        about = own.pop("map", None) or sys.exit(f"{path.name} has no section 'map'")
        for key in ("osm", "crs", "land"):
            if key not in about:
                sys.exit(f"{path.name}: '{key}' is missing in the section 'map'")
        if about["land"] not in LAND:
            sys.exit(f"{path.name}: land can be {' or '.join(LAND)}, not '{about['land']}'")
        unstyled = about.get("not styled", "pink")
        if unstyled not in UNSTYLED:
            sys.exit(f"{path.name}: not styled can be {' or '.join(UNSTYLED)}, not '{unstyled}'")
        self.show_unstyled = unstyled == "pink"
        self.file, self.folder = path, path.parent
        self.osm = self.folder / about["osm"]
        self.elevation = self.folder / about["elevation"] if "elevation" in about else None
        self.crs, self.land, self.seabed = about["crs"], about["land"], about.get("seabed", False)
        self.style = merge(read_yaml(self.folder / about["base style"] if "base style" in about else STYLE), own)
        # what is made
        self.relief = self.folder / "relief"
        self.conf = self.folder / "osmconf.ini"
        self.gpkg, self.project, self.previous = (
            self.folder / (path.stem + end) for end in (".gpkg", ".qgz", ".previous.qgz"))

    def extent(self):
        """What the sheet shows: west, south, east, north in the map's projection."""
        poster = self.style["poster"]
        (x, y), metres = poster["centre"], poster["scale"] / 1000         # per millimetre
        w, h = poster["map"]["width"] * metres / 2, poster["map"]["height"] * metres / 2
        return x - w, y - h, x + w, y + h
