import tkinter
import unittest
from types import SimpleNamespace

from core.layered_store import LayeredStore
from mapview.tk_canvas import MapCanvas
from ui.tk_plan_tools import VertexEditTool


def ev(x, y, state=0):
    return SimpleNamespace(x=x, y=y, state=state)


class TestVertexEditTool(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.canvas = MapCanvas(self.root, tile_cache_dir=None)
        self.canvas.set_view(50, 50, meters_per_pixel=1.0)
        self.store = LayeredStore()
        self.store.add("Polygon", [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0), (0.0, 100.0)],
                       obj_id="O-1")
        self.store.add("Polygon", [(200.0, 0.0), (300.0, 0.0), (300.0, 100.0)],
                       obj_id="O-2")
        self.selection = []
        self.snap_calls = []

        def snap(pt, exclude=None):
            self.snap_calls.append(exclude)
            return pt

        self.tool = VertexEditTool(self.canvas, self.store, lambda: self.selection, snap_fn=snap)
        self.selected, self.cleared, self.changed = [], [], []
        self.selection_events = []
        self.tool.selection_changed.connect(lambda sel: self.selection_events.append(sel))
        self.tool.object_selected.connect(lambda i, g, a: self.selected.append((g, i)))
        self.tool.selection_cleared.connect(lambda: self.cleared.append(1))
        self.tool.geom_changed.connect(lambda i, g, geom: self.changed.append((i, geom)))
        self.tool.activate()
        self.addCleanup(self.tool.deactivate)

    def screen(self, pt):
        return self.canvas.map_to_screen(*pt)

    def handles(self):
        return self.canvas.widget.find_withtag("vertex_handle")

    def test_no_handles_without_selection(self):
        self.canvas.redraw()
        self.assertEqual(len(self.handles()), 0)

    def test_handles_only_for_selected_and_survive_redraw(self):
        self.selection = [("Polygon", "O-1")]
        self.canvas.redraw()
        self.assertEqual(len(self.handles()), 4)
        self.canvas.set_view(60, 60, meters_per_pixel=2.0)  # пан/зум = redraw
        self.assertEqual(len(self.handles()), 4)

    def test_click_selects_object_and_empty_click_clears(self):
        # клик по стороне первого полигона
        self.tool._on_press(ev(*self.screen((50.0, 0.0))))
        self.assertEqual(self.selected, [("Polygon", "O-1")])
        self.tool._on_press(ev(*self.screen((-500.0, -500.0))))
        self.assertEqual(self.cleared, [1])

    def test_drag_handle_moves_vertex_and_emits_once(self):
        self.selection = [("Polygon", "O-1")]
        self.canvas.redraw()
        x, y = self.screen((100.0, 100.0))
        self.tool._on_press(ev(x, y))
        self.assertEqual(self.selected, [])  # это захват ручки, а не выбор
        self.tool._on_drag(ev(*self.screen((120.0, 130.0))))
        self.assertEqual(self.changed, [])   # по ходу драга store не трогаем
        self.tool._on_release(ev(*self.screen((120.0, 130.0))))
        geom = self.store.find("Polygon", "O-1")["geometry"]
        self.assertEqual(geom[2], (120.0, 130.0))
        self.assertEqual(len(self.changed), 1)
        # прилипание получило исключение «тащимая вершина»
        self.assertEqual(self.snap_calls[-1], ("Polygon", "O-1", 2))

    def test_click_on_handle_without_move_changes_nothing(self):
        self.selection = [("Polygon", "O-1")]
        self.canvas.redraw()
        x, y = self.screen((100.0, 100.0))
        self.tool._on_press(ev(x, y))
        self.tool._on_release(ev(x, y))
        self.assertEqual(self.changed, [])

    def test_double_click_on_edge_inserts_vertex_and_drags_it(self):
        self.selection = [("Polygon", "O-1")]
        self.canvas.redraw()
        x, y = self.screen((50.0, 0.0))  # середина нижнего ребра, ручки там нет
        self.tool._on_double_press(ev(x, y))
        self.assertEqual(len(self.store.find("Polygon", "O-1")["geometry"]), 5)
        nx, ny = self.screen((50.0, -20.0))
        self.tool._on_drag(ev(nx, ny))
        self.tool._on_release(ev(nx, ny))
        geom = self.store.find("Polygon", "O-1")["geometry"]
        self.assertIn((50.0, -20.0), geom)
        self.assertEqual(len(self.changed), 1)  # вставка+перенос — одно изменение

    def test_double_click_away_from_edge_inserts_nothing(self):
        self.selection = [("Polygon", "O-1")]
        self.canvas.redraw()
        self.tool._on_double_press(ev(*self.screen((50.0, 50.0))))  # внутри, не на ребре
        self.assertEqual(len(self.store.find("Polygon", "O-1")["geometry"]), 4)

    def test_double_click_on_handle_grabs_it(self):
        self.selection = [("Polygon", "O-1")]
        self.canvas.redraw()
        self.tool._on_double_press(ev(*self.screen((100.0, 100.0))))
        self.assertEqual(self.tool._drag, ("Polygon", "O-1", 2))
        self.assertEqual(len(self.store.find("Polygon", "O-1")["geometry"]), 4)

    def test_shift_click_adds_and_removes_from_selection(self):
        self.selection = [("Polygon", "O-1")]
        x, y = self.screen((250.0, 50.0))  # внутри второго полигона
        self.tool._on_press(ev(x, y, state=1))
        self.assertEqual(self.selection_events[-1], [("Polygon", "O-1"), ("Polygon", "O-2")])
        self.selection = self.selection_events[-1]
        self.tool._on_press(ev(x, y, state=1))  # повторный Shift+клик — убрать
        self.assertEqual(self.selection_events[-1], [("Polygon", "O-1")])
        self.assertEqual(self.selected, [])     # обычное «выбрать» не вызывалось

    def test_shift_click_on_empty_keeps_selection(self):
        self.selection = [("Polygon", "O-1")]
        self.tool._on_press(ev(*self.screen((-500.0, -500.0)), state=1))
        self.assertEqual(self.selection_events, [])
        self.assertEqual(self.cleared, [])

    def test_plain_click_still_replaces_selection(self):
        self.selection = [("Polygon", "O-1"), ("Polygon", "O-2")]
        self.tool._on_press(ev(*self.screen((250.0, 50.0))))
        self.assertEqual(self.selected, [("Polygon", "O-2")])

    def test_shift_click_on_handle_still_drags(self):
        self.selection = [("Polygon", "O-1")]
        self.canvas.redraw()
        self.tool._on_press(ev(*self.screen((100.0, 100.0)), state=1))
        self.assertEqual(self.tool._drag, ("Polygon", "O-1", 2))
        self.assertEqual(self.selection_events, [])

    def test_plain_click_on_edge_does_not_insert(self):
        self.selection = [("Polygon", "O-1")]
        self.canvas.redraw()
        self.tool._on_press(ev(*self.screen((50.0, 0.0))))
        self.assertEqual(len(self.store.find("Polygon", "O-1")["geometry"]), 4)

    def test_right_click_deletes_vertex_but_not_below_minimum(self):
        self.selection = [("Polygon", "O-1")]
        self.canvas.redraw()
        self.tool._on_right_press(ev(*self.screen((100.0, 100.0))))
        self.assertEqual(len(self.store.find("Polygon", "O-1")["geometry"]), 3)
        self.canvas.redraw()
        self.tool._on_right_press(ev(*self.screen((100.0, 0.0))))
        self.assertEqual(len(self.store.find("Polygon", "O-1")["geometry"]), 3)  # минимум

    def test_point_handle_drag(self):
        self.store.add("Point", (10.0, 10.0), obj_id="P-1")
        self.selection = [("Point", "P-1")]
        self.canvas.redraw()
        x, y = self.screen((10.0, 10.0))
        self.tool._on_press(ev(x, y))
        nx, ny = self.screen((30.0, 40.0))
        self.tool._on_release(ev(nx, ny))
        self.assertEqual(self.store.find("Point", "P-1")["geometry"], (30.0, 40.0))

    def test_deactivate_removes_handles(self):
        self.selection = [("Polygon", "O-1")]
        self.canvas.redraw()
        self.tool.deactivate()
        self.assertEqual(len(self.handles()), 0)
        self.canvas.redraw()
        self.assertEqual(len(self.handles()), 0)  # колбэк неактивного тула молчит
        self.tool.activate()


if __name__ == "__main__":
    unittest.main()
