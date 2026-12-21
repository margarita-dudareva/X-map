import unittest

from core.feature_store import FeatureStore
from core.topology import (
    weld_vertices, snap_to_edges, close_gaps, close_gaps_in_store,
    restore_geometries,
)


class TestWeld(unittest.TestCase):
    def test_close_vertices_merge_to_mean(self):
        a = [(0, 0), (10, 0), (10, 10), (0, 10)]
        b = [(10.4, 0.2), (20, 0), (20, 10), (10.2, 10.2)]
        (na, nb), moved = weld_vertices([a, b], [True, True], 1.0)
        self.assertEqual(na[1], nb[0])
        self.assertEqual(na[2], nb[3])
        self.assertAlmostEqual(na[1][0], 10.2)
        self.assertEqual(moved, 4)

    def test_far_vertices_untouched(self):
        a = [(0, 0), (10, 0), (10, 10)]
        (na,), moved = weld_vertices([a], [True], 1.0)
        self.assertEqual(na, a)
        self.assertEqual(moved, 0)

    def test_chain_is_not_collapsed(self):
        # шаг 0.8 при допуске 1.0 — цепочка не должна схлопнуться в одну точку
        line = [(i * 0.8, 0.0) for i in range(6)]
        (nl,), _ = weld_vertices([line], [False], 1.0)
        self.assertGreater(len(nl), 2)

    def test_degenerate_polygon_is_kept(self):
        tiny = [(0, 0), (0.1, 0), (0, 0.1)]
        (nt,), moved = weld_vertices([tiny], [True], 1.0)
        self.assertEqual(nt, tiny)
        self.assertEqual(moved, 0)

    def test_zero_tolerance_is_noop(self):
        a = [(0, 0), (1, 0), (1, 1)]
        (na,), moved = weld_vertices([a], [True], 0)
        self.assertEqual(na, a)


class TestSnapToEdges(unittest.TestCase):
    def test_t_junction_gets_shared_vertex(self):
        big = [(0, 0), (20, 0), (20, 10), (0, 10)]
        # угол маленькой комнаты почти лежит на нижнем ребре большой
        small = [(8, 10.5), (12, 10.5), (12, 20), (8, 20)]
        (nb, ns), snapped = snap_to_edges([big, small], [True, True], 1.0)
        self.assertEqual(snapped, 2)
        self.assertIn((8, 10), ns)
        self.assertIn((12, 10), ns)
        # в верхнее ребро большой комнаты вставлены те же точки
        self.assertIn((8, 10), nb)
        self.assertIn((12, 10), nb)
        # порядок вершин на ребре сохранён (от (20,10) к (0,10))
        i12, i8 = nb.index((12, 10)), nb.index((8, 10))
        self.assertLess(i12, i8)

    def test_own_adjacent_edges_ignored(self):
        poly = [(0, 0), (10, 0), (10, 10), (0, 10)]
        (np_,), snapped = snap_to_edges([poly], [True], 5.0)
        self.assertEqual(snapped, 0)
        self.assertEqual(np_, poly)

    def test_vertex_near_endpoint_snaps_without_insert(self):
        wall = [(0, 0), (10, 0)]
        other = [(10.3, 0.2), (10.3, 5)]
        (nw, no), snapped = snap_to_edges([wall, other], [False, False], 1.0)
        self.assertEqual(len(nw), 2)
        self.assertEqual(no[0], (10, 0))


class TestCloseGaps(unittest.TestCase):
    def test_two_rooms_with_gap_share_wall(self):
        a = [(0, 0), (10, 0), (10, 10), (0, 10)]
        b = [(10.6, 0), (20, 0), (20, 10), (10.6, 10)]
        (na, nb), stats = close_gaps([a, b], [True, True], 1.0)
        self.assertTrue(set(na[1:3]) & set(nb))
        self.assertGreater(stats["welded"], 0)


class TestStore(unittest.TestCase):
    def setUp(self):
        self.store = FeatureStore()
        self.store.add("Polygon", [(0, 0), (10, 0), (10, 10), (0, 10)],
                       obj_id="O-1", floor=1)
        self.store.add("Polygon", [(10.4, 0), (20, 0), (20, 10), (10.4, 10)],
                       obj_id="O-2", floor=1)
        self.store.add("Polygon", [(100, 0), (110, 0), (110, 10)],
                       obj_id="O-3", floor=2)
        self.store.add("Point", (10.1, 0.1), obj_id="P-1", floor=1)

    def test_changes_only_target_floor_and_roundtrips(self):
        before = {k: list(self.store.find("Polygon", k)["geometry"])
                  for k in ("O-1", "O-2", "O-3")}
        stats, snap = close_gaps_in_store(self.store, 1.0, floor=1)
        self.assertEqual(stats["changed"], 2)
        self.assertEqual(self.store.find("Polygon", "O-3")["geometry"], before["O-3"])
        self.assertEqual(self.store.find("Point", "P-1")["geometry"], (10.1, 0.1))
        self.assertEqual(self.store.find("Polygon", "O-1")["geometry"][1],
                         self.store.find("Polygon", "O-2")["geometry"][0])

        restore_geometries(self.store, snap)
        for k in ("O-1", "O-2", "O-3"):
            self.assertEqual(self.store.find("Polygon", k)["geometry"], before[k])

    def test_idempotent(self):
        close_gaps_in_store(self.store, 1.0, floor=1)
        stats, snap = close_gaps_in_store(self.store, 1.0, floor=1)
        self.assertEqual(stats["changed"], 0)
        self.assertEqual(snap, {})


if __name__ == "__main__":
    unittest.main()
