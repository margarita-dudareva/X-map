import math
import unittest

from core.geometry import (
    bbox_of_points, bbox_intersects, point_in_rect, point_in_radius,
    point_in_polygon, line_intersects_rect, polygon_intersects_rect,
    centroid, move_vertex, nearest_vertex_index, closest_point_on_segment,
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


if __name__ == "__main__":
    unittest.main()
