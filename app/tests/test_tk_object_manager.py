import unittest

from core.feature_store import FeatureStore
from ui.tk_undo import UndoManager
from ui.tk_object_manager import ObjectManager


def make_mgr():
    store = FeatureStore()
    undo = UndoManager()
    return ObjectManager(store, undo), store, undo


class TestCreate(unittest.TestCase):
    def test_create_point_assigns_sequential_id(self):
        mgr, store, _ = make_mgr()
        id1 = mgr.create_point(0, 0)
        id2 = mgr.create_point(1, 1)
        self.assertEqual(id1, "P-001")
        self.assertEqual(id2, "P-002")
        self.assertEqual(store.find("Point", "P-001")["geometry"], (0, 0))

    def test_create_uses_current_floor(self):
        mgr, store, _ = make_mgr()
        mgr.current_floor = 3
        obj_id = mgr.create_point(0, 0)
        self.assertEqual(store.find("Point", obj_id)["attrs"]["floor"], 3)

    def test_create_emits_object_created(self):
        mgr, _, _ = make_mgr()
        received = []
        mgr.object_created.connect(lambda *a: received.append(a))
        obj_id = mgr.create_line([(0, 0), (1, 1)])
        self.assertEqual(received, [(obj_id, "Line", 1)])

    def test_create_pushes_undo_entry(self):
        mgr, _, undo = make_mgr()
        mgr.create_polygon([(0, 0), (1, 0), (1, 1)])
        self.assertFalse(undo.is_empty())


