"""Buildings that touch each other are one block."""
from types import SimpleNamespace

import pytest

pytest.importorskip("qgis.core")
from osgeo import ogr, osr                          # noqa: E402

from feuille.build import measure_blocks            # noqa: E402

RULES = {"areas": [{"name": "Large", "tags": "building=*", "block from": 2000}]}


def square(x, y, size):
    return f"POLYGON (({x} {y}, {x + size} {y}, {x + size} {y + size}, {x} {y + size}, {x} {y}))"


def test_blocks(tmp_path):
    file = str(tmp_path / "a.gpkg")
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(3857)
    source = ogr.GetDriverByName("GPKG").CreateDataSource(file)
    layer = source.CreateLayer("multipolygons", srs, ogr.wkbPolygon)
    for name in ("name", "building"):
        layer.CreateField(ogr.FieldDefn(name, ogr.OFTString))
    for name, building, wkt in (("left", "yes", square(0, 0, 40)), ("right", "yes", square(40, 0, 40)),
                                ("alone", "house", square(100, 0, 10)), ("meadow", None, square(0, 0, 500))):
        f = ogr.Feature(layer.GetLayerDefn())
        f["name"] = name
        if building:
            f["building"] = building
        f.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
        layer.CreateFeature(f)
    source = layer = f = None

    measure_blocks(SimpleNamespace(style=RULES, crs="EPSG:3857"), file)

    source = ogr.Open(file)
    size = {f["name"]: f["block_area"] for f in source.GetLayerByName("multipolygons")}
    assert size["left"] == size["right"] == pytest.approx(3200, rel=0.03)
    assert size["alone"] == pytest.approx(100, rel=0.15)
    assert size["meadow"] is None
