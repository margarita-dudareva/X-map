"""Требует настоящего tkinter. Клики по строкам эмулируются вызовом
приватных _emit_*/_toggle_* методов напрямую (не через nearest()/
identify_row(), которые нуждаются в реально размеченном окне — см.
комментарий в tk_left_panel.py), event_generate тоже не используется
(виснет в этой безголовой среде без WindowServer)."""
import tkinter
import unittest

from tk_left_panel import LeftPanel


class TkTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


class TestObjects(TkTestCase):
    def test_add_item_creates_floor_group(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        self.assertEqual(panel.count(), 1)
        self.assertIn(1, panel._floor_nodes)
        floor_node = panel._floor_nodes[1]
        self.assertEqual(panel.tree.item(floor_node, "text"), "Этаж 1")

    def test_items_grouped_under_correct_floor(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("P-002", "Point", 2)
        self.assertEqual(len(panel._floor_nodes), 2)
        self.assertEqual(panel.count(), 2)

    def test_floors_sorted_numerically(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-003", "Point", 3)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("P-002", "Point", 2)
        top_level = panel.tree.get_children("")
        floors_in_order = [panel.tree.item(n, "text") for n in top_level]
        self.assertEqual(floors_in_order, ["Этаж 1", "Этаж 2", "Этаж 3"])

    def test_remove_item_updates_count(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.remove_item("P-001")
        self.assertEqual(panel.count(), 0)
        self.assertFalse(panel.tree.exists(panel._floor_nodes[1]) and
                          "P-001" in panel._obj_nodes)

    def test_remove_missing_item_is_noop(self):
        panel = LeftPanel(self.root)
        panel.remove_item("P-999")  # не должно бросать

    def test_clear_removes_everything(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("L-001", "Line", 2)
        panel.clear()
        self.assertEqual(panel.count(), 0)
        self.assertEqual(panel.tree.get_children(""), ())

    def test_item_clicked_signal_on_select(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        received = []
        panel.item_clicked.connect(lambda obj_id: received.append(obj_id))
        panel.tree.selection_set(panel._obj_nodes["P-001"])
        panel._on_select(None)
        self.assertEqual(received, ["P-001"])

    def test_select_item_sets_treeview_selection(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.select_item("P-001")
        self.assertEqual(panel.tree.selection(), (panel._obj_nodes["P-001"],))


class TestFloorVisibility(TkTestCase):
    def test_toggle_floor_hides_then_shows(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        received = []
        panel.floor_visibility.connect(lambda floor, vis: received.append((floor, vis)))
        panel._toggle_floor(1, False)
        panel._toggle_floor(1, True)
        self.assertEqual(received, [(1, False), (1, True)])
        self.assertNotIn(1, panel._hidden_floors)

    def test_show_all_clears_hidden_floors(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("P-002", "Point", 2)
        panel._toggle_floor(1, False)
        panel._toggle_floor(2, False)
        received = []
        panel.floor_visibility.connect(lambda floor, vis: received.append((floor, vis)))
        panel._show_all()
        self.assertEqual(set(received), {(1, True), (2, True)})
        self.assertEqual(panel._hidden_floors, set())


class TestFiles(TkTestCase):
    def test_add_file_no_duplicates(self):
        panel = LeftPanel(self.root)
        panel.add_file("/a/b.geojson")
        panel.add_file("/a/b.geojson")
        self.assertEqual(panel.files_list.size(), 1)

    def test_set_files_replaces_list(self):
        panel = LeftPanel(self.root)
        panel.add_file("/old.geojson")
        panel.set_files([("/new1.geojson", None), ("/new2.geojson", "custom label")])
        self.assertEqual(panel._file_paths, ["/new1.geojson", "/new2.geojson"])
        self.assertEqual(panel.files_list.size(), 2)

    def test_remove_file(self):
        panel = LeftPanel(self.root)
        panel.add_file("/a.geojson")
        panel.add_file("/b.geojson")
        panel.remove_file("/a.geojson")
        self.assertEqual(panel._file_paths, ["/b.geojson"])

    def test_clear_files(self):
        panel = LeftPanel(self.root)
        panel.add_file("/a.geojson")
        panel.clear_files()
        self.assertEqual(panel._file_paths, [])
        self.assertEqual(panel.files_list.size(), 0)

    def test_emit_file_clicked_by_index(self):
        panel = LeftPanel(self.root)
        panel.add_file("/a.geojson")
        panel.add_file("/b.geojson")
        received = []
        panel.file_clicked.connect(lambda p: received.append(p))
        panel._emit_file_clicked(1)
        self.assertEqual(received, ["/b.geojson"])

    def test_emit_file_open_by_index(self):
        panel = LeftPanel(self.root)
        panel.add_file("/a.geojson")
        received = []
        panel.file_open_requested.connect(lambda p: received.append(p))
        panel._emit_file_open(0)
        self.assertEqual(received, ["/a.geojson"])

    def test_emit_out_of_range_index_is_noop(self):
        panel = LeftPanel(self.root)
        received = []
        panel.file_clicked.connect(lambda p: received.append(p))
        panel._emit_file_clicked(99)
        self.assertEqual(received, [])


if __name__ == "__main__":
    unittest.main()
