import unittest

from core.polygon_union import union_polygons


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def area(ring):
    return abs(sum(ring[i][0] * ring[(i + 1) % len(ring)][1]
                   - ring[(i + 1) % len(ring)][0] * ring[i][1]
                   for i in range(len(ring)))) / 2


class TestUnion(unittest.TestCase):
    def test_two_adjacent_rects(self):
        ring, holes, _ = union_polygons([rect(0, 0, 10, 10), rect(10, 0, 20, 10)], 1)
        self.assertEqual(sorted(ring), sorted(rect(0, 0, 20, 10)))
        self.assertEqual(holes, 0)

    def test_orientation_of_inputs_does_not_matter(self):
        a = rect(0, 0, 10, 10)[::-1]  # по часовой
        ring, *_ = union_polygons([a, rect(10, 0, 20, 10)], 1)
        self.assertEqual(area(ring), 200)

    def test_t_junction_with_different_subdivision(self):
        big = [(0, 0), (30, 0), (30, 10), (0, 10)]
        # у соседа на общем ребре есть лишние вершины
        small = [(10, 10), (20, 10), (20, 20), (10, 20)]
        wide = [(0, 10), (10, 10), (20, 10), (30, 10), (30, 20), (0, 20)]
        ring, holes, _ = union_polygons([big, wide], 0.5)
        self.assertEqual(area(ring), 600)
        self.assertEqual(sorted(ring), sorted(rect(0, 0, 30, 20)))
        ring2, *_ = union_polygons([big, small], 0.5)
        self.assertEqual(area(ring2), 300 + 100)

    def test_l_shape_not_hull(self):
        ring, *_ = union_polygons([rect(0, 0, 20, 10), rect(0, 10, 10, 20)], 1)
        self.assertEqual(area(ring), 300)  # оболочка дала бы 350 и 5 вершин лишних
        self.assertEqual(len(ring), 6)

    def test_gap_closed_within_tolerance_only(self):
        a, b = rect(0, 0, 30, 30), rect(34, 0, 64, 30)  # зазор 4
        self.assertIsNotNone(union_polygons([a, b], 6).ring)
        self.assertIsNone(union_polygons([a, b], 1).ring)

    def test_disjoint_returns_none(self):
        self.assertEqual(union_polygons([rect(0, 0, 10, 10), rect(50, 0, 60, 10)], 2).ring,
                         None)

    def test_touching_only_at_corner_is_refused(self):
        # общая только точка — «связной области» нет / контур касается себя
        ring, *_ = union_polygons([rect(0, 0, 10, 10), rect(10, 10, 20, 20)], 0.5)
        self.assertIsNone(ring)

    def test_ring_with_hole_drops_hole_and_reports_it(self):
        # четыре прямоугольника «рамкой» вокруг пустого квадрата 10..20
        frame = [rect(0, 0, 30, 10), rect(0, 20, 30, 30),
                 rect(0, 10, 10, 20), rect(20, 10, 30, 20)]
        ring, holes, _ = union_polygons(frame, 0.5)
        self.assertEqual(holes, 1)
        self.assertEqual(area(ring), 900)

    def test_needs_two_polygons(self):
        self.assertIsNone(union_polygons([rect(0, 0, 1, 1)], 1).ring)
        self.assertIsNone(union_polygons([], 1).ring)

    def test_huge_tolerance_does_not_return_garbage(self):
        ring, *_ = union_polygons([rect(0, 0, 10, 10), rect(10, 0, 20, 10)], 1000)
        self.assertIsNone(ring)  # схлопнулось — отказ, а не вырожденная фигура

    def test_tolerance_over_half_of_smallest_side_is_refused(self):
        a, b = rect(0, 0, 10, 10), rect(10, 0, 20, 10)
        self.assertIsNotNone(union_polygons([a, b], 5).ring)   # ровно половина — можно
        self.assertIsNone(union_polygons([a, b], 5.5).ring)


class TestRasterFallback(unittest.TestCase):
    def ragged_pair(self):
        """Соседи с неровной общей границей и разным числом вершин — точное
        сокращение рёбер тут не сходится."""
        left = [(0, 0), (50, 0), (51.3, 20), (49.2, 40), (50.6, 60), (50, 100), (0, 100)]
        right = [(55, 0), (100, 0), (100, 100), (55.4, 100), (56.1, 70), (54.2, 30)]
        return left, right

    def test_exact_flag_for_clean_neighbours(self):
        res = union_polygons([rect(0, 0, 30, 30), rect(30, 0, 60, 30)], 1)
        self.assertFalse(res.approximate)

    def test_ragged_neighbours_merge(self):
        left, right = self.ragged_pair()
        res = union_polygons([left, right], 8)
        self.assertIsNotNone(res.ring)
        self.assertGreater(area(res.ring), 9000)
        self.assertLess(area(res.ring), 10600)

    def test_raster_directly_on_ragged_pair(self):
        from core.polygon_union import _raster_union
        left, right = self.ragged_pair()
        ring, holes = _raster_union([left, right], 8)
        self.assertIsNotNone(ring)
        self.assertEqual(holes, 0)
        # площадь ~ левая + правая + закрытый зазор (около 100x5)
        self.assertGreater(area(ring), 9000)
        self.assertLess(area(ring), 10600)
        xs = [p[0] for p in ring]
        ys = [p[1] for p in ring]
        self.assertAlmostEqual(min(xs), 0, delta=1.5)
        self.assertAlmostEqual(max(xs), 100, delta=1.5)
        self.assertAlmostEqual(min(ys), 0, delta=1.5)
        self.assertAlmostEqual(max(ys), 100, delta=1.5)

    def test_raster_refuses_thin_neck(self):
        from core.polygon_union import _raster_union
        a = rect(0, 0, 40, 40)
        b = rect(40, 38.5, 80, 78.5)  # общая граница ~1.5 px — шейка
        self.assertEqual(_raster_union([a, b], 1), (None, 0))
        c = rect(40, 10, 80, 50)  # общая граница 30 px — нормальный стык
        self.assertIsNotNone(_raster_union([a, c], 1)[0])

    def test_ragged_neighbours_too_far_for_tolerance_refused(self):
        left, right = self.ragged_pair()
        self.assertIsNone(union_polygons([left, right], 1).ring)

    def test_raster_result_is_counter_clockwise_closed_simple_ring(self):
        left, right = self.ragged_pair()
        from core.polygon_union import _raster_union
        ring, _ = _raster_union([left, right], 8)
        self.assertGreater(sum(ring[i][0] * ring[(i + 1) % len(ring)][1]
                               - ring[(i + 1) % len(ring)][0] * ring[i][1]
                               for i in range(len(ring))), 0)
        self.assertEqual(len(set(ring)), len(ring))

    def test_works_far_from_origin_and_negative_coordinates(self):
        left, right = self.ragged_pair()
        shift = lambda ring, dx, dy: [(x + dx, y + dy) for x, y in ring]
        from core.polygon_union import _raster_union
        ring, _ = _raster_union([shift(left, -5000, -3000), shift(right, -5000, -3000)], 8)
        self.assertIsNotNone(ring)
        self.assertAlmostEqual(min(p[0] for p in ring), -5000, delta=1.5)


if __name__ == "__main__":
    unittest.main()
