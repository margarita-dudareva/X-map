"""Тесты требуют настоящего tkinter (создаётся Canvas/MapCanvas), но не
cv2 — tile_cache_dir=None. Обработчики вызываются напрямую (как приватные
методы), а не через event_generate/update() — это осознанно: в headless
окружениях без WindowServer event_generate/update() виснут (см. заметку в
_smoke_tk_canvas.py), а прямой вызов обработчика тестирует ту же самую
логику без риска зависания.
"""
import math
import tkinter
import unittest

from core.feature_store import FeatureStore
from mapview.tk_canvas import MapCanvas
from ui.tk_tools import (
    PanTool, ZoomClickTool,
    PointTool, LineTool, PolygonTool, SelectTool, DeleteTool, EditGeomTool,
    CircleTool, OvalTool, SquareTool, RelationTool, MoveTool, TransformTool,
    MultiSelectTool, SHIFT_STATE_MASK,
    find_feature_at,
)


class FakeEvent:
    def __init__(self, x, y, width=None, height=None, state=0):
        self.x, self.y = x, y
        self.width, self.height = width, height
        self.state = state  # битовая маска модификаторов (Shift и т.п.)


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

    def test_double_click_finish_then_new_line_starts_fresh(self):
        """Регрессия: двойной клик физически шлёт ДВЕ пары press/release.
        <Double-Button-1> (и вызванный им _finish/_reset) срабатывает уже
        на press второго клика — а его "хвостовой" <ButtonRelease-1>
        приходит следом и раньше молча добавлял точку в только что
        очищенный список. Из-за этого следующая линия невидимо
        "наследовала" точку в месте завершения предыдущей вместо старта с
        чистого листа."""
        canvas = make_canvas(self.root, mupp=1.0)
        tool = LineTool(canvas)
        created = []
        tool.line_created.connect(lambda pts: created.append(pts))
        tool.activate()

        tool._on_left(FakeEvent(450, 350))         # (0, 0) — первая точка
        # второй клик — двойной, завершающий: Double-Button-1 сначала,
        # затем "хвостовой" ButtonRelease-1 той же самой физической точки
        tool._on_double_click(FakeEvent(550, 350))  # (100, 0)
        tool._on_left(FakeEvent(550, 350))

        self.assertEqual(created, [[(0.0, 0.0), (100.0, 0.0)]])
        self.assertEqual(tool._points, [])  # готов к новой линии с чистого листа

        # следующий клик начинает НОВУЮ линию с другого места, а не
        # продолжает предыдущую с её последней точки (100, 0)
        tool._on_left(FakeEvent(0, 0))       # (-450, 350)
        tool._on_left(FakeEvent(100, 0))     # (-350, 350)
        self.assertEqual(len(created), 1)  # вторая линия ещё не завершена (нет double-click)
        self.assertEqual(tool._points, [(-450.0, 350.0), (-350.0, 350.0)])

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


