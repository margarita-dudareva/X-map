"""Тесты требуют opencv-python(-headless) + numpy (тот же стек, что и
components/cadastre_recognizer) — запускать через venv, где они есть,
не через голый системный python3."""
import os
import tempfile
import unittest

import cv2
import numpy as np

from tile_provider import TileProvider, bgr_to_ppm_bytes


class TestBgrToPpm(unittest.TestCase):
    def test_ppm_header(self):
        arr = np.zeros((2, 3, 3), dtype=np.uint8)
        data = bgr_to_ppm_bytes(arr)
        self.assertTrue(data.startswith(b"P6 3 2 255\n"))

    def test_channel_order_swapped_to_rgb(self):
        # Один пиксель: BGR = (255, 0, 0) -> синий по cv2 -> должен
        # стать RGB = (0, 0, 255) в PPM.
        arr = np.array([[[255, 0, 0]]], dtype=np.uint8)
        data = bgr_to_ppm_bytes(arr)
        header, _, payload = data.partition(b"\n")
        self.assertEqual(payload, bytes([0, 0, 255]))

    def test_tkinter_can_decode_ppm_bytes(self):
        try:
            import tkinter
        except ImportError:
            self.skipTest("tkinter недоступен в этом интерпретаторе")
        try:
            root = tkinter.Tk()
        except tkinter.TclError:
            self.skipTest("нет дисплея для Tk")
        root.withdraw()
        try:
            arr = np.zeros((4, 4, 3), dtype=np.uint8)
            arr[:, :] = (255, 0, 0)  # BGR: B=255 -> синий фон
            arr[0, 0] = (0, 255, 0)  # BGR: G=255 -> зелёный пиксель в углу
            img = tkinter.PhotoImage(data=bgr_to_ppm_bytes(arr), format="PPM")
            self.assertEqual(img.width(), 4)
            self.assertEqual(img.height(), 4)
            # Tk 8.5 возвращает "R G B" строкой, Tk 8.6+ — кортеж; приводим
            # к кортежу int'ов, чтобы сравнение не зависело от версии.
            def as_rgb(value):
                if isinstance(value, tuple):
                    return tuple(int(v) for v in value)
                return tuple(int(v) for v in value.split())

            self.assertEqual(as_rgb(img.get(1, 1)), (0, 0, 255))  # фон -> RGB синий
            self.assertEqual(as_rgb(img.get(0, 0)), (0, 255, 0))  # угол -> RGB зелёный
        finally:
            root.destroy()


class TestTileProviderCache(unittest.TestCase):
    def _fake_png_bytes(self, color_bgr=(10, 20, 30)):
        arr = np.zeros((256, 256, 3), dtype=np.uint8)
        arr[:, :] = color_bgr
        ok, buf = cv2.imencode(".png", arr)
        self.assertTrue(ok)
        return buf.tobytes()

    def test_reads_from_disk_cache_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = TileProvider(tmp)
            path = provider._cache_path(15, 100, 200)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(self._fake_png_bytes((1, 2, 3)))

            arr = provider.get_tile(15, 100, 200)
            self.assertIsNotNone(arr)
            self.assertEqual(arr.shape, (256, 256, 3))
            self.assertTrue((arr[0, 0] == [1, 2, 3]).all())

    def test_memory_cache_returns_same_array_without_rereading(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = TileProvider(tmp)
            path = provider._cache_path(1, 0, 0)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(self._fake_png_bytes())

            first = provider.get_tile(1, 0, 0)
            os.remove(path)  # если полезет на диск второй раз - упадёт
            second = provider.get_tile(1, 0, 0)
            self.assertIs(first, second)

    def test_missing_tile_and_no_network_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = TileProvider(
                tmp, url_template="http://127.0.0.1:1/{z}/{x}/{y}.png")
            self.assertIsNone(provider.get_tile(5, 1, 1))


if __name__ == "__main__":
    unittest.main()
