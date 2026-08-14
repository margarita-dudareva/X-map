import json
import os
import tempfile
import unittest

from core.geo import lonlat_to_3857
from core.geojson_io import (
    feature_to_geojson, save_geojson, load_geojson_file, parse_features,
)

DATA_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data", "floor_1")


class TestFeatureToGeoJSON(unittest.TestCase):
    def test_point_round_trip(self):
        lon, lat = 37.6173, 55.7558
        x, y = lonlat_to_3857(lon, lat)
        feature = {"geometry": (x, y),
                   "attrs": {"id": "P-001", "floor": 1}}
        gj = feature_to_geojson("Point", feature)
        self.assertEqual(gj["geometry"]["type"], "Point")
        got_lon, got_lat = gj["geometry"]["coordinates"]
        self.assertAlmostEqual(got_lon, lon, places=9)
        self.assertAlmostEqual(got_lat, lat, places=9)
        self.assertEqual(gj["properties"]["id"], "P-001")

    def test_line_type_is_linestring(self):
        feature = {"geometry": [(0, 0), (100, 100)], "attrs": {"id": "L-001"}}
        gj = feature_to_geojson("Line", feature)
        self.assertEqual(gj["geometry"]["type"], "LineString")
        self.assertEqual(len(gj["geometry"]["coordinates"]), 2)

    def test_relation_type_is_linestring(self):
        feature = {"geometry": [(0, 0), (100, 100)],
                   "attrs": {"id": "R-001", "from": "P-001", "to": "P-002"}}
        gj = feature_to_geojson("Relation", feature)
        self.assertEqual(gj["geometry"]["type"], "LineString")
        self.assertEqual(gj["properties"]["from"], "P-001")

    def test_polygon_wraps_single_ring(self):
        feature = {"geometry": [(0, 0), (10, 0), (10, 10)],
                   "attrs": {"id": "O-001"}}
        gj = feature_to_geojson("Polygon", feature)
        self.assertEqual(gj["geometry"]["type"], "Polygon")
        # Один внешний контур, без дыр
        self.assertEqual(len(gj["geometry"]["coordinates"]), 1)
        self.assertEqual(len(gj["geometry"]["coordinates"][0]), 3)


class TestSaveLoadRoundTrip(unittest.TestCase):
    def test_save_then_load_preserves_data(self):
        features = [
            {"geometry": (100.0, 200.0), "attrs": {"id": "P-001", "floor": 1}},
            {"geometry": (300.0, 400.0), "attrs": {"id": "P-002", "floor": 2}},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "points.geojson")
            save_geojson("Point", features, path, name="points")
            data = load_geojson_file(path)
            self.assertEqual(data["type"], "FeatureCollection")
            parsed = parse_features(data)
            self.assertEqual(len(parsed), 2)
            for (geom_type, geometry, props), orig in zip(parsed, features):
                self.assertEqual(geom_type, "Point")
                self.assertAlmostEqual(geometry[0], orig["geometry"][0], places=3)
                self.assertAlmostEqual(geometry[1], orig["geometry"][1], places=3)
                self.assertEqual(props["id"], orig["attrs"]["id"])

    def test_load_missing_file_returns_none(self):
        self.assertIsNone(load_geojson_file("/nonexistent/path.geojson"))


class TestRelationRoundTrip(unittest.TestCase):
    """Line и Relation (3.2.5) сериализуются в один и тот же GeoJSON-тип
    (LineString) — parse_features должен различать их обратно по наличию
    from/to в properties, а не путать со случайной обычной линией."""

    def test_linestring_with_from_to_parses_as_relation(self):
        features = [{"geometry": [(0.0, 0.0), (100.0, 0.0)],
                     "attrs": {"id": "R-001", "from": "P-001", "to": "P-002"}}]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "relations.geojson")
            save_geojson("Relation", features, path, name="relations")
            parsed = parse_features(load_geojson_file(path))
        self.assertEqual(len(parsed), 1)
        geom_type, geometry, props = parsed[0]
        self.assertEqual(geom_type, "Relation")
        self.assertEqual(props["from"], "P-001")
        self.assertEqual(props["to"], "P-002")

    def test_plain_linestring_without_from_to_stays_line(self):
        features = [{"geometry": [(0.0, 0.0), (100.0, 0.0)],
                     "attrs": {"id": "L-001"}}]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "lines.geojson")
            save_geojson("Line", features, path, name="lines")
            parsed = parse_features(load_geojson_file(path))
        self.assertEqual(parsed[0][0], "Line")


class TestParseFeaturesSkipsEmptyGeometry(unittest.TestCase):
    def test_feature_without_coordinates_is_skipped(self):
        data = {"features": [
            {"type": "Feature", "properties": {"id": "X"},
             "geometry": {"type": "Point", "coordinates": []}},
        ]}
        self.assertEqual(parse_features(data), [])


@unittest.skipUnless(os.path.isdir(DATA_DIR),
                      "data/floor_1 отсутствует в этом окружении")
class TestRealProjectData(unittest.TestCase):
    """Проверка на настоящих файлах, которые записал QGIS-провайдер
    GeoJSON — доказывает совместимость формата, не только round-trip."""

    def test_points_file_parses(self):
        with open(os.path.join(DATA_DIR, "points.geojson"),
                   encoding="utf-8") as f:
            data = json.load(f)
        parsed = parse_features(data)
        self.assertGreater(len(parsed), 0)
        for geom_type, geometry, props in parsed:
            self.assertEqual(geom_type, "Point")
            self.assertEqual(len(geometry), 2)
            self.assertIn("id", props)

    def test_lines_file_parses(self):
        with open(os.path.join(DATA_DIR, "lines.geojson"),
                   encoding="utf-8") as f:
            data = json.load(f)
        parsed = parse_features(data)
        for geom_type, geometry, props in parsed:
            self.assertEqual(geom_type, "Line")
            self.assertGreaterEqual(len(geometry), 2)

    def test_polygons_file_parses(self):
        with open(os.path.join(DATA_DIR, "polygons.geojson"),
                   encoding="utf-8") as f:
            data = json.load(f)
        parsed = parse_features(data)
        for geom_type, geometry, props in parsed:
            self.assertEqual(geom_type, "Polygon")
            self.assertGreaterEqual(len(geometry), 3)


if __name__ == "__main__":
    unittest.main()
