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


class TestSnapExclude(unittest.TestCase):
    def setUp(self):
        self.store = FeatureStore()
        self.store.add("Line", [(0.0, 0.0), (50.0, 0.0), (100.0, 0.0)], obj_id="L-1")
        self.store.add("Point", (50.0, 30.0), obj_id="P-1")
        self.snapping = SnappingManager(self.store, tolerance_px=10)

    def test_dragged_vertex_does_not_snap_to_itself(self):
        # без exclude курсор у тащимой вершины (50,0) к чему-то липнет
        # (к ней или к её ребру) — из-за этого её нельзя сдвинуть на пару пикселей
        self.assertIsNotNone(self.snapping.snap((53.0, 1.0), 1.0))
        self.assertIsNone(self.snapping.snap(
            (53.0, 1.0), 1.0, exclude=("Line", "L-1", 1)))

    def test_adjacent_edges_excluded_but_other_features_still_snap(self):
        # рядом с тащимой вершиной (50, 0) есть чужая точка (50, 30)
        self.assertEqual(
            self.snapping.snap((50.0, 25.0), 1.0, exclude=("Line", "L-1", 1)),
            (50.0, 30.0))

    def test_exclude_point_feature(self):
        self.assertIsNone(self.snapping.snap(
            (52.0, 30.0), 1.0, exclude=("Point", "P-1", 0)))
