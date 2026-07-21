"""Тесты требуют настоящего tkinter (создаётся Canvas/MapCanvas), но не
cv2 — tile_cache_dir=None. Обработчики вызываются напрямую (как приватные
методы), а не через event_generate/update() — это осознанно: в headless
окружениях без WindowServer event_generate/update() виснут (см. заметку в
_smoke_tk_canvas.py), а прямой вызов обработчика тестирует ту же самую
логику без риска зависания.
"""
import tkinter
import unittest

from core.feature_store import FeatureStore
from mapview.tk_canvas import MapCanvas
from ui.tk_tools import (
    PanTool, ZoomClickTool,
    PointTool, LineTool, PolygonTool, SelectTool, DeleteTool, EditGeomTool,
    find_feature_at,
)


class FakeEvent:
    def __init__(self, x, y, width=None, height=None):
        self.x, self.y = x, y
        self.width, self.height = width, height


def make_canvas(root, width=900, height=700, mupp=1.0):
    canvas = MapCanvas(root, tile_cache_dir=None, width=width, height=height)
    canvas._on_configure(FakeEvent(0, 0, width=width, height=height))
    canvas.center = (0.0, 0.0)
    canvas.meters_per_pixel = mupp
    return canvas


class TkTestCase(unittest.TestCase):
    """Общий root на класс тестов — быстрее, root никогда не мапится."""

    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


