import tkinter
import unittest

from tk_attrs_panel import AttrsPanel


class TkTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


class TestPlaceholder(TkTestCase):
    def test_starts_with_disabled_save_button(self):
        panel = AttrsPanel(self.root)
        self.assertEqual(str(panel.btn_save["state"]), "disabled")


class TestLoadObject(TkTestCase):
    def test_load_enables_save_and_sets_header(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point",
                           {"id": "P-001", "floor": 1, "name": "", "type": "", "color": ""})
        self.assertEqual(str(panel.btn_save["state"]), "normal")
        self.assertIn("P-001", panel.header["text"])
        self.assertEqual(panel.type_badge["text"], "Point")

    def test_creates_editor_per_field(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point",
                           {"id": "P-001", "floor": 2, "name": "Вход", "color": "#fff"})
        self.assertEqual(set(panel._editors.keys()),
                          {"id", "floor", "name", "color"})
        self.assertEqual(panel._editors["id"].get(), "P-001")
        self.assertEqual(panel._editors["floor"].get(), 2.0)  # floor -> spinner (DoubleVar)
        self.assertEqual(panel._editors["name"].get(), "Вход")

    def test_stroke_width_uses_spinner(self):
        panel = AttrsPanel(self.root)
        panel.load_object("L-001", "Line",
                           {"id": "L-001", "floor": 1, "stroke_width": 2.5})
        self.assertIsInstance(panel._editors["stroke_width"], tkinter.DoubleVar)
        self.assertEqual(panel._editors["stroke_width"].get(), 2.5)

    def test_reload_clears_previous_fields(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point", {"id": "P-001", "floor": 1, "name": "a"})
        panel.load_object("P-002", "Point", {"id": "P-002", "floor": 1})
        self.assertNotIn("name", panel._editors)


class TestSave(TkTestCase):
    def test_save_emits_current_field_values(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point",
                           {"id": "P-001", "floor": 1, "name": "old"})
        panel._editors["name"].set("new name")
        received = []
        panel.attrs_saved.connect(lambda obj_id, attrs: received.append((obj_id, attrs)))
        panel._on_save()
        self.assertEqual(len(received), 1)
        obj_id, attrs = received[0]
        self.assertEqual(obj_id, "P-001")
        self.assertEqual(attrs["name"], "new name")

    def test_save_without_loaded_object_is_noop(self):
        panel = AttrsPanel(self.root)
        received = []
        panel.attrs_saved.connect(lambda *a: received.append(a))
        panel._on_save()
        self.assertEqual(received, [])


if __name__ == "__main__":
    unittest.main()
