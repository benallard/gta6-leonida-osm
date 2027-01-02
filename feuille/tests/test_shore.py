"""Areas that go further than the land they are on."""
from types import SimpleNamespace

import pytest

pytest.importorskip("qgis.core")
from osgeo import ogr, osr                          # noqa: E402

from feuille.build import over_the_shore            # noqa: E402

STYLE = {"areas": [{"name": "Land", "tags": "natural=coastline"},
                   {"name": "Forest", "tags": "natural=wood", "only on": "Land"},
                   {"name": "Beach", "tags": "natural=beach"}]}


def box(west, east):
    return f"POLYGON (({west} 0, {east} 0, {east} 100, {west} 100, {west} 0))"


def test_over_the_shore(tmp_path):
    file = str(tmp_path / "a.gpkg")
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(3857)
    source = ogr.GetDriverByName("GPKG").CreateDataSource(file)
    layer = source.CreateLayer("multipolygons", srs, ogr.wkbPolygon)
    for name in ("osm_id", "osm_way_id", "name", "natural"):
        layer.CreateField(ogr.FieldDefn(name, ogr.OFTString))
    for way, natural, wkt in (("1", "coastline", box(0, 1000)), ("2", "wood", box(900, 1020)),
                              ("3", "wood", box(100, 200)), ("4", "wood", box(900, 1000.5)),
                              ("5", "beach", box(900, 1100))):
        f = ogr.Feature(layer.GetLayerDefn())
        f["osm_way_id"], f["natural"] = way, natural
        f.SetGeometry(ogr.CreateGeometryFromWkt(wkt))
        layer.CreateFeature(f)
    source = layer = f = None

    (found,) = over_the_shore(SimpleNamespace(style=STYLE, crs="EPSG:3857", gpkg=file))
    m2, rule, name, which, y, x = found
    assert m2 == pytest.approx(2000)
    assert (rule, name, which) == ("Forest", "", "way 2")
    assert 1000 < x < 1020
