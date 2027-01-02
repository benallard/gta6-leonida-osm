#!/usr/bin/env python3
"""The command "feuille". Also works without installing: python3 path/to/src/feuille build MAP"""
import argparse
import sys
from pathlib import Path

if not __package__:
    # Started as a folder or a file, like QGIS's Python is: it doesn't have this package. Load it from
    # here, without adding anything to the search path that could get in the way of QGIS's own modules.
    import importlib.util
    here = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if not p or Path(p).resolve() != here]
    spec = importlib.util.spec_from_file_location("feuille", here / "__init__.py", submodule_search_locations=[str(here)])
    sys.modules["feuille"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sys.modules["feuille"])

from feuille import build, qgzdiff, relief
from feuille.tools import continue_in_qgis_python, in_qgis_python


def the_only_map():
    """The map file in the current folder, if there is just one."""
    found = [f for f in sorted(Path.cwd().glob("*.yaml"))
             if any(line.rstrip() == "map:" for line in f.read_text(encoding="utf-8").splitlines())]
    if len(found) != 1:
        sys.exit("Which map? " + ("Here are " + ", ".join(f.name for f in found) if found
                                  else "There is no map file in this folder") + ".")
    return found[0]


def main():
    ap = argparse.ArgumentParser(prog="feuille", description="Printed maps from OpenStreetMap files, made with QGIS.")
    commands = ap.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for name, module, about in (("build", build, "make the QGIS project of a map"),
                                ("relief", relief, "make its contours, hillshade and sea depths (once)")):
        p = commands.add_parser(name, help=about, description=module.__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
        p.add_argument("map", nargs="?", type=Path, help="the map file (default: the only one in this folder)")
        module.options(p)
        p.add_argument("--ogr2ogr", help="path to ogr2ogr if it isn't found by itself")
        p.add_argument("--qgis-python", help="path to QGIS's Python if it isn't found by itself")
        p.set_defaults(run=module.run)
    p = commands.add_parser("text", help="print a .qgz as text, to compare it", description=qgzdiff.__doc__,
                            formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("qgz", type=Path)
    args = ap.parse_args()
    if args.command == "text":
        return qgzdiff.print_text(args.qgz)
    if not in_qgis_python():
        continue_in_qgis_python(args.qgis_python)
    from feuille.maps import Map
    args.run(Map(args.map or the_only_map()), args)


if __name__ == "__main__":
    main()
