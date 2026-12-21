import math
import unittest

from core.geometry import (
    bbox_of_points, bbox_intersects, point_in_rect, point_in_radius,
    point_in_polygon, line_intersects_rect, polygon_intersects_rect,
    centroid, move_vertex, nearest_vertex_index, closest_point_on_segment,
    circle_to_polygon, ellipse_to_polygon, square_from_center,
    nearest_segment_index, insert_vertex, delete_vertex, translate_points,
    convex_hull,
)


class TestBBox(unittest.TestCase):
    def test_bbox_of_points(self):
        self.assertEqual(
            bbox_of_points([(0, 0), (5, 2), (-1, 8)]), (-1, 0, 5, 8))

    def test_bbox_intersects_overlapping(self):
        self.assertTrue(bbox_intersects((0, 0, 5, 5), (3, 3, 8, 8)))

    def test_bbox_intersects_disjoint(self):
        self.assertFalse(bbox_intersects((0, 0, 1, 1), (5, 5, 6, 6)))

    def test_bbox_intersects_touching_edge(self):
        self.assertTrue(bbox_intersects((0, 0, 5, 5), (5, 0, 10, 5)))


class TestPointChecks(unittest.TestCase):
    def test_point_in_rect(self):
        self.assertTrue(point_in_rect((2, 2), (0, 0, 5, 5)))
        self.assertFalse(point_in_rect((6, 2), (0, 0, 5, 5)))

    def test_point_in_radius(self):
        self.assertTrue(point_in_radius((3, 4), (0, 0), 5))
        self.assertFalse(point_in_radius((3, 4), (0, 0), 4.9))


class TestPointInPolygon(unittest.TestCase):
    SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]

    def test_inside(self):
        self.assertTrue(point_in_polygon((5, 5), self.SQUARE))

    def test_outside(self):
        self.assertFalse(point_in_polygon((15, 5), self.SQUARE))

    def test_concave_polygon(self):
        # "C"-образная фигура: точка во впадине не должна засчитаться
        c_shape = [(0, 0), (10, 0), (10, 10), (0, 10),
                   (0, 7), (7, 7), (7, 3), (0, 3)]
        self.assertFalse(point_in_polygon((3, 5), c_shape))
        self.assertTrue(point_in_polygon((8, 5), c_shape))


class TestLineIntersectsRect(unittest.TestCase):
    def test_line_crossing_rect(self):
        line = [(-5, 0), (5, 0)]
        self.assertTrue(line_intersects_rect(line, (-1, -1, 1, 1)))

    def test_line_far_from_rect(self):
        line = [(-5, 100), (5, 100)]
        self.assertFalse(line_intersects_rect(line, (-1, -1, 1, 1)))

    def test_endpoint_inside_rect(self):
        line = [(0, 0), (100, 100)]
        self.assertTrue(line_intersects_rect(line, (-1, -1, 1, 1)))


class TestPolygonIntersectsRect(unittest.TestCase):
    SQUARE = [(0, 0), (10, 0), (10, 10), (0, 10)]

    def test_rect_inside_polygon_fill(self):
        # Клик в середину заливки, не задевая границу
        self.assertTrue(polygon_intersects_rect(self.SQUARE, (4, 4, 6, 6)))

    def test_rect_touching_boundary(self):
        self.assertTrue(polygon_intersects_rect(self.SQUARE, (-1, -1, 1, 1)))

    def test_rect_outside_polygon(self):
        self.assertFalse(
            polygon_intersects_rect(self.SQUARE, (20, 20, 21, 21)))


