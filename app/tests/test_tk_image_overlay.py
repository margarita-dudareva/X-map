"""Требует cv2/numpy (+ tkinter для части тестов bgra_to_photoimage) —
запускать через venv, где они есть, как и test_tile_provider.py.
"""
import math
import tkinter
import unittest
import unittest.mock

import cv2
import numpy as np

from mapview.tk_canvas import MapCanvas
from ui import tk_image_overlay
from ui.tk_image_overlay import (
    rotated_bbox_size, render_overlay_bgra, bgra_to_photoimage,
    ImageOverlayItem, ImageOverlayTool, ImageOverlayManager,
)
from mapview.overlay_geometry import rotate_point


def solid_bgra(w, h, color=(0, 0, 0, 255)):
    img = np.zeros((h, w, 4), dtype=np.uint8)
    img[:, :] = color
    return img


class TestRotatedBboxSize(unittest.TestCase):
    def test_no_rotation_is_identity(self):
        self.assertEqual(rotated_bbox_size(100, 50, 0), (100, 50))

    def test_90_degrees_swaps_dimensions(self):
        w, h = rotated_bbox_size(100, 50, 90)
        self.assertEqual((w, h), (50, 100))

    def test_45_degrees_grows_both_dimensions(self):
        w, h = rotated_bbox_size(100, 100, 45)
        expected = math.ceil(100 * math.sqrt(2))
        self.assertEqual((w, h), (expected, expected))


class TestRenderOverlayBgra(unittest.TestCase):
    def test_output_size_matches_bbox_at_zero_rotation(self):
        src = solid_bgra(10, 10)
        bbox_w, bbox_h, rotated = render_overlay_bgra(src, 40, 20, 0, 1.0)
        self.assertEqual((bbox_w, bbox_h), (40, 20))
        self.assertEqual(rotated.shape[:2], (20, 40))

    def test_opacity_scales_alpha_channel(self):
        src = solid_bgra(10, 10, color=(1, 2, 3, 255))
        _, _, rotated = render_overlay_bgra(src, 10, 10, 0, 0.5)
        # Внутри (не на границе интерполяции) альфа должна быть ~127
        center_alpha = rotated[5, 5, 3]
        self.assertAlmostEqual(int(center_alpha), 127, delta=2)

    def test_outside_rotated_rect_is_transparent(self):
        src = solid_bgra(10, 10)
        bbox_w, bbox_h, rotated = render_overlay_bgra(src, 10, 10, 45, 1.0)
        # Угол итогового (увеличенного под поворот) холста должен остаться
        # прозрачным — туда не попадает повёрнутый прямоугольник.
        self.assertEqual(rotated[0, 0, 3], 0)

    def test_rotation_direction_matches_overlay_geometry_convention(self):
        # Маркер в правом верхнем углу источника; после поворота на 90°
        # должен оказаться там же, где предсказывает rotate_point(...),
        # который уже сверен с QPainter.rotate() (см. overlay_geometry).
        w, h = 20, 20
        src = np.zeros((h, w, 4), dtype=np.uint8)
        src[0, w - 1] = (255, 255, 255, 255)  # (x=19, y=0), центр (10,10)

        bbox_w, bbox_h, rotated = render_overlay_bgra(src, w, h, 90, 1.0)
        ys, xs = np.where(rotated[:, :, 0] > 100)
        self.assertEqual(len(xs), 1)
        actual = (int(xs[0]), int(ys[0]))

        lx, ly = (w - 1) - w / 2.0, 0 - h / 2.0
        rx, ry = rotate_point(lx, ly, 90)
        expected = (round(rx + bbox_w / 2.0), round(ry + bbox_h / 2.0))
        self.assertLessEqual(abs(actual[0] - expected[0]), 1)
        self.assertLessEqual(abs(actual[1] - expected[1]), 1)


class TestBgraToPhotoImage(unittest.TestCase):
    def test_png_alpha_round_trip_via_tkinter(self):
        try:
            import tkinter
        except ImportError:
            self.skipTest("tkinter недоступен")
        try:
            root = tkinter.Tk()
        except tkinter.TclError:
            self.skipTest("нет дисплея для Tk")
        root.withdraw()
        try:
            bgra = solid_bgra(4, 4, color=(0, 0, 255, 255))  # BGR красный, непрозрачный
            photo = bgra_to_photoimage(bgra)
            self.assertEqual(photo.width(), 4)
            self.assertEqual(photo.height(), 4)
        finally:
            root.destroy()

    def test_fully_transparent_does_not_crash(self):
        try:
            import tkinter
        except ImportError:
            self.skipTest("tkinter недоступен")
        try:
            root = tkinter.Tk()
        except tkinter.TclError:
            self.skipTest("нет дисплея для Tk")
        root.withdraw()
        try:
            bgra = solid_bgra(4, 4, color=(10, 20, 30, 0))
            photo = bgra_to_photoimage(bgra)
            self.assertEqual(photo.width(), 4)
        finally:
            root.destroy()


