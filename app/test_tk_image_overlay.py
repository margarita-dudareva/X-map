"""Требует cv2/numpy (+ tkinter для части тестов bgra_to_photoimage) —
запускать через venv, где они есть, как и test_tile_provider.py.
"""
import math
import unittest

import cv2
import numpy as np

from tk_image_overlay import (
    rotated_bbox_size, render_overlay_bgra, bgra_to_photoimage,
)
from overlay_geometry import rotate_point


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


if __name__ == "__main__":
    unittest.main()