class TestCircleTool(TkTestCase):
    """3.2.4: круг протяжкой от центра — press центр, drag радиус."""

    def test_drag_creates_64_vertex_polygon_at_given_radius(self):
        import math
        canvas = make_canvas(self.root, mupp=1.0)
        tool = CircleTool(canvas)
        created = []
        tool.polygon_created.connect(lambda pts: created.append(pts))
        tool.activate()
        tool._on_press(FakeEvent(450, 350))       # центр -> map (0, 0)
        tool._on_drag(FakeEvent(550, 350))         # превью, радиус 100
        tool._on_release(FakeEvent(550, 350))      # radius=100
        self.assertEqual(len(created), 1)
        points = created[0]
        self.assertEqual(len(points), 64)
        for x, y in points:
            self.assertAlmostEqual(math.hypot(x, y), 100.0, places=6)
        self.assertEqual(len(canvas.widget.find_all()), 0)

    def test_tiny_drag_below_threshold_does_not_emit(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = CircleTool(canvas)
        created = []
        tool.polygon_created.connect(lambda pts: created.append(pts))
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        tool._on_release(FakeEvent(451, 350))  # radius=1 < MIN_SHAPE_RADIUS_PX
        self.assertEqual(created, [])

    def test_escape_cancels_without_emit(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = CircleTool(canvas)
        created = []
        tool.polygon_created.connect(lambda pts: created.append(pts))
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        tool._on_drag(FakeEvent(550, 350))
        tool._reset()
        tool._on_release(FakeEvent(550, 350))
        self.assertEqual(created, [])
        self.assertEqual(len(canvas.widget.find_all()), 0)


class TestSquareTool(TkTestCase):
    """3.2.4: квадрат протяжкой от центра, без поворота."""

    def test_drag_creates_axis_aligned_square(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = SquareTool(canvas)
        created = []
        tool.polygon_created.connect(lambda pts: created.append(pts))
        tool.activate()
        tool._on_press(FakeEvent(450, 350))        # центр -> map (0, 0)
        tool._on_drag(FakeEvent(550, 400))          # map (100, -50)
        tool._on_release(FakeEvent(550, 400))       # half_side=max(100,50)=100
        self.assertEqual(created, [[(-100, -100), (100, -100),
                                     (100, 100), (-100, 100)]])


class TestOvalTool(TkTestCase):
    """3.2.4: овал в два драга — 1-й задаёт полуось+угол, 2-й вторую полуось."""

    def test_two_drags_create_ellipse_with_correct_axes(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = OvalTool(canvas)
        created = []
        tool.polygon_created.connect(lambda pts: created.append(pts))
        tool.activate()

        tool._on_press(FakeEvent(450, 350))         # центр -> map (0, 0)
        tool._on_drag(FakeEvent(550, 350))           # cursor map (100, 0)
        tool._on_release(FakeEvent(550, 350))        # semi_a=100, угол=0
        self.assertEqual(created, [], "не должно эмититься после первого драга")

        tool._on_press(FakeEvent(450, 400))          # второй press — начало 2-го драга
        tool._on_drag(FakeEvent(450, 400))            # cursor map (0, -50)
        tool._on_release(FakeEvent(450, 400))         # semi_b=50

        self.assertEqual(len(created), 1)
        points = created[0]
        self.assertEqual(len(points), 64)
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        self.assertAlmostEqual(max(xs), 100.0, places=2)
        self.assertAlmostEqual(min(xs), -100.0, places=2)
        self.assertAlmostEqual(max(ys), 50.0, places=2)
        self.assertAlmostEqual(min(ys), -50.0, places=2)

    def test_escape_between_drags_cancels_without_emit(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = OvalTool(canvas)
        created = []
        tool.polygon_created.connect(lambda pts: created.append(pts))
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        tool._on_drag(FakeEvent(550, 350))
        tool._on_release(FakeEvent(550, 350))
        tool._reset()

        tool._on_press(FakeEvent(450, 400))
        tool._on_release(FakeEvent(450, 400))
        self.assertEqual(created, [])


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

    def test_finds_relation(self):
        self.store.add("Relation", [(300.0, 300.0), (400.0, 300.0)],
                        obj_id="R-001", **{"from": "P-001", "to": "P-002"})
        geom_type, feature = find_feature_at(self.store, (350.0, 301.0), radius=5.0)
        self.assertEqual((geom_type, feature["attrs"]["id"]), ("Relation", "R-001"))

    def test_nothing_at_empty_spot(self):
        geom_type, feature = find_feature_at(self.store, (9999.0, 9999.0), radius=5.0)
        self.assertIsNone(geom_type)
        self.assertIsNone(feature)

    def test_overlapping_polygons_hit_the_topmost_one(self):
        """Регрессия: круг/овал, нарисованный поверх старого объекта
        (типичный сценарий для новых фигур из 3.2.4), должен находиться
        по клику первым — канвас рисует фичи в порядке store.get_all(),
        поздние оказываются визуально сверху. Раньше find_feature_at
        возвращал первую (нижнюю, самую старую) фичу под курсором, и клик
        "удалить"/"выбрать" по видимому кругу невидимо удалял/выбирал
        накрытый им старый полигон — сам круг оставался на месте."""
        store = FeatureStore()
        store.add(  # старая "комната", нарисована первой
            "Polygon", [(0, 0), (100, 0), (100, 100), (0, 100)], obj_id="ROOM")
        store.add(  # новая фигура поверх неё, нарисована позже
            "Polygon", [(20, 20), (80, 20), (80, 80), (20, 80)], obj_id="SHAPE")
        geom_type, feature = find_feature_at(store, (50, 50), radius=1.0)
        self.assertEqual((geom_type, feature["attrs"]["id"]), ("Polygon", "SHAPE"))


class TestRelationTool(TkTestCase):
    """3.2.5: клик по точке-источнику, затем по точке-цели — эмитит
    relation_created(from_id, to_id); клик мимо точки или снова по
    источнику игнорируется."""

    def _store(self):
        store = FeatureStore()
        store.add("Point", (0.0, 0.0), obj_id="P-001")
        store.add("Point", (100.0, 0.0), obj_id="P-002")
        return store

    def test_two_point_clicks_emit_relation(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = RelationTool(canvas, store)
        received = []
        tool.relation_created.connect(lambda f, t: received.append((f, t)))
        tool.activate()
        tool._on_click(FakeEvent(450, 350))  # map (0,0) -> P-001
        self.assertEqual(received, [])
        self.assertEqual(tool._from_id, "P-001")
        tool._on_click(FakeEvent(550, 350))  # map (100,0) -> P-002
        self.assertEqual(received, [("P-001", "P-002")])
        self.assertIsNone(tool._from_id)  # сброшен для следующей связи

    def test_click_on_empty_space_is_ignored(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = RelationTool(canvas, store)
        tool.activate()
        tool._on_click(FakeEvent(0, 0))  # далеко от обеих точек
        self.assertIsNone(tool._from_id)

    def test_clicking_source_again_does_not_emit(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = RelationTool(canvas, store)
        received = []
        tool.relation_created.connect(lambda f, t: received.append((f, t)))
        tool.activate()
        tool._on_click(FakeEvent(450, 350))  # P-001 как источник
        tool._on_click(FakeEvent(450, 350))  # снова P-001 — не цель
        self.assertEqual(received, [])
        self.assertEqual(tool._from_id, "P-001")  # источник не сбрасывается

    def test_escape_resets_source(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = RelationTool(canvas, store)
        tool.activate()
        tool._on_click(FakeEvent(450, 350))
        self.assertIsNotNone(tool._from_id)
        tool._reset()  # то, что вызывает биндинг <Key-Escape>
        self.assertIsNone(tool._from_id)

    def test_move_after_selecting_source_draws_preview(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = RelationTool(canvas, store)
        tool.activate()
        tool._on_click(FakeEvent(450, 350))
        self.assertIsNone(tool._preview_item)
        tool._on_move(FakeEvent(500, 350))
        self.assertIsNotNone(tool._preview_item)

    def test_preview_is_disabled_so_it_does_not_block_point_hover(self):
        """Регрессия: линия предпросмотра рисуется поверх точки-цели, пока
        курсор к ней приближается — без state="disabled" она становится
        "current item" вместо точки, и наведение (_bind_point_hover в
        tk_canvas.py) на точку-цель перестаёт срабатывать."""
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = RelationTool(canvas, store)
        tool.activate()
        tool._on_click(FakeEvent(450, 350))
        tool._on_move(FakeEvent(500, 350))
        self.assertEqual(canvas.widget.itemcget(tool._preview_item, "state"),
                          "disabled")

    def test_preview_has_no_arrow(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = RelationTool(canvas, store)
        tool.activate()
        tool._on_click(FakeEvent(450, 350))
        tool._on_move(FakeEvent(500, 350))
        self.assertEqual(canvas.widget.itemcget(tool._preview_item, "arrow"),
                          "none")

    def test_move_without_source_does_not_draw_preview(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = RelationTool(canvas, store)
        tool.activate()
        tool._on_move(FakeEvent(500, 350))
        self.assertIsNone(tool._preview_item)

    def test_deactivate_clears_pending_source(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = RelationTool(canvas, store)
        tool.activate()
        tool._on_click(FakeEvent(450, 350))
        tool.deactivate()
        self.assertIsNone(tool._from_id)


class TestMultiSelectTool(TkTestCase):
    """Выделение рамкой/кликом/по типу/всех. Меню правого клика тестируем
    напрямую по внутренним методам (_select_all/_select_by_type/
    _clear_selection) — сам tkinter.Menu.tk_popup() в headless-окружении
    без WindowServer не поднять, но это просто отображение, вся логика в
    этих методах."""

    def _store(self):
        store = FeatureStore()
        store.add("Point", (0.0, 0.0), obj_id="P-001")       # screen (450, 350)
        store.add("Point", (30.0, 30.0), obj_id="P-002")     # screen (480, 320)
        store.add("Point", (300.0, 300.0), obj_id="P-003")   # screen (750, 50), далеко
        store.add("Line", [(0.0, 0.0), (10.0, 0.0)], obj_id="L-001")
        return store

    def test_click_selects_single_object(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = MultiSelectTool(canvas, self._store())
        received = []
        tool.selection_changed.connect(lambda items: received.append(items))
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        tool._on_release(FakeEvent(450, 350))
        self.assertEqual(received, [[("Point", "P-001")]])

    def test_click_on_empty_spot_clears_selection(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = MultiSelectTool(canvas, self._store())
        received = []
        tool.selection_changed.connect(lambda items: received.append(items))
        tool.activate()
        tool._on_press(FakeEvent(0, 0))
        tool._on_release(FakeEvent(0, 0))
        self.assertEqual(received, [[]])

    def test_small_movement_is_still_treated_as_click(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = MultiSelectTool(canvas, self._store())
        received = []
        tool.selection_changed.connect(lambda items: received.append(items))
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        tool._on_drag(FakeEvent(451, 351))
        tool._on_release(FakeEvent(451, 351))  # сдвиг < CLICK_DRAG_THRESHOLD_PX
        self.assertEqual(received, [[("Point", "P-001")]])

    def test_drag_rect_selects_all_intersecting_features(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = MultiSelectTool(canvas, self._store())
        received = []
        tool.selection_changed.connect(lambda items: received.append(items))
        tool.activate()
        # рамка screen (400,300)-(500,400) -> map (-50,50)-(50,-50):
        # накрывает P-001 (0,0), P-002 (30,30) и L-001, но не P-003 (300,300)
        tool._on_press(FakeEvent(400, 300))
        tool._on_drag(FakeEvent(500, 400))
        tool._on_release(FakeEvent(500, 400))
        self.assertEqual(len(received), 1)
        self.assertEqual(set(received[0]),
                          {("Point", "P-001"), ("Point", "P-002"), ("Line", "L-001")})

    def test_drag_draws_rectangle_preview_then_clears_it(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = MultiSelectTool(canvas, self._store())
        tool.activate()
        tool._on_press(FakeEvent(400, 300))
        tool._on_drag(FakeEvent(500, 400))
        self.assertIsNotNone(tool._rect_item)
        tool._on_release(FakeEvent(500, 400))
        self.assertIsNone(tool._rect_item)

    def test_select_all(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._store()
        tool = MultiSelectTool(canvas, store)
        received = []
        tool.selection_changed.connect(lambda items: received.append(items))
        tool._select_all()
        self.assertEqual(len(received), 1)
        self.assertEqual(set(received[0]),
                          {("Point", "P-001"), ("Point", "P-002"),
                           ("Point", "P-003"), ("Line", "L-001")})

    def test_select_by_type(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = MultiSelectTool(canvas, self._store())
        received = []
        tool.selection_changed.connect(lambda items: received.append(items))
        tool._select_by_type("Point")
        self.assertEqual(len(received), 1)
        self.assertEqual(set(received[0]),
                          {("Point", "P-001"), ("Point", "P-002"), ("Point", "P-003")})

    def test_clear_selection(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = MultiSelectTool(canvas, self._store())
        received = []
        tool.selection_changed.connect(lambda items: received.append(items))
        tool._clear_selection()
        self.assertEqual(received, [[]])

    def test_deactivate_clears_pending_rect(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = MultiSelectTool(canvas, self._store())
        tool.activate()
        tool._on_press(FakeEvent(400, 300))
        tool._on_drag(FakeEvent(500, 400))
        tool.deactivate()
        self.assertIsNone(tool._press_pt)
        self.assertIsNone(tool._rect_item)

    def _make_shift_tool(self, store):
        """Инструмент с изменяемым внешним состоянием выделения — как
        _selection в tk_app.py, обновляемое через selection_changed."""
        current = []
        tool = MultiSelectTool(canvas=make_canvas(self.root, mupp=1.0), store=store,
                                get_selection=lambda: current)
        tool.selection_changed.connect(lambda items: current.__setitem__(
            slice(None), items))
        tool.activate()
        return tool, current

    def test_shift_click_adds_to_selection(self):
        tool, current = self._make_shift_tool(self._store())
        tool._on_press(FakeEvent(450, 350))
        tool._on_release(FakeEvent(450, 350))
        tool._on_press(FakeEvent(480, 320, state=SHIFT_STATE_MASK))
        tool._on_release(FakeEvent(480, 320, state=SHIFT_STATE_MASK))
        self.assertEqual(current, [("Point", "P-001"), ("Point", "P-002")])

    def test_shift_click_on_selected_item_toggles_it_off(self):
        tool, current = self._make_shift_tool(self._store())
        tool._on_press(FakeEvent(450, 350))
        tool._on_release(FakeEvent(450, 350))
        tool._on_press(FakeEvent(480, 320, state=SHIFT_STATE_MASK))
        tool._on_release(FakeEvent(480, 320, state=SHIFT_STATE_MASK))
        # снова shift+клик по P-002 — должен уйти из выделения
        tool._on_press(FakeEvent(480, 320, state=SHIFT_STATE_MASK))
        tool._on_release(FakeEvent(480, 320, state=SHIFT_STATE_MASK))
        self.assertEqual(current, [("Point", "P-001")])

    def test_shift_on_empty_spot_does_not_change_selection(self):
        tool, current = self._make_shift_tool(self._store())
        tool._on_press(FakeEvent(450, 350))
        tool._on_release(FakeEvent(450, 350))
        tool._on_press(FakeEvent(0, 0, state=SHIFT_STATE_MASK))
        tool._on_release(FakeEvent(0, 0, state=SHIFT_STATE_MASK))
        self.assertEqual(current, [("Point", "P-001")])

    def test_click_without_shift_replaces_selection(self):
        tool, current = self._make_shift_tool(self._store())
        tool._on_press(FakeEvent(450, 350))
        tool._on_release(FakeEvent(450, 350))
        tool._on_press(FakeEvent(480, 320))  # без Shift
        tool._on_release(FakeEvent(480, 320))
        self.assertEqual(current, [("Point", "P-002")])

    def test_shift_drag_rect_adds_to_existing_selection(self):
        store = self._store()
        tool, current = self._make_shift_tool(store)
        # сначала выделяем P-003 (далеко, вне будущей рамки) кликом
        tool._on_press(FakeEvent(750, 50))
        tool._on_release(FakeEvent(750, 50))
        self.assertEqual(current, [("Point", "P-003")])
        # рамка вокруг P-001/P-002/L-001 с зажатым Shift — должна добавиться
        tool._on_press(FakeEvent(400, 300, state=SHIFT_STATE_MASK))
        tool._on_drag(FakeEvent(500, 400, state=SHIFT_STATE_MASK))
        tool._on_release(FakeEvent(500, 400, state=SHIFT_STATE_MASK))
        self.assertEqual(
            set(current),
            {("Point", "P-003"), ("Point", "P-001"), ("Point", "P-002"), ("Line", "L-001")})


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


class TestMoveTool(TkTestCase):
    """Выделить объект и перетащить его целиком — все точки сдвигаются на
    один и тот же вектор (в отличие от EditGeomTool, который двигает
    только одну вершину)."""

    def test_drag_moves_whole_polygon(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Polygon", [(0.0, 0.0), (100.0, 0.0), (100.0, 100.0),
                               (0.0, 100.0)], obj_id="O-001")
        tool = MoveTool(canvas, store)
        changed = []
        tool.geom_changed.connect(
            lambda obj_id, gt, geom: changed.append((obj_id, gt, geom)))
        tool.activate()

        tool._on_press(FakeEvent(500, 300))  # клик внутри полигона, не на вершине
        self.assertIsNotNone(tool._dragging)
        tool._on_drag(FakeEvent(550, 250))
        tool._on_release(FakeEvent(550, 250))  # сдвиг screen (+50,-50) -> map (+50,+50)

        geometry = store.find("Polygon", "O-001")["geometry"]
        self.assertEqual(geometry, [(50.0, 50.0), (150.0, 50.0),
                                     (150.0, 150.0), (50.0, 150.0)])
        self.assertEqual(len(changed), 1)

    def test_drag_moves_point(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Point", (0.0, 0.0), obj_id="P-001")
        tool = MoveTool(canvas, store)
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        tool._on_drag(FakeEvent(460, 350))
        tool._on_release(FakeEvent(460, 350))
        self.assertEqual(store.find("Point", "P-001")["geometry"], (10.0, 0.0))

    def test_relation_is_not_movable(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Relation", [(0.0, 0.0), (100.0, 0.0)], obj_id="R-001",
                   **{"from": "P-001", "to": "P-002"})
        tool = MoveTool(canvas, store)
        tool.activate()
        tool._on_press(FakeEvent(500, 350))  # середина связи
        self.assertIsNone(tool._dragging)

    def test_press_on_empty_spot_does_not_start_drag(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Point", (0.0, 0.0), obj_id="P-001")
        tool = MoveTool(canvas, store)
        tool.activate()
        tool._on_press(FakeEvent(0, 0))
        self.assertIsNone(tool._dragging)

    def test_deactivate_cancels_pending_drag(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Point", (0.0, 0.0), obj_id="P-001")
        tool = MoveTool(canvas, store)
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        tool.deactivate()
        self.assertIsNone(tool._dragging)


class TestTransformTool(TkTestCase):
    """Масштаб/поворот полигона/линии целиком через маркеры. Квадрат
    map (-50,50)-(50,50)-(50,-50)-(-50,-50) -> screen
    (400,300)-(500,300)-(500,400)-(400,400), центр bbox — screen (450,350)
    (при mupp=1.0, center (0,0), совпадает с центром канваса 900x700)."""

    def _square_store(self):
        store = FeatureStore()
        store.add("Polygon", [(-50.0, 50.0), (50.0, 50.0),
                               (50.0, -50.0), (-50.0, -50.0)], obj_id="O-001")
        return store

    def test_press_inside_shape_selects_and_shows_handles(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = TransformTool(canvas, self._square_store())
        tool.activate()
        tool._on_press(FakeEvent(450, 350))  # внутри квадрата
        self.assertEqual(tool._selected, ("Polygon", "O-001"))
        self.assertEqual(len(tool._handle_items), 3)  # линия + 2 маркера

    def test_press_outside_shape_deselects(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = TransformTool(canvas, self._square_store())
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        tool._on_press(FakeEvent(0, 0))  # далеко от квадрата
        self.assertIsNone(tool._selected)
        self.assertEqual(tool._handle_items, [])

    def test_press_on_scale_handle_starts_scale_drag(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = TransformTool(canvas, self._square_store())
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        scale_pt, _ = tool._bbox_handles(
            tool._screen_points(tool._current_feature()))
        tool._on_press(FakeEvent(int(scale_pt[0]), int(scale_pt[1])))
        self.assertIsNotNone(tool._drag)
        self.assertEqual(tool._drag[0], "scale")

    def test_press_on_rotate_handle_starts_rotate_drag(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = TransformTool(canvas, self._square_store())
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        _, rotate_pt = tool._bbox_handles(
            tool._screen_points(tool._current_feature()))
        tool._on_press(FakeEvent(int(rotate_pt[0]), int(rotate_pt[1])))
        self.assertIsNotNone(tool._drag)
        self.assertEqual(tool._drag[0], "rotate")

    def test_scale_drag_doubles_size_around_bbox_center(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._square_store()
        tool = TransformTool(canvas, store)
        changed = []
        tool.geom_changed.connect(
            lambda obj_id, gt, geom: changed.append((obj_id, gt, geom)))
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        # угловой маркер — screen (500, 400), пивот — screen (450, 350)
        tool._on_press(FakeEvent(500, 400))
        tool._on_drag(FakeEvent(550, 450))   # вдвое дальше от пивота
        tool._on_release(FakeEvent(550, 450))

        geometry = store.find("Polygon", "O-001")["geometry"]
        self.assertEqual(geometry, [(-100.0, 100.0), (100.0, 100.0),
                                     (100.0, -100.0), (-100.0, -100.0)])
        self.assertEqual(len(changed), 1)

    def test_rotate_drag_by_90_degrees(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = self._square_store()
        tool = TransformTool(canvas, store)
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        _, rotate_pt = tool._bbox_handles(
            tool._screen_points(tool._current_feature()))
        tool._on_press(FakeEvent(int(rotate_pt[0]), int(rotate_pt[1])))
        pivot = tool._drag[2]
        dx, dy = rotate_pt[0] - pivot[0], rotate_pt[1] - pivot[1]
        # поворот вектора на 90° по часовой (экранная конвенция rotate_point)
        new_x, new_y = pivot[0] - dy, pivot[1] + dx
        tool._on_drag(FakeEvent(int(new_x), int(new_y)))
        tool._on_release(FakeEvent(int(new_x), int(new_y)))

        geometry = store.find("Polygon", "O-001")["geometry"]
        for (ox, oy), (nx, ny) in zip(
                [(-50.0, 50.0), (50.0, 50.0), (50.0, -50.0), (-50.0, -50.0)],
                geometry):
            # после поворота на 90° каждая вершина квадрата занимает место
            # соседней — просто проверяем, что расстояние до центра то же
            self.assertAlmostEqual(math.hypot(nx, ny), math.hypot(ox, oy), places=6)

    def test_point_is_not_selectable(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Point", (0.0, 0.0), obj_id="P-001")
        tool = TransformTool(canvas, store)
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        self.assertIsNone(tool._selected)

    def test_relation_is_not_selectable(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Relation", [(0.0, 0.0), (100.0, 0.0)], obj_id="R-001",
                   **{"from": "P-001", "to": "P-002"})
        tool = TransformTool(canvas, store)
        tool.activate()
        tool._on_press(FakeEvent(500, 350))  # середина связи
        self.assertIsNone(tool._selected)

    def test_canvas_redraw_repaints_handles(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = TransformTool(canvas, self._square_store())
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        self.assertEqual(len(tool._handle_items), 3)
        canvas.redraw()  # полный delete("all") + перерисовка фич
        self.assertEqual(len(tool._handle_items), 3)

    def test_deactivate_clears_selection_and_handles(self):
        canvas = make_canvas(self.root, mupp=1.0)
        tool = TransformTool(canvas, self._square_store())
        tool.activate()
        tool._on_press(FakeEvent(450, 350))
        tool.deactivate()
        self.assertIsNone(tool._selected)
        self.assertEqual(tool._handle_items, [])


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

    def test_press_on_segment_inserts_vertex_and_starts_dragging_it(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Line", [(0.0, 0.0), (100.0, 0.0)], obj_id="L-001")
        tool = EditGeomTool(canvas, store)
        changed = []
        tool.geom_changed.connect(
            lambda obj_id, gt, geom: changed.append((obj_id, gt, geom)))
        tool.activate()

        tool._on_press(FakeEvent(500, 350))  # середина сегмента -> map (50, 0)
        self.assertEqual(tool._dragging, ("Line", "L-001", 1))
        self.assertEqual(store.find("Line", "L-001")["geometry"],
                          [(0.0, 0.0), (50.0, 0.0), (100.0, 0.0)])
        self.assertEqual(changed, [("L-001", "Line",
                                     [(0.0, 0.0), (50.0, 0.0), (100.0, 0.0)])])

        # вставленную вершину сразу можно тащить дальше — обычный drag
        tool._on_drag(FakeEvent(500, 300))
        tool._on_release(FakeEvent(500, 300))
        geometry = store.find("Line", "L-001")["geometry"]
        self.assertAlmostEqual(geometry[1][1], 50.0)

    def test_press_on_polygon_closing_edge_appends_vertex(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        # квадрат screen (450,250)-(650,250)-(650,450)-(450,450)
        store.add("Polygon", [(0.0, 100.0), (200.0, 100.0),
                               (200.0, -100.0), (0.0, -100.0)], obj_id="O-001")
        tool = EditGeomTool(canvas, store)
        tool.activate()

        # середина замыкающего ребра (0,-100)->(0,100) -> screen (450, 350)
        tool._on_press(FakeEvent(450, 350))
        self.assertEqual(tool._dragging, ("Polygon", "O-001", 4))
        geometry = store.find("Polygon", "O-001")["geometry"]
        self.assertEqual(len(geometry), 5)
        self.assertEqual(geometry[-1], (0.0, 0.0))

    def test_press_not_near_any_segment_does_not_insert(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Line", [(0.0, 0.0), (100.0, 0.0)], obj_id="L-001")
        tool = EditGeomTool(canvas, store)
        tool.activate()
        tool._on_press(FakeEvent(500, 0))  # далеко от линии
        self.assertIsNone(tool._dragging)
        self.assertEqual(store.find("Line", "L-001")["geometry"],
                          [(0.0, 0.0), (100.0, 0.0)])

    def test_hover_on_vertex_shows_vertex_cursor(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Line", [(0.0, 0.0), (100.0, 0.0)], obj_id="L-001")
        tool = EditGeomTool(canvas, store)
        tool.activate()
        tool._on_hover(FakeEvent(450, 350))  # рядом с вершиной (0,0)
        self.assertEqual(canvas.widget.cget("cursor"), "hand2")

    def test_hover_on_edge_shows_edge_cursor(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Line", [(0.0, 0.0), (100.0, 0.0)], obj_id="L-001")
        tool = EditGeomTool(canvas, store)
        tool.activate()
        tool._on_hover(FakeEvent(500, 350))  # середина сегмента, не вершина
        self.assertEqual(canvas.widget.cget("cursor"), "plus")

    def test_hover_on_empty_spot_resets_cursor(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Line", [(0.0, 0.0), (100.0, 0.0)], obj_id="L-001")
        tool = EditGeomTool(canvas, store)
        tool.activate()
        tool._on_hover(FakeEvent(500, 350))
        tool._on_hover(FakeEvent(0, 0))  # далеко от линии
        self.assertEqual(canvas.widget.cget("cursor"), "")

    def test_hover_during_drag_does_not_change_cursor(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Line", [(0.0, 0.0), (100.0, 0.0)], obj_id="L-001")
        tool = EditGeomTool(canvas, store)
        tool.activate()
        tool._on_press(FakeEvent(450, 350))  # начали тащить вершину (0,0)
        canvas.widget.config(cursor="hand2")
        tool._on_hover(FakeEvent(0, 0))  # переместились куда-то ещё во время драга
        self.assertEqual(canvas.widget.cget("cursor"), "hand2")  # не тронут

    def test_deactivate_resets_cursor(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Line", [(0.0, 0.0), (100.0, 0.0)], obj_id="L-001")
        tool = EditGeomTool(canvas, store)
        tool.activate()
        tool._on_hover(FakeEvent(450, 350))
        tool.deactivate()
        self.assertEqual(canvas.widget.cget("cursor"), "")

    def test_right_click_deletes_vertex(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Polygon", [(0.0, 100.0), (200.0, 100.0),
                               (200.0, -100.0), (0.0, -100.0)], obj_id="O-001")
        tool = EditGeomTool(canvas, store)
        changed = []
        tool.geom_changed.connect(
            lambda obj_id, gt, geom: changed.append((obj_id, gt, geom)))
        tool.activate()

        tool._on_right_press(FakeEvent(450, 250))  # рядом с (0, 100)
        geometry = store.find("Polygon", "O-001")["geometry"]
        self.assertEqual(len(geometry), 3)
        self.assertNotIn((0.0, 100.0), geometry)
        self.assertEqual(len(changed), 1)

    def test_right_click_refuses_below_minimum_vertices(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Polygon", [(0.0, 100.0), (200.0, 100.0), (100.0, -100.0)],
                   obj_id="O-001")
        tool = EditGeomTool(canvas, store)
        changed = []
        tool.geom_changed.connect(lambda *a: changed.append(a))
        tool.activate()

        tool._on_right_press(FakeEvent(450, 250))  # рядом с (0, 100)
        self.assertEqual(store.find("Polygon", "O-001")["geometry"],
                          [(0.0, 100.0), (200.0, 100.0), (100.0, -100.0)])
        self.assertEqual(changed, [])

    def test_right_click_on_point_is_noop(self):
        canvas = make_canvas(self.root, mupp=1.0)
        store = FeatureStore()
        store.add("Point", (0.0, 0.0), obj_id="P-001")
        tool = EditGeomTool(canvas, store)
        changed = []
        tool.geom_changed.connect(lambda *a: changed.append(a))
        tool.activate()
        tool._on_right_press(FakeEvent(450, 350))  # рядом с точкой
        self.assertEqual(store.find("Point", "P-001")["geometry"], (0.0, 0.0))
        self.assertEqual(changed, [])


if __name__ == "__main__":
    unittest.main()