class FakeEvent:
    def __init__(self, x, y, width=None, height=None):
        self.x, self.y = x, y
        self.width, self.height = width, height


class TkTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


def make_canvas(root, width=900, height=700, mupp=1.0):
    canvas = MapCanvas(root, tile_cache_dir=None, width=width, height=height)
    canvas._on_configure(FakeEvent(0, 0, width=width, height=height))
    canvas.center = (0.0, 0.0)
    canvas.meters_per_pixel = mupp
    return canvas


class TestLockedOverlay(TkTestCase):
    """«Сохранить» должно навсегда убрать маркеры/возможность тащить —
    иначе панель и ручки продолжают лезть при каждом клике по инструменту
    оверлея, что и было исходной жалобой."""

    def _make_item(self, canvas):
        bgra = solid_bgra(20, 10)
        return ImageOverlayItem(canvas, bgra, center=(0.0, 0.0), width_map=20.0)

    def test_locked_item_ignores_set_handles_visible(self):
        canvas = make_canvas(self.root)
        item = self._make_item(canvas)
        item.set_locked(True)
        item.set_handles_visible(True)
        self.assertFalse(item.show_handles)

    def test_unlocked_item_still_shows_handles(self):
        canvas = make_canvas(self.root)
        item = self._make_item(canvas)
        item.set_handles_visible(True)
        self.assertTrue(item.show_handles)

    def test_locking_hides_currently_visible_handles(self):
        canvas = make_canvas(self.root)
        item = self._make_item(canvas)
        item.set_handles_visible(True)
        item.set_locked(True)
        self.assertFalse(item.show_handles)

    def test_tool_press_does_nothing_on_locked_item(self):
        canvas = make_canvas(self.root)
        item = self._make_item(canvas)
        item.set_locked(True)
        tool = ImageOverlayTool(canvas, lambda: item)
        tool.activate()

        center_screen = canvas.map_to_screen(*item.center)
        tool._on_press(FakeEvent(round(center_screen[0]), round(center_screen[1])))
        self.assertIsNone(tool._mode)

    def test_tool_press_still_works_when_unlocked(self):
        canvas = make_canvas(self.root)
        item = self._make_item(canvas)
        tool = ImageOverlayTool(canvas, lambda: item)
        tool.activate()

        center_screen = canvas.map_to_screen(*item.center)
        tool._on_press(FakeEvent(round(center_screen[0]), round(center_screen[1])))
        self.assertEqual(tool._mode, "move")