class TestCreateRelation(unittest.TestCase):
    """3.2.5: связь — направленная линия между двумя уже существующими
    точками, geometry снимается с их координат в момент создания."""

    def test_create_relation_snapshots_point_geometry(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_point(0, 0)
        p2 = mgr.create_point(10, 20)
        rel_id = mgr.create_relation(p1, p2)
        self.assertEqual(rel_id, "R-001")
        f = store.find("Relation", rel_id)
        self.assertEqual(f["geometry"], [(0, 0), (10, 20)])
        self.assertEqual(f["attrs"]["from"], p1)
        self.assertEqual(f["attrs"]["to"], p2)

    def test_create_relation_missing_point_returns_none(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_point(0, 0)
        self.assertIsNone(mgr.create_relation(p1, "P-999"))
        self.assertEqual(store.count("Relation"), 0)

    def test_create_relation_emits_object_created(self):
        mgr, _, _ = make_mgr()
        p1 = mgr.create_point(0, 0)
        p2 = mgr.create_point(1, 1)
        received = []
        mgr.object_created.connect(lambda *a: received.append(a))
        rel_id = mgr.create_relation(p1, p2)
        self.assertIn((rel_id, "Relation", 1), received)

    def test_create_relation_pushes_undo_entry(self):
        mgr, _, undo = make_mgr()
        p1 = mgr.create_point(0, 0)
        p2 = mgr.create_point(1, 1)
        mgr.create_relation(p1, p2)
        popped = undo.pop()
        self.assertEqual(popped["action"], "create")
        self.assertEqual(popped["geom_type"], "Relation")


class TestMerge(unittest.TestCase):
    """Объединение нескольких объектов мультивыбора в один (Line —
    конкатенация точек, Polygon — выпуклая оболочка); Point/Relation,
    смешанные типы и меньше 2 объектов не объединяются."""

    def test_merge_polygons_replaces_them_with_convex_hull(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_polygon([(0, 0), (10, 0), (10, 10), (0, 10)])
        p2 = mgr.create_polygon([(10, 0), (20, 0), (20, 10), (10, 10)])
        new_id = mgr.merge([(p1, "Polygon"), (p2, "Polygon")])
        self.assertIsNotNone(new_id)
        self.assertIsNone(store.find("Polygon", p1))
        self.assertIsNone(store.find("Polygon", p2))
        self.assertEqual(set(store.find("Polygon", new_id)["geometry"]),
                          {(0, 0), (20, 0), (20, 10), (0, 10)})

    def test_merge_lines_concatenates_points_in_order(self):
        mgr, store, _ = make_mgr()
        l1 = mgr.create_line([(0, 0), (10, 0)])
        l2 = mgr.create_line([(20, 0), (30, 0)])
        new_id = mgr.merge([(l1, "Line"), (l2, "Line")])
        self.assertEqual(store.find("Line", new_id)["geometry"],
                          [(0, 0), (10, 0), (20, 0), (30, 0)])

    def test_merge_keeps_original_floor(self):
        mgr, store, _ = make_mgr()
        mgr.current_floor = 3
        p1 = mgr.create_polygon([(0, 0), (10, 0), (10, 10)])
        p2 = mgr.create_polygon([(20, 0), (30, 0), (30, 10)])
        mgr.current_floor = 1  # переключились на другой этаж перед merge
        new_id = mgr.merge([(p1, "Polygon"), (p2, "Polygon")])
        self.assertEqual(store.find("Polygon", new_id)["attrs"]["floor"], 3)
        self.assertEqual(mgr.current_floor, 1)  # current_floor восстановлен

    def test_merge_emits_object_created_and_deleted(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_polygon([(0, 0), (10, 0), (10, 10)])
        p2 = mgr.create_polygon([(20, 0), (30, 0), (30, 10)])
        created = []
        deleted = []
        mgr.object_created.connect(lambda *a: created.append(a))
        mgr.object_deleted.connect(lambda *a: deleted.append(a))
        new_id = mgr.merge([(p1, "Polygon"), (p2, "Polygon")])
        self.assertEqual(set(deleted), {(p1, "Polygon"), (p2, "Polygon")})
        self.assertEqual(created, [(new_id, "Polygon", 1)])

    def test_merge_points_is_unsupported(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_point(0, 0)
        p2 = mgr.create_point(1, 1)
        self.assertIsNone(mgr.merge([(p1, "Point"), (p2, "Point")]))
        self.assertEqual(store.count("Point"), 2)  # ничего не тронуто

    def test_merge_mixed_types_is_unsupported(self):
        mgr, store, _ = make_mgr()
        poly = mgr.create_polygon([(0, 0), (10, 0), (10, 10)])
        line = mgr.create_line([(0, 0), (10, 0)])
        self.assertIsNone(mgr.merge([(poly, "Polygon"), (line, "Line")]))
        self.assertIsNotNone(store.find("Polygon", poly))
        self.assertIsNotNone(store.find("Line", line))

    def test_merge_single_object_is_unsupported(self):
        mgr, store, _ = make_mgr()
        poly = mgr.create_polygon([(0, 0), (10, 0), (10, 10)])
        self.assertIsNone(mgr.merge([(poly, "Polygon")]))

    def test_merge_missing_object_returns_none_without_side_effects(self):
        mgr, store, _ = make_mgr()
        poly = mgr.create_polygon([(0, 0), (10, 0), (10, 10)])
        self.assertIsNone(mgr.merge([(poly, "Polygon"), ("O-999", "Polygon")]))
        self.assertIsNotNone(store.find("Polygon", poly))  # не удалён


class TestDuplicate(unittest.TestCase):
    """Ctrl/Cmd+C -> copy_to_clipboard(), Ctrl/Cmd+V -> paste_clipboard()."""

    def test_paste_creates_copy_with_new_id_same_attrs(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_point(0.0, 0.0)
        mgr.save_attrs(p1, "Point", {"name": "Вход", "color": "#ff0000"})

        self.assertEqual(mgr.copy_to_clipboard([(p1, "Point")]), 1)
        created = mgr.paste_clipboard()

        self.assertEqual(len(created), 1)
        geom_type, new_id = created[0]
        self.assertEqual(geom_type, "Point")
        self.assertNotEqual(new_id, p1)
        new_attrs = store.find("Point", new_id)["attrs"]
        self.assertEqual(new_attrs["name"], "Вход")
        self.assertEqual(new_attrs["color"], "#ff0000")

    def test_paste_offsets_geometry(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_point(10.0, 10.0)
        mgr.copy_to_clipboard([(p1, "Point")])
        _, new_id = mgr.paste_clipboard()[0]
        self.assertEqual(store.find("Point", new_id)["geometry"], (12.0, 8.0))

    def test_paste_offsets_line_points_uniformly(self):
        mgr, store, _ = make_mgr()
        line = mgr.create_line([(0.0, 0.0), (10.0, 0.0)])
        mgr.copy_to_clipboard([(line, "Line")])
        _, new_id = mgr.paste_clipboard()[0]
        self.assertEqual(store.find("Line", new_id)["geometry"],
                          [(2.0, -2.0), (12.0, -2.0)])

    def test_original_is_untouched(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_point(0.0, 0.0)
        mgr.copy_to_clipboard([(p1, "Point")])
        mgr.paste_clipboard()
        self.assertEqual(store.find("Point", p1)["geometry"], (0.0, 0.0))

    def test_repeated_paste_steps_further_each_time(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_point(0.0, 0.0)
        mgr.copy_to_clipboard([(p1, "Point")])
        _, id1 = mgr.paste_clipboard()[0]
        _, id2 = mgr.paste_clipboard()[0]
        self.assertEqual(store.find("Point", id1)["geometry"], (2.0, -2.0))
        self.assertEqual(store.find("Point", id2)["geometry"], (4.0, -4.0))

    def test_paste_uses_current_floor_not_original(self):
        mgr, store, _ = make_mgr()
        mgr.current_floor = 1
        p1 = mgr.create_point(0.0, 0.0)
        mgr.copy_to_clipboard([(p1, "Point")])
        mgr.current_floor = 3
        _, new_id = mgr.paste_clipboard()[0]
        self.assertEqual(store.find("Point", new_id)["attrs"]["floor"], 3)

    def test_paste_without_copy_is_noop(self):
        mgr, store, _ = make_mgr()
        self.assertEqual(mgr.paste_clipboard(), [])

    def test_relation_is_not_copyable(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_point(0.0, 0.0)
        p2 = mgr.create_point(10.0, 0.0)
        rel = mgr.create_relation(p1, p2)
        self.assertEqual(mgr.copy_to_clipboard([(rel, "Relation")]), 0)
        self.assertEqual(mgr.paste_clipboard(), [])

    def test_copy_multiple_selected_objects(self):
        mgr, store, _ = make_mgr()
        p1 = mgr.create_point(0.0, 0.0)
        line = mgr.create_line([(0.0, 0.0), (5.0, 0.0)])
        self.assertEqual(mgr.copy_to_clipboard([(p1, "Point"), (line, "Line")]), 2)
        created = mgr.paste_clipboard()
        self.assertEqual({gt for gt, _ in created}, {"Point", "Line"})

    def test_paste_pushes_undo_entry(self):
        mgr, store, undo = make_mgr()
        p1 = mgr.create_point(0.0, 0.0)
        mgr.copy_to_clipboard([(p1, "Point")])
        mgr.paste_clipboard()
        popped = undo.pop()
        self.assertEqual(popped["action"], "create")

    def test_copy_id_removed_before_paste(self):
        """id из буфера не должен утечь как есть — иначе store.add_raw
        создал бы дубликат существующего id."""
        mgr, store, _ = make_mgr()
        p1 = mgr.create_point(0.0, 0.0)
        mgr.copy_to_clipboard([(p1, "Point")])
        _, new_id = mgr.paste_clipboard()[0]
        self.assertNotEqual(new_id, p1)
        self.assertEqual(store.count("Point"), 2)


class TestDelete(unittest.TestCase):
    def test_delete_removes_from_store(self):
        mgr, store, _ = make_mgr()
        obj_id = mgr.create_point(5, 5)
        mgr.delete(obj_id, "Point")
        self.assertIsNone(store.find("Point", obj_id))

    def test_delete_emits_object_deleted(self):
        mgr, _, _ = make_mgr()
        obj_id = mgr.create_point(5, 5)
        received = []
        mgr.object_deleted.connect(lambda *a: received.append(a))
        mgr.delete(obj_id, "Point")
        self.assertEqual(received, [(obj_id, "Point")])

    def test_delete_missing_is_noop(self):
        mgr, _, _ = make_mgr()
        mgr.delete("P-999", "Point")  # не должно бросать

    def test_delete_pushes_undo_entry_with_geometry(self):
        mgr, _, undo = make_mgr()
        obj_id = mgr.create_point(5, 5)
        mgr.delete(obj_id, "Point")
        snap = undo.pop()
        self.assertEqual(snap["action"], "delete")
        self.assertEqual(snap["geometry"], (5, 5))


class TestUndo(unittest.TestCase):
    def test_undo_create_removes_object(self):
        mgr, store, _ = make_mgr()
        obj_id = mgr.create_point(1, 1)
        self.assertTrue(mgr.undo())
        self.assertIsNone(store.find("Point", obj_id))

    def test_undo_delete_restores_object(self):
        mgr, store, _ = make_mgr()
        obj_id = mgr.create_point(1, 1)
        mgr.delete(obj_id, "Point")
        self.assertTrue(mgr.undo())
        restored = store.find("Point", obj_id)
        self.assertIsNotNone(restored)
        self.assertEqual(restored["geometry"], (1, 1))

    def test_undo_empty_stack_returns_false(self):
        mgr, _, _ = make_mgr()
        self.assertFalse(mgr.undo())

    def test_undo_create_emits_object_deleted(self):
        mgr, _, _ = make_mgr()
        obj_id = mgr.create_point(1, 1)
        received = []
        mgr.object_deleted.connect(lambda *a: received.append(a))
        mgr.undo()
        self.assertEqual(received, [(obj_id, "Point")])

    def test_undo_delete_emits_object_created(self):
        mgr, _, _ = make_mgr()
        obj_id = mgr.create_point(1, 1)
        mgr.delete(obj_id, "Point")
        received = []
        mgr.object_created.connect(lambda *a: received.append(a))
        mgr.undo()
        self.assertEqual(received, [(obj_id, "Point", 1)])


class TestSelectAndAttrs(unittest.TestCase):
    def test_select_emits_attrs_and_geometry(self):
        mgr, _, _ = make_mgr()
        obj_id = mgr.create_point(3, 4)
        received = []
        mgr.selection_changed.connect(
            lambda *a: received.append(a))
        mgr.select(obj_id, "Point")
        self.assertEqual(received[0][0], obj_id)
        self.assertEqual(received[0][1], "Point")
        self.assertEqual(received[0][2]["id"], obj_id)
        self.assertEqual(received[0][3], (3, 4))

    def test_select_missing_returns_none_and_no_emit(self):
        mgr, _, _ = make_mgr()
        received = []
        mgr.selection_changed.connect(lambda *a: received.append(a))
        result = mgr.select("P-999", "Point")
        self.assertIsNone(result)
        self.assertEqual(received, [])

    def test_save_attrs_updates_store(self):
        mgr, store, _ = make_mgr()
        obj_id = mgr.create_point(0, 0)
        mgr.save_attrs(obj_id, "Point", {"name": "Вход"})
        self.assertEqual(store.find("Point", obj_id)["attrs"]["name"], "Вход")

    def test_save_attrs_can_rename_id(self):
        mgr, store, _ = make_mgr()
        obj_id = mgr.create_point(0, 0)
        mgr.save_attrs(obj_id, "Point", {"id": "P-renamed"})
        self.assertIsNone(store.find("Point", obj_id))
        self.assertIsNotNone(store.find("Point", "P-renamed"))

    def test_save_attrs_emits_object_updated(self):
        mgr, _, _ = make_mgr()
        obj_id = mgr.create_point(0, 0)
        received = []
        mgr.object_updated.connect(lambda *a: received.append(a))
        mgr.save_attrs(obj_id, "Point", {"name": "x"})
        self.assertEqual(received[0][0], obj_id)
        self.assertEqual(received[0][1], "Point")


class TestLoadFeatures(unittest.TestCase):
    def test_load_features_populates_store(self):
        mgr, store, _ = make_mgr()
        parsed = [
            ("Point", (1.0, 2.0), {"id": "P-001", "floor": 1}),
            ("Line", [(0, 0), (1, 1)], {"id": "L-001", "floor": 2}),
        ]
        mgr.load_features(parsed, floor=1)
        self.assertEqual(store.find("Point", "P-001")["geometry"], (1.0, 2.0))
        self.assertEqual(store.find("Line", "L-001")["attrs"]["floor"], 2)

    def test_load_features_generates_id_when_missing(self):
        mgr, store, _ = make_mgr()
        parsed = [("Point", (1.0, 2.0), {})]
        mgr.load_features(parsed, floor=1)
        all_points = store.get_all("Point")
        self.assertEqual(len(all_points), 1)
        self.assertEqual(all_points[0]["attrs"]["id"], "P-001")

    def test_load_features_emits_object_created_per_feature(self):
        mgr, _, _ = make_mgr()
        received = []
        mgr.object_created.connect(lambda *a: received.append(a))
        parsed = [
            ("Point", (0, 0), {"id": "P-001", "floor": 5}),
            ("Point", (1, 1), {"id": "P-002", "floor": 5}),
        ]
        mgr.load_features(parsed, floor=1)
        self.assertEqual(received, [("P-001", "Point", 5), ("P-002", "Point", 5)])


class TestClearAndCount(unittest.TestCase):
    def test_count_reflects_all_geom_types(self):
        mgr, _, _ = make_mgr()
        mgr.create_point(0, 0)
        mgr.create_line([(0, 0), (1, 1)])
        self.assertEqual(mgr.count(), 2)

    def test_clear_empties_store_and_resets_counters(self):
        mgr, store, _ = make_mgr()
        mgr.create_point(0, 0)
        mgr.clear()
        self.assertEqual(mgr.count(), 0)
        new_id = mgr.create_point(1, 1)
        self.assertEqual(new_id, "P-001")  # счётчик сброшен, не P-002

    def test_clear_emits_cleared_signal(self):
        mgr, _, _ = make_mgr()
        received = []
        mgr.cleared.connect(lambda: received.append(True))
        mgr.clear()
        self.assertEqual(received, [True])

    def test_get_all_returns_summary_dicts(self):
        mgr, _, _ = make_mgr()
        obj_id = mgr.create_point(0, 0)
        all_objs = mgr.get_all()
        self.assertEqual(all_objs, [{"id": obj_id, "floor": 1, "geom_type": "Point"}])


if __name__ == "__main__":
    unittest.main()
