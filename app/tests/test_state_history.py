import unittest

from core.layered_store import LayeredStore
from core.state_history import StateHistory


class TestHistory(unittest.TestCase):
    def test_undo_redo_cycle(self):
        h = StateHistory("a")
        self.assertFalse(h.can_undo())
        self.assertTrue(h.commit("b"))
        self.assertTrue(h.commit("c"))
        self.assertEqual(h.undo(), "b")
        self.assertEqual(h.undo(), "a")
        self.assertIsNone(h.undo())
        self.assertEqual(h.redo(), "b")
        self.assertEqual(h.redo(), "c")
        self.assertIsNone(h.redo())

    def test_same_state_not_recorded(self):
        h = StateHistory({"x": 1})
        self.assertFalse(h.commit({"x": 1}))
        self.assertFalse(h.can_undo())

    def test_new_commit_drops_redo(self):
        h = StateHistory("a")
        h.commit("b")
        h.undo()
        self.assertTrue(h.can_redo())
        h.commit("c")
        self.assertFalse(h.can_redo())

    def test_limit(self):
        h = StateHistory(0, limit=3)
        for i in range(1, 10):
            h.commit(i)
        steps = 0
        while h.undo() is not None:
            steps += 1
        self.assertEqual(steps, 3)

    def test_reset(self):
        h = StateHistory("a")
        h.commit("b")
        h.reset("z")
        self.assertEqual(h.current, "z")
        self.assertFalse(h.can_undo())


class TestSnapshot(unittest.TestCase):
    def make(self):
        s = LayeredStore()
        s.add_layer("Стены", locked=True)
        s.add("Line", [(0, 0), (1, 1)], obj_id="w", layer="Стены")
        s.add("Point", (2.0, 3.0), obj_id="p")
        return s

    def test_restore_returns_geometry_attrs_and_layers(self):
        s = self.make()
        snap = s.snapshot()
        s.find("Line", "w")["geometry"][0] = (9, 9)
        s.find("Point", "p")["attrs"]["name"] = "changed"
        s.delete("Point", "p")
        s.set_flags("Стены", locked=False)
        s.add_layer("Новый")
        s.restore(snap)
        self.assertEqual(s.find("Line", "w")["geometry"], [(0, 0), (1, 1)])
        self.assertEqual(s.find("Point", "p")["geometry"], (2.0, 3.0))
        self.assertEqual(s.find("Point", "p")["attrs"]["name"], "")
        self.assertTrue(s.layers["Стены"]["locked"])
        self.assertNotIn("Новый", s.layers)
        self.assertEqual(s.snapshot(), snap)

    def test_snapshot_is_independent_and_restorable_twice(self):
        s = self.make()
        snap = s.snapshot()
        s.restore(snap)
        s.find("Line", "w")["geometry"].append((5, 5))
        self.assertEqual(len(snap["features"]["Line"][0]["geometry"]), 2)
        s.restore(snap)
        self.assertEqual(len(s.find("Line", "w")["geometry"]), 2)

    def test_snapshot_includes_hidden_layers(self):
        s = self.make()
        s.set_flags("Стены", visible=False)
        self.assertEqual(len(s.snapshot()["features"]["Line"]), 1)

    def test_list_points_normalised_to_tuples(self):
        s = LayeredStore()
        s.add("Line", [[0, 0], [1, 1]], obj_id="a")
        self.assertEqual(s.snapshot()["features"]["Line"][0]["geometry"], [(0, 0), (1, 1)])


if __name__ == "__main__":
    unittest.main()