class TestManagerSaveFlow(TkTestCase):
    def _load_test_image(self, mgr, tmp_path):
        arr = np.zeros((50, 100, 3), dtype=np.uint8)
        cv2.imwrite(tmp_path, arr)
        return mgr.load(tmp_path)

    def test_save_locks_item_and_hides_panel(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "test.png")
            self.assertTrue(self._load_test_image(mgr, path))

        self.assertFalse(mgr.item.locked)
        mgr._on_save_click()
        self.assertTrue(mgr.item.locked)

    def test_save_emits_editing_finished(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        received = []
        mgr.editing_finished.connect(lambda: received.append(True))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "test.png")
            self._load_test_image(mgr, path)
        mgr._on_save_click()
        self.assertEqual(received, [True])

    def test_reactivating_tool_after_save_shows_no_handles(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "test.png")
            self._load_test_image(mgr, path)
        mgr._on_save_click()

        # Пользователь снова кликает по инструменту "Оверлей" на тулбаре —
        # маркеры не должны появиться заново, раз уже сохранено.
        mgr.tool.activate()
        self.assertFalse(mgr.item.show_handles)

    def test_panel_save_button_triggers_manager_save(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "test.png")
            self._load_test_image(mgr, path)

        mgr.panel._on_save_click()  # эмулируем клик по кнопке "💾 Сохранить"
        self.assertTrue(mgr.item.locked)

    def test_loading_new_image_resets_lock(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path1 = os.path.join(tmp, "a.png")
            self._load_test_image(mgr, path1)
            mgr._on_save_click()
            self.assertTrue(mgr.item.locked)

            path2 = os.path.join(tmp, "b.png")
            self._load_test_image(mgr, path2)
            self.assertFalse(mgr.item.locked)


class TestNameAndFloor(TkTestCase):
    """Оверлей — редактируемый объект (имя + этаж) в левой панели."""

    def _load_test_image(self, mgr, tmp_path):
        arr = np.zeros((50, 100, 3), dtype=np.uint8)
        cv2.imwrite(tmp_path, arr)
        return mgr.load(tmp_path)

    def test_load_sets_name_from_filename_and_floor_from_callback(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None,
                                   get_current_floor=lambda: 3)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        self.assertEqual(mgr.item.name, "plan.png")
        self.assertEqual(mgr.item.floor, 3)

    def test_load_without_get_current_floor_defaults_to_1(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        self.assertEqual(mgr.item.floor, 1)

    def test_load_emits_overlay_added(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        received = []
        mgr.overlay_added.connect(lambda: received.append(True))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        self.assertEqual(received, [True])

    def test_remove_emits_overlay_removed(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        received = []
        mgr.overlay_removed.connect(lambda: received.append(True))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        mgr.remove()
        self.assertEqual(received, [True])

    def test_save_attrs_updates_name_and_floor(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        mgr.save_attrs({"name": "Второй этаж", "floor": 2})
        self.assertEqual(mgr.item.name, "Второй этаж")
        self.assertEqual(mgr.item.floor, 2)

    def test_save_attrs_coerces_float_floor_from_spinner(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        mgr.save_attrs({"name": "x", "floor": 4.0})  # DoubleVar.get() -> float
        self.assertEqual(mgr.item.floor, 4)
        self.assertIsInstance(mgr.item.floor, int)

    def test_save_attrs_emits_overlay_updated(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        received = []
        mgr.overlay_updated.connect(lambda: received.append(True))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        mgr.save_attrs({"name": "x", "floor": 1})
        self.assertEqual(received, [True])

    def test_save_attrs_without_item_is_noop(self):
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        mgr.save_attrs({"name": "x", "floor": 1})  # не должно бросать


class TestRenderCaching(TkTestCase):
    """redraw() дёргается на каждый пиксель пана/зума канваса и по
    несколько раз подряд при "Сохранить" (locked/handles меняют только
    видимость) — без кэша это означало по 2-3 лишних cv2.warpAffine на
    крупном скане плана при каждом клике, о чём и была жалоба ("долго
    думает"). Проверяем, что redraw() не пересчитывает картинку, если
    размер на экране/поворот/прозрачность не изменились."""

    def _make_item(self, canvas):
        bgra = solid_bgra(20, 10)
        return ImageOverlayItem(canvas, bgra, center=(0.0, 0.0), width_map=20.0)

    def _counting_render(self):
        return unittest.mock.patch.object(
            tk_image_overlay, "render_overlay_bgra",
            wraps=tk_image_overlay.render_overlay_bgra)

    def test_repeated_redraw_without_changes_uses_cache(self):
        canvas = make_canvas(self.root)
        item = self._make_item(canvas)
        with self._counting_render() as mocked:
            item.redraw()
            item.redraw()
            item.redraw()
            self.assertEqual(mocked.call_count, 1)

    def test_toggling_handles_does_not_rerender(self):
        canvas = make_canvas(self.root)
        item = self._make_item(canvas)
        item.redraw()
        with self._counting_render() as mocked:
            item.set_handles_visible(True)
            item.set_locked(True)  # тоже вызывает redraw()
            self.assertEqual(mocked.call_count, 0)

    def test_rotation_change_does_invalidate_cache(self):
        canvas = make_canvas(self.root)
        item = self._make_item(canvas)
        item.redraw()
        with self._counting_render() as mocked:
            item.set_rotation(45)
            self.assertEqual(mocked.call_count, 1)

    def test_opacity_change_does_invalidate_cache(self):
        canvas = make_canvas(self.root)
        item = self._make_item(canvas)
        item.redraw()
        with self._counting_render() as mocked:
            item.set_opacity(0.5)
            self.assertEqual(mocked.call_count, 1)

    def test_zoom_change_does_invalidate_cache(self):
        canvas = make_canvas(self.root)
        item = self._make_item(canvas)
        item.redraw()
        with self._counting_render() as mocked:
            canvas.meters_per_pixel *= 2  # экранный размер меняется
            item.redraw()
            self.assertEqual(mocked.call_count, 1)

    def test_save_click_flow_renders_at_most_once(self):
        """Полный сценарий из жалобы: загрузили картинку, нажали
        "Сохранить" — считаем реальные перерасчёты после загрузки."""
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            arr = np.zeros((50, 100, 3), dtype=np.uint8)
            cv2.imwrite(path, arr)
            mgr.load(path)

        with self._counting_render() as mocked:
            mgr._on_save_click()
            self.assertEqual(mocked.call_count, 0,
                              "«Сохранить» не должно пересчитывать картинку заново")


class TestStartEditing(TkTestCase):
    """Клик по картинке в левой панели -> снова можно двигать/крутить/
    масштабировать, как сразу после наложения (кнопки "Оверлей" на
    тулбаре больше нет — редактирование теперь только через список)."""

    def _load_test_image(self, mgr, tmp_path):
        arr = np.zeros((50, 100, 3), dtype=np.uint8)
        cv2.imwrite(tmp_path, arr)
        return mgr.load(tmp_path)

    def test_start_editing_unlocks_item(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        mgr._on_save_click()
        self.assertTrue(mgr.item.locked)

        mgr.start_editing()
        self.assertFalse(mgr.item.locked)

    def test_start_editing_shows_panel_again(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        mgr._on_save_click()

        with unittest.mock.patch.object(mgr.panel, "show") as mocked_show:
            mgr.start_editing()
            mocked_show.assert_called_once()

    def test_start_editing_restores_current_opacity_on_slider(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        mgr.item.set_opacity(0.4)
        mgr._on_save_click()

        mgr.start_editing()
        self.assertEqual(mgr.panel.opacity_var.get(), 40)

    def test_start_editing_without_item_is_noop(self):
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        mgr.start_editing()  # не должно бросать

    def test_unlocked_after_start_editing_allows_drag_again(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        mgr._on_save_click()
        mgr.start_editing()

        mgr.tool.activate()
        center_screen = canvas.map_to_screen(*mgr.item.center)
        event = type("E", (), {
            "x": round(center_screen[0]), "y": round(center_screen[1])})()
        mgr.tool._on_press(event)
        self.assertEqual(mgr.tool._mode, "move")


class TestDeactivateOnToolSwitch(TkTestCase):
    """Переключение на любой другой инструмент (Перемещение, Выбор...)
    должно убирать плавающую панель, а не оставлять её висеть поверх
    карты — раньше deactivate() только прятал ручки перетаскивания."""

    def _load_test_image(self, mgr, tmp_path):
        arr = np.zeros((50, 100, 3), dtype=np.uint8)
        cv2.imwrite(tmp_path, arr)
        return mgr.load(tmp_path)

    def test_switching_tool_hides_panel(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)

        with unittest.mock.patch.object(mgr.panel, "hide") as mocked_hide:
            mgr.tool.deactivate()  # эмулируем переключение на другой инструмент
            mocked_hide.assert_called_once()

    def test_switching_tool_locks_item(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        self.assertFalse(mgr.item.locked)

        mgr.tool.deactivate()
        self.assertTrue(mgr.item.locked)

    def test_switching_tool_after_start_editing_hides_panel_again(self):
        """Сценарий из жалобы: сохранили, кликнули по оверлею в списке
        (снова открылось редактирование), потом переключились на
        "Выбор" — панель должна убраться, а не остаться висеть."""
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        mgr._on_save_click()
        mgr.start_editing()

        with unittest.mock.patch.object(mgr.panel, "hide") as mocked_hide:
            mgr.tool.deactivate()
            mocked_hide.assert_called_once()
        self.assertTrue(mgr.item.locked)

    def test_deactivate_without_item_does_not_crash(self):
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        mgr.tool.deactivate()  # оверлея ещё нет — не должно бросать

    def test_deactivate_when_already_locked_skips_redundant_render(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path)
        mgr._on_save_click()  # уже заблокирован

        with unittest.mock.patch.object(
                tk_image_overlay, "render_overlay_bgra",
                wraps=tk_image_overlay.render_overlay_bgra) as mocked:
            mgr.tool.deactivate()
            self.assertEqual(mocked.call_count, 0)


class TestFloorVisibility(TkTestCase):
    """Скрытие этажа через левую панель должно прятать и оверлей."""

    def _load_test_image(self, mgr, tmp_path, floor=1):
        arr = np.zeros((50, 100, 3), dtype=np.uint8)
        cv2.imwrite(tmp_path, arr)
        mgr.load(tmp_path)
        mgr.item.floor = floor

    def test_hidden_floor_skips_drawing(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path, floor=2)

        canvas.set_hidden_floors({2})
        self.assertEqual(len(canvas.widget.find_all()), 0)

    def test_visible_floor_draws_normally(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path, floor=2)

        canvas.set_hidden_floors({1})  # другой этаж скрыт, не тот
        self.assertGreater(len(canvas.widget.find_all()), 0)

    def test_reappears_after_floor_shown_again(self):
        import tempfile, os
        canvas = make_canvas(self.root)
        mgr = ImageOverlayManager(canvas, status_cb=lambda msg: None)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            self._load_test_image(mgr, path, floor=2)

        canvas.set_hidden_floors({2})
        self.assertEqual(len(canvas.widget.find_all()), 0)
        canvas.set_hidden_floors(set())
        self.assertGreater(len(canvas.widget.find_all()), 0)


if __name__ == "__main__":
    unittest.main()
