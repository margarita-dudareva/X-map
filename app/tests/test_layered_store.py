import unittest

from core.layered_store import LayeredStore, VisibleView, DEFAULT_LAYER


def make():
    s = LayeredStore()
    s.add_layer("Стены")
    s.add_layer("Комнаты")
    s.add("Line", [(0, 0), (1, 1)], obj_id="w1", layer="Стены")
    s.add("Polygon", [(0, 0), (1, 0), (1, 1)], obj_id="r1", layer="Комнаты")
    s.add("Polygon", [(0, 0), (2, 0), (2, 2)], obj_id="r2", layer="Комнаты")
    return s


class TestLayers(unittest.TestCase):
    def test_new_objects_go_to_active_layer(self):
        s = LayeredStore()
        s.active_layer = "Стены"
        s.add_layer("Стены")
        f = s.add("Point", (1, 1), obj_id="p")
        self.assertEqual(f["attrs"]["layer"], "Стены")

    def test_add_raw_registers_unknown_layer_and_defaults_missing(self):
        s = LayeredStore()
        s.add_raw("Point", {"geometry": (0, 0), "attrs": {"id": "a", "layer": "Новый"}})
        s.add_raw("Point", {"geometry": (0, 0), "attrs": {"id": "b"}})
        self.assertIn("Новый", s.layers)
        self.assertEqual(s.find("Point", "b")["attrs"]["layer"], DEFAULT_LAYER)

    def test_hidden_and_locked_not_editable_but_hidden_only_not_visible(self):
        s = make()
        s.set_flags("Стены", locked=True)
        s.set_flags("Комнаты", visible=False)
        self.assertEqual(s.get_all("Line"), [])          # заблокирован
        self.assertEqual(s.get_all("Polygon"), [])       # скрыт
        self.assertEqual(len(s.visible_features("Line")), 1)     # виден под замком
        self.assertEqual(s.visible_features("Polygon"), [])
        self.assertEqual(len(s.all_features("Polygon")), 2)      # но существует
        self.assertEqual(s.count("Polygon"), 2)
        self.assertIsNotNone(s.find("Polygon", "r1"))

    def test_visible_view_for_snapping(self):
        s = make()
        s.set_flags("Стены", locked=True)
        self.assertEqual(len(VisibleView(s).get_all("Line")), 1)

    def test_rename_updates_objects_active_and_keeps_order(self):
        s = make()
        s.active_layer = "Стены"
        self.assertTrue(s.rename_layer("Стены", "Walls"))
        self.assertEqual(list(s.layers)[:2], [DEFAULT_LAYER, "Walls"])
        self.assertEqual(s.find("Line", "w1")["attrs"]["layer"], "Walls")
        self.assertEqual(s.active_layer, "Walls")
        self.assertFalse(s.rename_layer("Walls", "Комнаты"))  # занято
        self.assertFalse(s.rename_layer("Walls", "  "))

    def test_delete_layer_removes_objects_and_moves_active(self):
        s = make()
        s.active_layer = "Комнаты"
        self.assertEqual(s.delete_layer("Комнаты"), 2)
        self.assertEqual(s.count("Polygon"), 0)
        self.assertNotIn("Комнаты", s.layers)
        self.assertIn(s.active_layer, s.layers)

    def test_cannot_delete_last_layer(self):
        s = LayeredStore()
        self.assertEqual(s.delete_layer(DEFAULT_LAYER), -1)

    def test_clear_layer_keeps_layer(self):
        s = make()
        self.assertEqual(s.clear_layer("Комнаты"), 2)
        self.assertIn("Комнаты", s.layers)
        self.assertEqual(s.count("Line"), 1)

    def test_counts_and_ensure(self):
        s = make()
        s.find("Line", "w1")["attrs"]["layer"] = "Ручной"  # как правка атрибута
        s.ensure_layers_from_features()
        self.assertIn("Ручной", s.layers)
        self.assertEqual(s.layer_counts()["Комнаты"], 2)
        self.assertEqual(s.layer_counts()["Ручной"], 1)

    def test_reset_layers_picks_editable_active(self):
        s = LayeredStore()
        s.reset_layers([{"name": "A", "visible": False},
                        {"name": "B", "locked": True},
                        {"name": "C"}])
        self.assertEqual(s.active_layer, "C")
        s.reset_layers(None)
        self.assertEqual(list(s.layers), [DEFAULT_LAYER])


if __name__ == "__main__":
    unittest.main()
