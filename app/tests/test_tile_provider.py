"""Тесты требуют opencv-python(-headless) + numpy (тот же стек, что и
components/cadastre_recognizer) — запускать через venv, где они есть,
не через голый системный python3."""
import os
import tempfile
import threading
import unittest
import unittest.mock

import cv2
import numpy as np

from mapview.tile_provider import TileProvider, bgr_to_ppm_bytes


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


class TestGetCachedTile(unittest.TestCase):
    """get_cached_tile — единственный вызов, который tk_canvas.py делает
    из главного потока при отрисовке: он обязан никогда не трогать сеть."""

    def _write_disk_tile(self, provider, z, x, y, color=(7, 8, 9)):
        arr = np.zeros((256, 256, 3), dtype=np.uint8)
        arr[:, :] = color
        ok, buf = cv2.imencode(".png", arr)
        self.assertTrue(ok)
        path = provider._cache_path(z, x, y)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(buf.tobytes())

    def test_returns_none_without_touching_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = TileProvider(
                tmp, url_template="http://127.0.0.1:1/{z}/{x}/{y}.png")
            # Если бы он полез в сеть на несуществующий порт — завис бы
            # на таймауте; раз тест мгновенно завершается — сети не было.
            self.assertIsNone(provider.get_cached_tile(9, 1, 1))

    def test_reads_disk_cache_without_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = TileProvider(
                tmp, url_template="http://127.0.0.1:1/{z}/{x}/{y}.png")
            self._write_disk_tile(provider, 9, 1, 1)
            arr = provider.get_cached_tile(9, 1, 1)
            self.assertIsNotNone(arr)
            self.assertTrue((arr[0, 0] == [7, 8, 9]).all())

    def test_populates_memory_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = TileProvider(tmp)
            self._write_disk_tile(provider, 2, 0, 0)
            provider.get_cached_tile(2, 0, 0)
            self.assertIn((2, 0, 0), provider._mem_cache)


class TestRequestTileAsync(unittest.TestCase):
    def test_fetches_in_background_and_calls_on_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = TileProvider(tmp)
            arr = np.full((256, 256, 3), (4, 5, 6), dtype=np.uint8)
            ok, buf = cv2.imencode(".png", arr)
            self.assertTrue(ok)
            fake_bytes = buf.tobytes()

            # Ничего нет ни в памяти, ни на диске — настоящая "холодная"
            # загрузка. _download подменяем, чтобы не зависеть от сети.
            self.assertIsNone(provider.get_cached_tile(3, 1, 1))

            done = threading.Event()
            with unittest.mock.patch.object(
                    provider, "_download", return_value=fake_bytes):
                provider.request_tile_async(3, 1, 1, on_ready=done.set)
                self.assertTrue(done.wait(timeout=5), "on_ready не вызван вовремя")

            cached = provider.get_cached_tile(3, 1, 1)
            self.assertIsNotNone(cached)
            self.assertTrue((cached[0, 0] == [4, 5, 6]).all())
            self.assertTrue(os.path.exists(provider._cache_path(3, 1, 1)),
                            "успешно скачанный тайл должен осесть на диске")

    def test_duplicate_requests_do_not_spawn_second_thread(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = TileProvider(
                tmp, url_template="http://127.0.0.1:1/{z}/{x}/{y}.png")
            calls = []
            provider.request_tile_async(4, 2, 2, on_ready=lambda: calls.append(1))
            self.assertIn((4, 2, 2), provider._pending)
            provider.request_tile_async(4, 2, 2, on_ready=lambda: calls.append(2))
            # Второй вызов не должен ничего запускать повторно, пока
            # первый ещё не завершился (иначе — двойная сетевая нагрузка).
            self.assertEqual(len(calls), 0)

    def test_missing_tile_calls_on_ready_without_caching(self):
        with tempfile.TemporaryDirectory() as tmp:
            provider = TileProvider(
                tmp, url_template="http://127.0.0.1:1/{z}/{x}/{y}.png")
            done = threading.Event()
            provider.request_tile_async(5, 3, 3, on_ready=done.set)
            self.assertTrue(done.wait(timeout=5))
            self.assertIsNone(provider.get_cached_tile(5, 3, 3))
            self.assertNotIn((5, 3, 3), provider._pending)


if __name__ == "__main__":
    unittest.main()