class TestPanTool(TkTestCase):
    def test_drag_moves_canvas_center(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = PanTool(canvas)
        tool.activate()
        tool.canvas.pan_start(FakeEvent(400, 350))
        tool.canvas.pan_move(FakeEvent(300, 300))
        tool.canvas.pan_end(FakeEvent(300, 300))
        self.assertEqual(canvas.center, (100.0, -50.0))

    def test_deactivate_removes_bindings(self):
        canvas = make_canvas(self.root)
        tool = PanTool(canvas)
        tool.activate()
        tool.deactivate()
        self.assertEqual(canvas.widget.bind("<ButtonPress-1>"), "")

    def test_does_not_collide_with_point_tool_after_switch(self):
        canvas = make_canvas(self.root, mupp=1.0)
        pan = PanTool(canvas)
        point = PointTool(canvas)
        pan.activate()
        pan.deactivate()
        point.activate()
        received = []
        point.point_created.connect(lambda x, y: received.append((x, y)))
        point._on_release(FakeEvent(450, 350))
        self.assertEqual(received, [(0.0, 0.0)])


class TestZoomClickTool(TkTestCase):
    def test_zoom_in_click_decreases_mupp_and_keeps_point_under_cursor(self):
        canvas = make_canvas(self.root, mupp=10.0)
        tool = ZoomClickTool(canvas, zoom_in=True, factor=1.2)
        tool.activate()
        before = canvas.screen_to_map(300, 300)
        tool._on_release(FakeEvent(300, 300))
        after = canvas.screen_to_map(300, 300)
        self.assertLess(canvas.meters_per_pixel, 10.0)
        self.assertAlmostEqual(before[0], after[0])
        self.assertAlmostEqual(before[1], after[1])

    def test_zoom_out_click_increases_mupp(self):
        canvas = make_canvas(self.root, mupp=10.0)
        tool = ZoomClickTool(canvas, zoom_in=False, factor=1.2)
        tool.activate()
        tool._on_release(FakeEvent(300, 300))
        self.assertGreater(canvas.meters_per_pixel, 10.0)


class TestPointTool(TkTestCase):
    def test_click_emits_map_coordinates(self):
        canvas = make_canvas(self.root, mupp=2.0)
        tool = PointTool(canvas)
        received = []
        tool.point_created.connect(lambda x, y: received.append((x, y)))
        tool.activate()

        # экранный центр (450, 350) при center=(0,0) -> карта (0,0)
        tool._on_release(FakeEvent(450, 350))
        self.assertEqual(received, [(0.0, 0.0)])

    def test_snap_fn_overrides_raw_point(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = PointTool(canvas, snap_fn=lambda pt: (999.0, 999.0))
        received = []
        tool.point_created.connect(lambda x, y: received.append((x, y)))
        tool.activate()
        tool._on_release(FakeEvent(450, 350))
        self.assertEqual(received, [(999.0, 999.0)])

    def test_deactivate_removes_binding(self):
        canvas = make_canvas(self.root)
        tool = PointTool(canvas)
        tool.activate()
        tool.deactivate()
        self.assertEqual(canvas.widget.bind("<ButtonRelease-1>"), "")


class TestLineTool(TkTestCase):
    def test_two_clicks_then_right_click_creates_line(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = LineTool(canvas)
        created = []
        tool.line_created.connect(lambda pts: created.append(pts))
        tool.activate()

        tool._on_left(FakeEvent(450, 350))   # (0, 0)
        tool._on_left(FakeEvent(550, 350))   # (100, 0)
        tool._finish()

        self.assertEqual(len(created), 1)
        self.assertEqual(created[0], [(0.0, 0.0), (100.0, 0.0)])
        # после финиша временные item'ы убраны
        self.assertEqual(len(canvas.widget.find_all()), 0)

    def test_single_point_does_not_emit(self):
        canvas = make_canvas(self.root)
        tool = LineTool(canvas)
        created = []
        tool.line_created.connect(lambda pts: created.append(pts))
        tool.activate()
        tool._on_left(FakeEvent(450, 350))
        tool._finish()
        self.assertEqual(created, [])

    def test_escape_cancels_without_emit(self):
        canvas = make_canvas(self.root)
        tool = LineTool(canvas)
        created = []
        tool.line_created.connect(lambda pts: created.append(pts))
        tool.activate()
        tool._on_left(FakeEvent(450, 350))
        tool._on_left(FakeEvent(550, 350))
        tool._reset()
        self.assertEqual(created, [])
        self.assertEqual(len(canvas.widget.find_all()), 0)

    def test_preview_item_created_on_move(self):
        canvas = make_canvas(self.root)
        tool = LineTool(canvas)
        tool.activate()
        tool._on_left(FakeEvent(450, 350))
        self.assertEqual(len(canvas.widget.find_all()), 0)  # только 1 точка — пока ничего
        tool._on_move(FakeEvent(500, 350))
        self.assertEqual(len(canvas.widget.find_all()), 1)  # превью-линия


class TestPolygonTool(TkTestCase):
    def test_requires_at_least_three_points(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = PolygonTool(canvas)
        created = []
        tool.polygon_created.connect(lambda pts: created.append(pts))
        tool.activate()
        tool._on_left(FakeEvent(450, 350))
        tool._on_left(FakeEvent(550, 350))
        tool._finish()
        self.assertEqual(created, [])

    def test_three_points_creates_polygon(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = PolygonTool(canvas)
        created = []
        tool.polygon_created.connect(lambda pts: created.append(pts))
        tool.activate()
        tool._on_left(FakeEvent(450, 350))
        tool._on_left(FakeEvent(550, 350))
        tool._on_left(FakeEvent(550, 250))
        tool._finish()
        self.assertEqual(len(created), 1)
        self.assertEqual(len(created[0]), 3)
        self.assertEqual(len(canvas.widget.find_all()), 0)


class TestFindFeatureAt(unittest.TestCase):
    def setUp(self):
        self.store = FeatureStore()
        self.store.add("Point", (0.0, 0.0), obj_id="P-001")
        self.store.add("Line", [(100.0, 100.0), (200.0, 100.0)], obj_id="L-001")
        self.store.add(
            "Polygon", [(0, 100), (10, 100), (10, 110), (0, 110)], obj_id="O-001")

    def test_finds_point(self):
        geom_type, feature = find_feature_at(self.store, (1.0, 1.0), radius=5.0)
        self.assertEqual((geom_type, feature["attrs"]["id"]), ("Point", "P-001"))

    def test_finds_line(self):
        geom_type, feature = find_feature_at(self.store, (150.0, 101.0), radius=5.0)
        self.assertEqual((geom_type, feature["attrs"]["id"]), ("Line", "L-001"))

    def test_finds_polygon_fill(self):
        geom_type, feature = find_feature_at(self.store, (5.0, 105.0), radius=1.0)
        self.assertEqual((geom_type, feature["attrs"]["id"]), ("Polygon", "O-001"))

    def test_nothing_at_empty_spot(self):
        geom_type, feature = find_feature_at(self.store, (9999.0, 9999.0), radius=5.0)
        self.assertIsNone(geom_type)
        self.assertIsNone(feature)


class TestSelectAndDeleteTools(TkTestCase):
    def _store(self):
        store = FeatureStore()
        store.add("Point", (0.0, 0.0), obj_id="P-001", name="foo")
        return store

    def test_select_emits_object_selected(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = SelectTool(canvas, store)
        received = []
        tool.object_selected.connect(
            lambda obj_id, gt, attrs: received.append((obj_id, gt, attrs)))
        tool.activate()
        tool._on_release(FakeEvent(450, 350))  # -> map (0,0)
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0][0], "P-001")
        self.assertEqual(received[0][1], "Point")
        self.assertEqual(received[0][2]["name"], "foo")

    def test_select_empty_spot_emits_nothing(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = SelectTool(canvas, store)
        received = []
        tool.object_selected.connect(lambda *a: received.append(a))
        tool.activate()
        tool._on_release(FakeEvent(0, 0))
        self.assertEqual(received, [])

    def test_delete_emits_object_deleted(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = DeleteTool(canvas, store)
        received = []
        tool.object_deleted.connect(lambda obj_id, gt: received.append((obj_id, gt)))
        tool.activate()
        tool._on_release(FakeEvent(450, 350))
        self.assertEqual(received, [("P-001", "Point")])
        # DeleteTool сам ничего не удаляет из store — это дело ObjectManager
        self.assertIsNotNone(store.find("Point", "P-001"))


class TestEditGeomTool(TkTestCase):
    def test_drag_point_updates_store_and_emits(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Point", (0.0, 0.0), obj_id="P-001")
        tool = EditGeomTool(canvas, store)
        changed = []
        tool.geom_changed.connect(
            lambda obj_id, gt, geom: changed.append((obj_id, gt, geom)))
        tool.activate()

        tool._on_press(FakeEvent(450, 350))     # рядом с (0,0)
        self.assertIsNotNone(tool._dragging)
        tool._on_drag(FakeEvent(460, 350))       # -> map (10, 0)
        tool._on_release(FakeEvent(460, 350))

        self.assertEqual(changed, [("P-001", "Point", (10.0, 0.0))])
        self.assertEqual(store.find("Point", "P-001")["geometry"], (10.0, 0.0))
        self.assertIsNone(tool._dragging)
        self.assertEqual(len(canvas.widget.find_all()), 0)  # маркер убран

    def test_press_far_from_any_vertex_does_not_start_drag(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Point", (0.0, 0.0), obj_id="P-001")
        tool = EditGeomTool(canvas, store)
        tool.activate()
        tool._on_press(FakeEvent(0, 0))  # далеко от (0,0) на экране 450,350
        self.assertIsNone(tool._dragging)

    def test_drag_line_vertex_moves_only_that_vertex(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Line", [(0.0, 0.0), (100.0, 0.0)], obj_id="L-001")
        tool = EditGeomTool(canvas, store)
        tool.activate()

        tool._on_press(FakeEvent(450, 350))  # рядом с первой вершиной (0,0)
        tool._on_drag(FakeEvent(450, 300))
        tool._on_release(FakeEvent(450, 300))

        geometry = store.find("Line", "L-001")["geometry"]
        self.assertEqual(geometry[1], (100.0, 0.0))  # вторая вершина не тронута
        self.assertAlmostEqual(geometry[0][0], 0.0)
        self.assertAlmostEqual(geometry[0][1], 50.0)


if __name__ == "__main__":
    unittest.main()
