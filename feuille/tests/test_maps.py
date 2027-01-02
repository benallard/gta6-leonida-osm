import pytest

pytest.importorskip("yaml")
from feuille.maps import Map, merge     # noqa: E402

MAP = """
map: {osm: a.osm, crs: "EPSG:2154", land: sheet}
poster: {centre: [1000, 2000], scale: 10000, map: {width: 100, height: 200}}
"""


def test_a_rule_with_the_same_name_is_changed_and_a_new_one_goes_first():
    base = [{"name": "A", "size": 1, "colour": "red"}, {"name": "Others", "size": 2}]
    own = [{"name": "A", "size": 5}, {"name": "New", "size": 9}]
    assert merge(base, own) == [{"name": "New", "size": 9}, {"name": "A", "size": 5, "colour": "red"},
                                {"name": "Others", "size": 2}]


def test_other_lists_are_replaced():
    assert merge({"depths": [1, 2], "width": 3}, {"depths": [7]}) == {"depths": [7], "width": 3}


def test_map_file(tmp_path):
    file = tmp_path / "town.yaml"
    file.write_text(MAP, encoding="utf-8")
    chart = Map(file)
    assert chart.extent() == (500, 1000, 1500, 3000)
    assert chart.project == tmp_path.resolve() / "town.qgz"
    assert chart.style["roads"]                 # from the base style


def test_unknown_land(tmp_path):
    file = tmp_path / "town.yaml"
    file.write_text(MAP.replace("land: sheet", "land: moon"), encoding="utf-8")
    with pytest.raises(SystemExit, match="land can be"):
        Map(file)
