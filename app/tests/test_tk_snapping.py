import unittest

from core.feature_store import FeatureStore
from ui.tk_snapping import SnappingManager


class TestSnapToVertex(unittest.TestCase):
    def setUp(self):
        self.store = FeatureStore()
        self.store.add("Point", (100.0, 100.0), obj_id="P-001")
        self.snapping = SnappingManager(self.store, tolerance_px=10)

    def test_snaps_to_nearby_vertex(self):
        result = self.snapping.snap((103.0, 100.0), meters_per_pixel=1.0)
        self.assertEqual(result, (100.0, 100.0))

    def test_no_snap_when_too_far(self):
        result = self.snapping.snap((200.0, 100.0), meters_per_pixel=1.0)
        self.assertIsNone(result)

    def test_tolerance_scales_with_meters_per_pixel(self):
        # 10px * 5 m/px = 50m допуска — точка в 40м должна прилипнуть
        result = self.snapping.snap((140.0, 100.0), meters_per_pixel=5.0)
        self.assertEqual(result, (100.0, 100.0))


class TestSnapToSegment(unittest.TestCase):
    def setUp(self):
        self.store = FeatureStore()
        self.store.add("Line", [(0.0, 0.0), (100.0, 0.0)], obj_id="L-001")
        self.snapping = SnappingManager(self.store, tolerance_px=10)

    def test_snaps_to_projection_on_segment(self):
        result = self.snapping.snap((50.0, 3.0), meters_per_pixel=1.0)
        self.assertAlmostEqual(result[0], 50.0)
        self.assertAlmostEqual(result[1], 0.0)

    def test_returns_globally_nearest_candidate(self):
        # (1, 0.1): проекция на сегмент — (1, 0), расстояние 0.1;
        # вершина (0,0) — расстояние ~1.4. Побеждает более близкая точка
        # сегмента, а не вершина — это и есть корректное поведение snap.
        result = self.snapping.snap((1.0, 0.1), meters_per_pixel=1.0)
        self.assertAlmostEqual(result[0], 1.0)
        self.assertAlmostEqual(result[1], 0.0)


class TestSnapToPolygon(unittest.TestCase):
    def test_snaps_to_polygon_edge(self):
        store = FeatureStore()
        store.add("Polygon", [(0, 0), (10, 0), (10, 10), (0, 10)], obj_id="O-001")
        snapping = SnappingManager(store, tolerance_px=10)
        # (10, 5) лежит точно на правом ребре (10,0)-(10,10)
        result = snapping.snap((11.0, 5.0), meters_per_pixel=1.0)
        self.assertAlmostEqual(result[0], 10.0)
        self.assertAlmostEqual(result[1], 5.0)

    def test_polygon_closing_edge_included(self):
        store = FeatureStore()
        store.add("Polygon", [(0, 0), (10, 0), (10, 10), (0, 10)], obj_id="O-001")
        snapping = SnappingManager(store, tolerance_px=10)
        # (0, 5) лежит на замыкающем ребре (0,10)-(0,0), не входящем в
        # список сегментов без явного замыкания кольца
        result = snapping.snap((-1.0, 5.0), meters_per_pixel=1.0)
        self.assertAlmostEqual(result[0], 0.0)
        self.assertAlmostEqual(result[1], 5.0)


class TestFloorFilter(unittest.TestCase):
    def test_ignores_features_on_other_floors(self):
        store = FeatureStore()
        store.add("Point", (100.0, 100.0), obj_id="P-001", floor=2)
        snapping = SnappingManager(store, tolerance_px=10)
        result = snapping.snap((100.0, 100.0), meters_per_pixel=1.0, floor=1)
        self.assertIsNone(result)

    def test_matches_features_on_requested_floor(self):
        store = FeatureStore()
        store.add("Point", (100.0, 100.0), obj_id="P-001", floor=1)
        snapping = SnappingManager(store, tolerance_px=10)
        result = snapping.snap((100.0, 100.0), meters_per_pixel=1.0, floor=1)
        self.assertEqual(result, (100.0, 100.0))

    def test_floor_none_matches_everything(self):
        store = FeatureStore()
        store.add("Point", (100.0, 100.0), obj_id="P-001", floor=7)
        snapping = SnappingManager(store, tolerance_px=10)
        result = snapping.snap((100.0, 100.0), meters_per_pixel=1.0)
        self.assertEqual(result, (100.0, 100.0))


if __name__ == "__main__":
    unittest.main()
