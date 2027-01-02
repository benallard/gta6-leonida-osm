"""The land on a sheet of 10 x 10. In OSM the land is on the left of the coastline."""
import pytest

pytest.importorskip("qgis.core")
from qgis.core import QgsGeometry, QgsRectangle     # noqa: E402

from feuille.build import land_on_sheet             # noqa: E402


@pytest.mark.parametrize("coast, area", [
    pytest.param([], 100, id="inland"),
    pytest.param([[(-1, 4), (5, 4), (11, 4)]], 60, id="land in the north"),
    pytest.param([[(11, 4), (5, 4), (-1, 4)]], 40, id="land in the south"),
    pytest.param([[(-1, 4), (5, 4)], [(5, 4), (11, 4)]], 60, id="in two ways"),
    pytest.param([[(6, -1), (6, 3), (3, 3), (3, -1)]], 9, id="peninsula"),
    pytest.param([[(3, -1), (3, 3), (6, 3), (6, -1)]], 91, id="bay"),
    pytest.param([[(-1, 8), (11, 8)], [(2, 2), (4, 2), (4, 4)], [(4, 4), (2, 4), (2, 2)]], 24, id="island in two ways"),
])
def test_land(coast, area):
    box = QgsGeometry.fromRect(QgsRectangle(0, 0, 10, 10))
    assert sum(p.area() for p in land_on_sheet(box, coast)) == pytest.approx(area)