class TestCentroid(unittest.TestCase):
    def test_point_centroid(self):
        self.assertEqual(centroid("Point", [(3, 4)]), (3, 4))

    def test_line_centroid_is_vertex_average(self):
        cx, cy = centroid("Line", [(0, 0), (10, 0), (10, 10)])
        self.assertAlmostEqual(cx, 20 / 3)
        self.assertAlmostEqual(cy, 10 / 3)

    def test_relation_centroid_is_midpoint(self):
        """Регрессия: клик по связи в левой панели вызывает centroid() для
        центрирования карты — раньше "Relation" не был известен centroid()
        и падал ValueError (см. traceback в run_macos.sh)."""
        cx, cy = centroid("Relation", [(0, 0), (10, 20)])
        self.assertAlmostEqual(cx, 5.0)
        self.assertAlmostEqual(cy, 10.0)

    def test_square_centroid(self):
        square = [(0, 0), (10, 0), (10, 10), (0, 10)]
        cx, cy = centroid("Polygon", square)
        self.assertAlmostEqual(cx, 5.0)
        self.assertAlmostEqual(cy, 5.0)

    def test_triangle_centroid(self):
        tri = [(0, 0), (6, 0), (0, 6)]
        cx, cy = centroid("Polygon", tri)
        self.assertAlmostEqual(cx, 2.0)
        self.assertAlmostEqual(cy, 2.0)

    def test_unknown_geom_type_raises(self):
        with self.assertRaises(ValueError):
            centroid("Blob", [(0, 0)])

    def test_circle_centroid_precise_at_realistic_epsg3857_coords(self):
        """Регрессия: формула шнурков в СЫРЫХ координатах EPSG:3857
        (порядок 10^6-10^7) вычитает два огромных близких по величине
        произведения x*y — для круга/овала из 64 близких вершин
        (circle_to_polygon) это катастрофическая потеря точности:
        центроид уезжал от самой фигуры на сотни километров, из-за чего
        клик по такому объекту в левой панели уводил карту в случайную
        точку планеты (и оттуда не получалось нормально зумиться —
        подгружались тайлы для места, где нет данных)."""
        cx0, cy0 = 4175000.0, 7510000.0
        circle = circle_to_polygon((cx0, cy0), 0.05, 64)  # 5-сантиметровый круг
        cx, cy = centroid("Polygon", circle)
        self.assertAlmostEqual(cx, cx0, places=6)
        self.assertAlmostEqual(cy, cy0, places=6)


class TestVertexOps(unittest.TestCase):
    def test_move_vertex_does_not_mutate_original(self):
        points = [(0, 0), (1, 1), (2, 2)]
        moved = move_vertex(points, 1, (9, 9))
        self.assertEqual(moved, [(0, 0), (9, 9), (2, 2)])
        self.assertEqual(points, [(0, 0), (1, 1), (2, 2)])

    def test_nearest_vertex_within_tolerance(self):
        points = [(0, 0), (10, 10), (20, 0)]
        self.assertEqual(nearest_vertex_index(points, (10, 11), 2), 1)

    def test_nearest_vertex_outside_tolerance(self):
        points = [(0, 0), (10, 10), (20, 0)]
        self.assertIsNone(nearest_vertex_index(points, (10, 20), 2))

    def test_insert_vertex_does_not_mutate_original(self):
        points = [(0, 0), (10, 0)]
        result = insert_vertex(points, 0, (5, 0))
        self.assertEqual(result, [(0, 0), (5, 0), (10, 0)])
        self.assertEqual(points, [(0, 0), (10, 0)])

    def test_insert_vertex_at_last_segment_appends(self):
        points = [(0, 0), (10, 0), (20, 0)]
        result = insert_vertex(points, 1, (15, 0))
        self.assertEqual(result, [(0, 0), (10, 0), (15, 0), (20, 0)])

    def test_delete_vertex_does_not_mutate_original(self):
        points = [(0, 0), (10, 0), (20, 0)]
        result = delete_vertex(points, 1)
        self.assertEqual(result, [(0, 0), (20, 0)])
        self.assertEqual(points, [(0, 0), (10, 0), (20, 0)])

    def test_nearest_segment_open_line_within_tolerance(self):
        points = [(0, 0), (10, 0), (10, 10)]
        # середина первого сегмента
        self.assertEqual(nearest_segment_index(points, (5, 0.5), 1.0), 0)
        # середина второго сегмента
        self.assertEqual(nearest_segment_index(points, (10, 5), 1.0), 1)

    def test_nearest_segment_open_line_ignores_closing_edge(self):
        points = [(0, 0), (10, 0), (10, 10)]
        # рядом с "закрывающим" ребром (10,10)->(0,0), но closed=False —
        # для Line такого ребра нет вообще
        self.assertIsNone(nearest_segment_index(points, (5, 5), 1.0, closed=False))

    def test_nearest_segment_polygon_finds_closing_edge(self):
        points = [(0, 0), (10, 0), (10, 10), (0, 10)]
        # середина ребра (0,10)->(0,0) — существует только если closed=True
        idx = nearest_segment_index(points, (0, 5), 1.0, closed=True)
        self.assertEqual(idx, 3)
        insert_at_close = insert_vertex(points, idx, (0, 5))
        self.assertEqual(insert_at_close[-1], (0, 5))  # добавилась в конец

    def test_nearest_segment_outside_tolerance_returns_none(self):
        points = [(0, 0), (10, 0)]
        self.assertIsNone(nearest_segment_index(points, (5, 5), 1.0))

    def test_translate_points_shifts_all_by_same_delta(self):
        points = [(0, 0), (10, 0), (10, 10)]
        self.assertEqual(translate_points(points, 5, -3),
                          [(5, -3), (15, -3), (15, 7)])

    def test_translate_points_does_not_mutate_original(self):
        points = [(0, 0), (10, 0)]
        translate_points(points, 1, 1)
        self.assertEqual(points, [(0, 0), (10, 0)])


