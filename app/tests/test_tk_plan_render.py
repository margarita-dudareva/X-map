import tkinter
import unittest

import numpy as np

from mapview.tk_canvas import MapCanvas
from ui.tk_plan_render import PlanBackdrop, hex_to_bgr


class TestHex(unittest.TestCase):
    def test_parse_and_fallback(self):
        self.assertEqual(hex_to_bgr("#FF8000"), (0, 128, 255))
        self.assertEqual(hex_to_bgr("red"), hex_to_bgr("#185FA5"))
        self.assertEqual(hex_to_bgr("#GG0000"), hex_to_bgr("#185FA5"))
        self.assertEqual(hex_to_bgr(None), hex_to_bgr("#185FA5"))


class TestFill(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.canvas = MapCanvas(self.root, tile_cache_dir=None, width=300, height=200)
        self.canvas.set_view(50, 50, meters_per_pixel=1.0)
        self.bd = PlanBackdrop(self.canvas)
        self.canvas.add_redraw_callback(self.bd.redraw)
        self.square = [(20.0, 20.0), (80.0, 20.0), (80.0, 80.0), (20.0, 80.0)]

    def pixel(self, x_map, y_map):
        sx, sy = self.canvas.map_to_screen(x_map, y_map)
        r, g, b = self.bd._photo.get(int(sx), int(sy))
        return r, g, b

    def test_nothing_drawn_without_fills_or_image(self):
        self.bd.fill_provider = lambda: [(self.square, "#FF0000")]
        self.bd.set_fill_opacity(0.0)
        self.assertIsNone(self.bd._item)

    def test_fill_is_blended_with_opacity(self):
        self.bd.fill_provider = lambda: [(self.square, "#FF0000")]
        self.bd.set_fill_opacity(0.5)
        self.assertIsNotNone(self.bd._item)
        r, g, b = self.pixel(50, 50)
        self.assertEqual(r, 255)
        self.assertTrue(120 <= g <= 135 and 120 <= b <= 135, (r, g, b))
        self.assertEqual(self.pixel(5, 5), (255, 255, 255))  # вне полигона — фон

    def test_overlap_not_darker(self):
        other = [(40.0, 40.0), (100.0, 40.0), (100.0, 100.0), (40.0, 100.0)]
        self.bd.fill_provider = lambda: [(self.square, "#0000FF"), (other, "#0000FF")]
        self.bd.set_fill_opacity(0.4)
        single = self.pixel(30, 30)       # только первый
        overlap = self.pixel(60, 60)      # оба
        self.assertEqual(single, overlap)

    def test_fill_over_image_keeps_image_visible(self):
        img = np.zeros((100, 100, 4), np.uint8)
        img[:, :, 3] = 255                 # чёрная картинка
        self.bd.set_image(img)
        self.bd.opacity = 1.0
        inside = [(20.0, -20.0), (80.0, -20.0), (80.0, -80.0), (20.0, -80.0)]
        self.canvas.set_view(50, -50, meters_per_pixel=1.0)
        self.bd.fill_provider = lambda: [(inside, "#FFFFFF")]
        self.bd.set_fill_opacity(0.25)
        r, g, b = self.pixel(50, -50)  # внутри и картинки, и полигона
        self.assertTrue(40 <= r <= 70, (r, g, b))  # ~25% белого поверх чёрного

    def test_huge_coordinates_do_not_crash(self):
        far = [(1e9, 1e9), (1e9 + 5, 1e9), (1e9, 1e9 + 5)]
        self.bd.fill_provider = lambda: [(far, "#FF0000"), (self.square, "#00FF00")]
        self.bd.set_fill_opacity(0.5)
        self.assertIsNotNone(self.bd._item)


if __name__ == "__main__":
    unittest.main()
