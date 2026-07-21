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
