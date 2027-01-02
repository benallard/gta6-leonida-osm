"""
tools.py - find QGIS's programs and its Python on Windows, macOS and Linux.
"""
import glob
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def need_ogr2ogr(given):
    found = given or find_ogr2ogr()
    if not found:
        sys.exit("ogr2ogr not found. It comes with QGIS; give its path with --ogr2ogr.")
    return found


def find_ogr2ogr():
    found = shutil.which("ogr2ogr")
    if found:
        return found
    hits = []
    for pattern in (r"C:\Program Files\QGIS*\bin\ogr2ogr.exe", r"C:\OSGeo4W*\bin\ogr2ogr.exe",
                    os.path.expanduser(r"~\AppData\Local\Programs\OSGeo4W*\bin\ogr2ogr.exe"),
                    "/Applications/QGIS*.app/Contents/MacOS/ogr2ogr",
                    "/Applications/QGIS*.app/Contents/MacOS/bin/ogr2ogr",
                    "/opt/homebrew/bin/ogr2ogr", "/usr/local/bin/ogr2ogr"):
        hits += glob.glob(pattern)
    return sorted(hits)[-1] if hits else None


def gdal_env(ogr):
    """QGIS's GDAL tools need to be told where their data files are when run outside QGIS."""
    ours = os.environ.get("FEUILLE_SETTINGS", "").split(",")       # meant for QGIS's Python only
    env = {k: v for k, v in os.environ.items() if k not in ours}
    share = Path(ogr).resolve().parent.parent
    for var, sub in (("GDAL_DATA", "share/gdal"), ("PROJ_LIB", "share/proj"), ("GDAL_DATA", "apps/gdal/share/gdal"),
                     ("GDAL_DATA", "Resources/gdal"), ("PROJ_LIB", "Resources/proj")):
        if var not in env and (share / sub).is_dir():
            env[var] = str(share / sub)
    return env


def in_qgis_python():
    try:
        import qgis.core    # noqa: F401
        import yaml         # noqa: F401
        return True
    except ImportError:
        return False


def look_inside(app):
    """A macOS app: its Pythons, and the settings they need. The app itself knows where its parts
    are, but its Python doesn't when it is started from outside."""
    pythons, paths, env, homes = [], [], {}, []
    for folder, _, files in os.walk(app / "Contents"):
        folder, files = Path(folder), set(files)
        pythons += [folder / f for f in files
                    if re.fullmatch(r"python(3(\.\d+)?)?", f) and os.access(folder / f, os.X_OK)]
        if "__init__.py" in files:
            # the Processing plugin has a folder called qgis as well, so look for what we need in it
            if (folder.name == "qgis" and (folder / "core" / "__init__.py").is_file()
                    or folder.name == "yaml" and "loader.py" in files):
                if str(folder.parent) not in paths:
                    paths.append(str(folder.parent))
            elif folder.name == "encodings":                # <home>/lib/python3.x/encodings
                homes.append(str(folder.parents[2]))
        if "proj.db" in files:
            env["PROJ_LIB"] = env["PROJ_DATA"] = str(folder)
        if "gdalvrt.xsd" in files:
            env["GDAL_DATA"] = str(folder)
    env["PYTHONPATH"] = os.pathsep.join(paths)
    env["QGIS_PREFIX_PATH"] = str(app / "Contents" / "MacOS")
    pythons.sort(key=lambda p: (p.is_symlink(), str(p)))
    return pythons, [env] + [dict(env, PYTHONHOME=h) for h in homes]


def continue_in_qgis_python(given):
    """Run this same command in the Python that comes with QGIS, and end with its result."""
    if "FEUILLE_SETTINGS" in os.environ:
        sys.exit("QGIS's Python can't load PyQGIS or PyYAML. Try another one with --qgis-python.")
    tries = []                  # (program, extra settings)
    if given:
        app = next((p for p in Path(given).absolute().parents if p.suffix == ".app"), None)
        tries += [(given, env) for env in (look_inside(app)[1] if app else [{}])]
    else:
        for pattern in (r"C:\Program Files\QGIS*\bin\python-qgis*.bat", r"C:\OSGeo4W*\bin\python-qgis*.bat",
                        os.path.expanduser(r"~\AppData\Local\Programs\OSGeo4W*\bin\python-qgis*.bat")):
            tries += [(p, {}) for p in sorted(glob.glob(pattern), reverse=True)]
        for app in sorted(glob.glob("/Applications/QGIS*.app")
                          + glob.glob(os.path.expanduser("~/Applications/QGIS*.app")), reverse=True):
            pythons, envs = look_inside(Path(app))
            if not pythons:
                print(f"No Python program in {app}")
            tries += [(p, env) for p in pythons for env in envs]
        tries.append(("/usr/bin/python3", {}))
    failed, searched = [], set()
    for python, extra in tries:
        searched.update(p for p in extra.get("PYTHONPATH", "").split(os.pathsep) if p)
        # the names of the extra settings, so that gdal_env can take them out again
        env = {**os.environ, **extra, "PYTHONUTF8": "1", "FEUILLE_SETTINGS": ",".join(extra)}
        try:
            test = subprocess.run([str(python), "-c", "import qgis.core, yaml"], env=env,
                                  capture_output=True, text=True)
        except OSError as e:
            failed.append(f"  {python}: {e.strerror}")
            continue
        if test.returncode == 0:
            sys.exit(subprocess.run([str(python), str(Path(__file__).with_name("__main__.py")), *sys.argv[1:]], env=env).returncode)
        why = (test.stderr.strip().splitlines() or [f"stopped with code {test.returncode}"])[-1]
        failed.append(f"  {python}{' (with PYTHONHOME)' if 'PYTHONHOME' in extra else ''}: {why}")
    sys.exit("QGIS's Python not found. Tried:\n" + "\n".join(failed or ["  nothing, there is no QGIS app"])
             + "\nPyQGIS and PyYAML are in: " + (", ".join(sorted(searched)) or "not found in the app")
             + "\nIf you know where it is, give it with --qgis-python PATH.")
