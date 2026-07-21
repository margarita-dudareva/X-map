import unittest

from core.feature_store import FeatureStore
from ui.tk_undo import UndoManager


class TestPushPop(unittest.TestCase):
    def test_is_empty_initially(self):
        self.assertTrue(UndoManager().is_empty())

    def test_push_create_then_pop(self):
        mgr = UndoManager()
        mgr.push_create("P-001", "Point")
        snap = mgr.pop()
        self.assertEqual(snap, {"action": "create", "obj_id": "P-001",
                                 "geom_type": "Point"})
        self.assertTrue(mgr.is_empty())

    def test_push_delete_then_pop(self):
        mgr = UndoManager()
        mgr.push_delete("L-001", "Line", [(0, 0), (1, 1)], {"id": "L-001"})
        snap = mgr.pop()
        self.assertEqual(snap["action"], "delete")
        self.assertEqual(snap["geometry"], [(0, 0), (1, 1)])
        self.assertEqual(snap["attrs"], {"id": "L-001"})

    def test_pop_empty_returns_none(self):
        self.assertIsNone(UndoManager().pop())

    def test_lifo_order(self):
        mgr = UndoManager()
        mgr.push_create("A", "Point")
        mgr.push_create("B", "Point")
        self.assertEqual(mgr.pop()["obj_id"], "B")
        self.assertEqual(mgr.pop()["obj_id"], "A")

    def test_max_size_evicts_oldest(self):
        mgr = UndoManager(max_size=2)
        mgr.push_create("A", "Point")
        mgr.push_create("B", "Point")
        mgr.push_create("C", "Point")
        self.assertEqual(mgr.pop()["obj_id"], "C")
        self.assertEqual(mgr.pop()["obj_id"], "B")
        self.assertTrue(mgr.is_empty())

    def test_push_delete_copies_attrs_not_alias(self):
        mgr = UndoManager()
        attrs = {"id": "P-001"}
        mgr.push_delete("P-001", "Point", (0, 0), attrs)
        attrs["id"] = "mutated"
        snap = mgr.pop()
        self.assertEqual(snap["attrs"]["id"], "P-001")


class TestRestoreToStore(unittest.TestCase):
    def test_restore_recreates_feature(self):
        store = FeatureStore()
        mgr = UndoManager()
        mgr.push_delete("P-001", "Point", (5.0, 6.0),
                         {"id": "P-001", "floor": 2, "name": "", "type": "", "color": ""})
        snap = mgr.pop()
        mgr.restore_to_store(snap, store)
        found = store.find("Point", "P-001")
        self.assertIsNotNone(found)
        self.assertEqual(found["geometry"], (5.0, 6.0))
        self.assertEqual(found["attrs"]["floor"], 2)


if __name__ == "__main__":
    unittest.main()