class TestClosestPointOnSegment(unittest.TestCase):
    def test_projection_onto_middle(self):
        pt = closest_point_on_segment((5, 5), (0, 0), (10, 0))
        self.assertAlmostEqual(pt[0], 5.0)
        self.assertAlmostEqual(pt[1], 0.0)

    def test_clamped_to_start(self):
        pt = closest_point_on_segment((-5, 5), (0, 0), (10, 0))
        self.assertEqual(pt, (0, 0))

    def test_clamped_to_end(self):
        pt = closest_point_on_segment((15, 5), (0, 0), (10, 0))
        self.assertEqual(pt, (10, 0))

    def test_degenerate_segment(self):
        pt = closest_point_on_segment((5, 5), (1, 1), (1, 1))
        self.assertEqual(pt, (1, 1))


class TestShapePolygons(unittest.TestCase):
    """3.2.4: круг/овал/квадрат хранятся как обычный Polygon."""

    def test_circle_vertices_lie_on_circle_at_given_radius(self):
        points = circle_to_polygon((10, 20), 5.0, n=64)
        self.assertEqual(len(points), 64)
        for x, y in points:
            self.assertAlmostEqual(math.hypot(x - 10, y - 20), 5.0)

    def test_circle_centroid_is_center(self):
        cx, cy = centroid("Polygon", circle_to_polygon((3, -4), 7.0))
        self.assertAlmostEqual(cx, 3.0, places=3)
        self.assertAlmostEqual(cy, -4.0, places=3)

    def test_ellipse_axis_aligned_bbox_matches_semi_axes(self):
        points = ellipse_to_polygon((0, 0), 10.0, 4.0, 0.0, n=64)
        x0, y0, x1, y1 = bbox_of_points(points)
        self.assertAlmostEqual(x0, -10.0, places=2)
        self.assertAlmostEqual(x1, 10.0, places=2)
        self.assertAlmostEqual(y0, -4.0, places=2)
        self.assertAlmostEqual(y1, 4.0, places=2)

    def test_ellipse_rotated_90deg_swaps_axes(self):
        points = ellipse_to_polygon((0, 0), 10.0, 4.0, math.pi / 2, n=64)
        x0, y0, x1, y1 = bbox_of_points(points)
        self.assertAlmostEqual(x0, -4.0, places=2)
        self.assertAlmostEqual(x1, 4.0, places=2)
        self.assertAlmostEqual(y0, -10.0, places=2)
        self.assertAlmostEqual(y1, 10.0, places=2)

    def test_circle_is_ellipse_with_equal_semi_axes(self):
        circle = circle_to_polygon((1, 1), 6.0, n=32)
        ellipse = ellipse_to_polygon((1, 1), 6.0, 6.0, 0.0, n=32)
        self.assertEqual(circle, ellipse)

    def test_square_from_center_corners(self):
        corners = square_from_center((5, 5), 2.0)
        self.assertEqual(corners, [(3, 3), (7, 3), (7, 7), (3, 7)])

    def test_square_centroid_is_center(self):
        cx, cy = centroid("Polygon", square_from_center((-2, 3), 4.0))
        self.assertAlmostEqual(cx, -2.0)
        self.assertAlmostEqual(cy, 3.0)


class TestConvexHull(unittest.TestCase):
    """Приближение объединения полигонов при merge (ObjectManager.merge) —
    настоящего union произвольных полигонов в проекте нет."""

    def test_drops_interior_point(self):
        square_plus_center = [(0, 0), (10, 0), (10, 10), (0, 10), (5, 5)]
        self.assertEqual(set(convex_hull(square_plus_center)),
                          {(0, 0), (10, 0), (10, 10), (0, 10)})

    def test_two_points_returned_as_is(self):
        self.assertEqual(convex_hull([(0, 0), (5, 5)]), [(0, 0), (5, 5)])

    def test_collinear_points_collapse_to_endpoints(self):
        self.assertEqual(convex_hull([(0, 0), (5, 0), (10, 0)]), [(0, 0), (10, 0)])

    def test_merges_two_adjacent_squares_into_combined_rectangle(self):
        left = [(0, 0), (10, 0), (10, 10), (0, 10)]
        right = [(10, 0), (20, 0), (20, 10), (10, 10)]
        self.assertEqual(set(convex_hull(left + right)),
                          {(0, 0), (20, 0), (20, 10), (0, 10)})

    def test_does_not_mutate_original(self):
        points = [(0, 0), (10, 0), (10, 10), (0, 10)]
        convex_hull(points)
        self.assertEqual(points, [(0, 0), (10, 0), (10, 10), (0, 10)])


if __name__ == "__main__":
    unittest.main()
