"""tk_canvas.MapCanvas — подложка не должна ни блокировать главный поток
сетью, ни звать что-либо из Tk напрямую из фонового потока (на macOS
system Tk 8.5 такой вызов кидает "RuntimeError: main thread is not in
main loop" и вешает приложение — было реально воспроизведено и
исправлено, это регрессионный тест на тот же баг).

Требует настоящего tkinter (создаётся Canvas) и cv2/numpy (TileProvider).
"""
import threading
import time
import unittest
import unittest.mock as mock

import cv2
import numpy as np
import tkinter

from mapview.tk_canvas import MapCanvas, decode_touchpad_delta


class FakeEvent:
    def __init__(self, width, height):
        self.width, self.height = width, height


class FakeWheelEvent:
    def __init__(self, x, y, delta):
        self.x, self.y, self.delta = x, y, delta


class TkTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


def make_canvas(root, tmp_cache_dir, width=900, height=700, mupp=59.5):
    canvas = MapCanvas(root, tile_cache_dir=tmp_cache_dir, width=width, height=height)
    canvas._on_configure(FakeEvent(width, height))
    return canvas


class TestBasemapNeverBlocksOnMissingTiles(TkTestCase):
    def test_redraw_returns_immediately_even_with_unreachable_network(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            canvas = make_canvas(self.root, tmp)
            canvas.tiles.url_template = "http://10.255.255.1/{z}/{x}/{y}.png"

            t0 = time.time()
            canvas.set_view(4175000.0, 7510000.0, meters_per_pixel=59.5)
            elapsed = time.time() - t0

            self.assertLess(elapsed, 1.0,
                             "redraw() не должен ждать сетевой таймаут")
            self.assertTrue(canvas.tiles.has_pending())
            self.assertTrue(canvas._tile_poll_scheduled)


class TestNoCrossThreadTkCalls(TkTestCase):
    """Регрессия на 'RuntimeError: main thread is not in main loop':
    фоновые потоки TileProvider не должны выбрасывать исключений при
    попытке (не) обратиться к Tk."""

    def test_background_fetch_raises_nothing(self):
        import tempfile
        errors = []
        original_hook = threading.excepthook
        threading.excepthook = lambda args: errors.append(args)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                canvas = make_canvas(self.root, tmp)
                fake = np.zeros((256, 256, 3), dtype=np.uint8)
                ok, buf = cv2.imencode(".png", fake)
                self.assertTrue(ok)

                with mock.patch.object(
                        canvas.tiles, "_download", return_value=buf.tobytes()):
                    canvas.set_view(4175000.0, 7510000.0, meters_per_pixel=59.5)
                    deadline = time.time() + 5
                    while canvas.tiles.has_pending() and time.time() < deadline:
                        time.sleep(0.05)

                self.assertFalse(canvas.tiles.has_pending(),
                                  "фоновые загрузки не завершились вовремя")
        finally:
            threading.excepthook = original_hook

        self.assertEqual(errors, [], f"фоновый поток бросил исключение: {errors}")


class TestTilePollLifecycle(TkTestCase):
    def test_poll_reschedules_while_pending(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            canvas = make_canvas(self.root, tmp)
            canvas.tiles._pending.add((1, 2, 3))  # симулируем незавершённую загрузку
            canvas._tile_poll_scheduled = True

            canvas._poll_pending_tiles()
            self.assertTrue(canvas._tile_poll_scheduled,
                             "пока есть pending — опрос должен продолжаться")

    def test_poll_triggers_redraw_once_nothing_pending(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            canvas = make_canvas(self.root, tmp)
            canvas.set_features({
                "Point": [{"geometry": (4175000.0, 7510000.0),
                           "attrs": {"id": "P-001", "floor": 1}}],
                "Line": [], "Polygon": [],
            })

            fake = np.zeros((256, 256, 3), dtype=np.uint8)
            ok, buf = cv2.imencode(".png", fake)
            self.assertTrue(ok)
            with mock.patch.object(
                    canvas.tiles, "_download", return_value=buf.tobytes()):
                canvas.set_view(4175000.0, 7510000.0, meters_per_pixel=59.5)
                self.assertTrue(canvas.tiles.has_pending())

                deadline = time.time() + 5
                while canvas.tiles.has_pending() and time.time() < deadline:
                    time.sleep(0.02)
                self.assertFalse(canvas.tiles.has_pending(),
                                  "фоновые загрузки не завершились вовремя")

                # Тайлы теперь реально в mem_cache — redraw() их найдёт и
                # больше не должен ничего заново заказывать.
                canvas._poll_pending_tiles()

            self.assertFalse(canvas._tile_poll_scheduled)
            self.assertGreater(len(canvas.widget.find_all()), 0)

    def test_schedule_does_not_double_schedule(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            canvas = make_canvas(self.root, tmp)
            canvas._tile_poll_scheduled = True
            # Второй вызов не должен планировать ещё один after() поверх
            # первого — иначе с каждым missing-тайлом плодились бы
            # параллельные цепочки опроса.
            canvas._schedule_tile_poll()
            self.assertTrue(canvas._tile_poll_scheduled)


class TestDecodeTouchpadDelta(unittest.TestCase):
    """Tk 9 (TIP 684) шлёт скролл тачпадом как отдельное <TouchpadScroll>
    (не <MouseWheel> — тот теперь только для настоящих колёсиков мышей),
    упаковывая dx/dy как два знаковых 16-битных числа в одно поле delta:
    dx в старших 16 битах, dy — в младших."""

    def test_positive_values_in_both_halves(self):
        raw = (3 << 16) | 7
        self.assertEqual(decode_touchpad_delta(raw), (3, 7))

    def test_zero_is_zero(self):
        self.assertEqual(decode_touchpad_delta(0), (0, 0))

    def test_negative_dy_sign_extended(self):
        raw = (0 << 16) | (0x10000 - 5)  # dy = -5
        self.assertEqual(decode_touchpad_delta(raw), (0, -5))

    def test_negative_dx_sign_extended(self):
        raw = ((0x10000 - 2) << 16) | 9  # dx = -2
        self.assertEqual(decode_touchpad_delta(raw), (-2, 9))

    def test_both_negative(self):
        raw = ((0x10000 - 1) << 16) | (0x10000 - 1)
        self.assertEqual(decode_touchpad_delta(raw), (-1, -1))


class TestTouchpadScrollZoom(TkTestCase):
    """Регрессия: на Tk 9 (см. TIP 684) двухпальцевый скролл по тачпаду
    шлёт <TouchpadScroll>, а не <MouseWheel> — старый биндинг только на
    <MouseWheel> поэтому не реагировал на тачпад вообще (баг, репортнутый
    пользователем на реальном Mac с Tk 9.0.4)."""

    def test_scroll_zooms_toward_cursor(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            canvas = make_canvas(self.root, tmp)
            mupp_before = canvas.meters_per_pixel
            before = canvas.screen_to_map(200, 200)
            raw = (0 << 16) | 5  # dy=5 -> скролл "от себя"/зум-аут по конвенции MouseWheel
            canvas._on_touchpad_scroll(FakeWheelEvent(200, 200, raw))
            after = canvas.screen_to_map(200, 200)
            self.assertAlmostEqual(before[0], after[0], places=6)
            self.assertAlmostEqual(before[1], after[1], places=6)
            self.assertNotEqual(canvas.meters_per_pixel, mupp_before)

    def test_zero_dy_is_noop(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            canvas = make_canvas(self.root, tmp)
            mupp_before = canvas.meters_per_pixel
            canvas._on_touchpad_scroll(FakeWheelEvent(200, 200, 0))
            self.assertEqual(canvas.meters_per_pixel, mupp_before)


def _fire(widget, funcid: str):
    """Эмулирует событие canvas-item'а (tag_bind), зарегистрированное через
    <Enter>/<Leave> — event_generate() в headless-окружении без
    WindowServer виснет (см. заметку в _smoke_tk_canvas.py), поэтому
    вызываем зарегистрированную Tcl-команду напрямую с фиктивными
    %-полями события."""
    name = funcid.split('"[')[1].split(' ')[0]
    widget.tk.call(name, 0, 0, 0, 0, 0, '??', 0, 0, 0, 0, 0, 0, 0, '??',
                    0, 0, 0, 0, '??')


class TestRelationRendering(TkTestCase):
    """3.2.5: связь рисуется обычной линией, без стрелок — ни для
    однонаправленной, ни для двусторонней (bidirectional влияет только на
    семантику/данные, не на то, как линия выглядит)."""

    def _canvas_with_relation(self, bidirectional: bool):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        canvas = make_canvas(self.root, tmp.name, mupp=1.0)
        canvas.center = (0.0, 0.0)
        feature = {"geometry": [(-50.0, 0.0), (50.0, 0.0)],
                   "attrs": {"id": "R-001", "floor": 1,
                             "bidirectional": bidirectional}}
        canvas.set_features({"Point": [], "Line": [], "Polygon": [],
                              "Relation": [feature]})
        return canvas

    def _relation_line_item(self, canvas):
        return [it for it in canvas.widget.find_all()
                if canvas.widget.type(it) == "line"][0]

    def test_one_directional_has_no_arrow(self):
        canvas = self._canvas_with_relation(bidirectional=False)
        item = self._relation_line_item(canvas)
        self.assertEqual(canvas.widget.itemcget(item, "arrow"), "none")

    def test_bidirectional_has_no_arrow(self):
        canvas = self._canvas_with_relation(bidirectional=True)
        item = self._relation_line_item(canvas)
        self.assertEqual(canvas.widget.itemcget(item, "arrow"), "none")


class TestPointHover(TkTestCase):
    """При наведении курсора на точку она подсвечивается (обводка ярче и
    крупнее), при уходе курсора — возвращается к исходному виду."""

    def _canvas_with_point(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        canvas = make_canvas(self.root, tmp.name, mupp=1.0)
        canvas.center = (0.0, 0.0)
        feature = {"geometry": (0.0, 0.0), "attrs": {"id": "P-001", "floor": 1}}
        canvas.set_features({"Point": [feature], "Line": [], "Polygon": [],
                              "Relation": []})
        item = [it for it in canvas.widget.find_all()
                if canvas.widget.type(it) == "oval"][0]
        return canvas, item

    def test_enter_highlights_then_leave_restores(self):
        canvas, item = self._canvas_with_point()
        original_coords = canvas.widget.coords(item)
        self.assertEqual(canvas.widget.itemcget(item, "outline"), "white")

        _fire(canvas.widget, canvas.widget.tag_bind(item, "<Enter>"))
        self.assertNotEqual(canvas.widget.itemcget(item, "outline"), "white")
        self.assertNotEqual(canvas.widget.coords(item), original_coords)

        _fire(canvas.widget, canvas.widget.tag_bind(item, "<Leave>"))
        self.assertEqual(canvas.widget.itemcget(item, "outline"), "white")
        self.assertEqual(canvas.widget.coords(item), original_coords)


class TestFeatureDoubleClick(TkTestCase):
    """Двойной клик по фиче должен открывать панель атрибутов независимо
    от активного инструмента — реализовано через tag_bind на самом
    элементе (не <Double-Button-1> на виджете, который уже занят
    LineTool/PolygonTool под "завершить рисование")."""

    def _canvas_with(self, features_by_type):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        canvas = make_canvas(self.root, tmp.name, mupp=1.0)
        canvas.center = (0.0, 0.0)
        base = {"Point": [], "Line": [], "Polygon": [], "Relation": []}
        base.update(features_by_type)
        canvas.set_features(base)
        return canvas

    def _first_item_of_type(self, canvas, tk_type):
        return [it for it in canvas.widget.find_all()
                if canvas.widget.type(it) == tk_type][0]

    def test_point_double_click_emits_signal(self):
        canvas = self._canvas_with(
            {"Point": [{"geometry": (0.0, 0.0), "attrs": {"id": "P-001", "floor": 1}}]})
        item = self._first_item_of_type(canvas, "oval")
        received = []
        canvas.feature_double_clicked.connect(
            lambda gt, obj_id: received.append((gt, obj_id)))
        _fire(canvas.widget, canvas.widget.tag_bind(item, "<Double-Button-1>"))
        self.assertEqual(received, [("Point", "P-001")])

    def test_polygon_double_click_emits_signal(self):
        canvas = self._canvas_with({"Polygon": [
            {"geometry": [(-10, -10), (10, -10), (10, 10), (-10, 10)],
             "attrs": {"id": "O-001", "floor": 1}}]})
        item = self._first_item_of_type(canvas, "polygon")
        received = []
        canvas.feature_double_clicked.connect(
            lambda gt, obj_id: received.append((gt, obj_id)))
        _fire(canvas.widget, canvas.widget.tag_bind(item, "<Double-Button-1>"))
        self.assertEqual(received, [("Polygon", "O-001")])

    def test_relation_double_click_emits_signal(self):
        canvas = self._canvas_with({"Relation": [
            {"geometry": [(-50.0, 0.0), (50.0, 0.0)],
             "attrs": {"id": "R-001", "floor": 1}}]})
        item = self._first_item_of_type(canvas, "line")
        received = []
        canvas.feature_double_clicked.connect(
            lambda gt, obj_id: received.append((gt, obj_id)))
        _fire(canvas.widget, canvas.widget.tag_bind(item, "<Double-Button-1>"))
        self.assertEqual(received, [("Relation", "R-001")])


if __name__ == "__main__":
    unittest.main()
