"""Загрузка тайлов OSM: сеть + дисковый кэш + декодирование через cv2.

Замена QgsRasterLayer("type=xyz&url=...&cache=..."). Тайл возвращается как
numpy-массив BGR (формат cv2 по умолчанию) — конвертация в
tkinter.PhotoImage происходит отдельно, в tk_canvas.py.
"""
import os
import threading
import urllib.error
import urllib.request

import cv2
import numpy as np

URL_TEMPLATE = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = "X-map/1.0 (indoor mapping tool)"


class TileProvider:
    def __init__(self, cache_dir: str, url_template: str = URL_TEMPLATE):
        self.cache_dir = cache_dir
        self.url_template = url_template
        os.makedirs(cache_dir, exist_ok=True)
        self._mem_cache = {}
        self._pending = set()  # (z,x,y) уже качается в фоновом потоке

    def get_cached_tile(self, z: int, x: int, y: int):
        """Как get_tile(), но НИКОГДА не обращается к сети — только память
        и диск. Не блокирует вызывающий поток (используется из UI-потока
        в tk_canvas.py, где сетевой запрос заморозил бы окно на секунды)."""
        key = (z, x, y)
        if key in self._mem_cache:
            return self._mem_cache[key]
        data = self._read_cache(z, x, y)
        if data is None:
            return None
        arr = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if arr is None:
            return None
        self._mem_cache[key] = arr
        return arr

    def request_tile_async(self, z: int, x: int, y: int, on_ready=None):
        """Качает тайл (если его ещё нет ни в памяти, ни на диске) в
        фоновом потоке и кладёт в память.

        on_ready, если задан, вызывается из ФОНОВОГО потока по завершении —
        внутри него нельзя трогать Tk/tkinter напрямую (виджеты, after(),
        что угодно с self.tk): Tcl/Tk в этой сборке (system Tk 8.5 на
        macOS) кидает `RuntimeError: main thread is not in main loop` при
        обращении не из главного потока — проверено эмпирически, именно
        это роняло фоновые потоки и оставляло приложение в подвешенном
        состоянии (серый экран). on_ready годится только для безопасных
        чисто-питоновских действий (обновить счётчик, threading.Event и
        т.п.) — для перерисовки канваса используйте опрос из главного
        потока через tile_provider.has_pending()/widget.after(), как это
        делает tk_canvas.MapCanvas.
        """
        key = (z, x, y)
        if key in self._mem_cache or key in self._pending:
            return
        self._pending.add(key)

        def worker():
            try:
                data = self._read_cache(z, x, y)
                if data is None:
                    data = self._download(z, x, y)
                    if data is None:
                        return
                    self._write_cache(z, x, y, data)
                arr = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
                if arr is not None:
                    self._mem_cache[key] = arr
            finally:
                self._pending.discard(key)
                if on_ready is not None:
                    on_ready()

        threading.Thread(target=worker, daemon=True).start()

    def has_pending(self) -> bool:
        return bool(self._pending)

    def get_tile(self, z: int, x: int, y: int):
        """Возвращает numpy-массив BGR (H, W, 3) или None, если тайл
        недоступен (нет сети и нет в кэше)."""
        key = (z, x, y)
        if key in self._mem_cache:
            return self._mem_cache[key]

        data = self._read_cache(z, x, y)
        if data is None:
            data = self._download(z, x, y)
            if data is not None:
                self._write_cache(z, x, y, data)
        if data is None:
            return None

        arr = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
        if arr is None:
            return None
        self._mem_cache[key] = arr
        return arr

    def _cache_path(self, z: int, x: int, y: int) -> str:
        return os.path.join(self.cache_dir, str(z), str(x), f"{y}.png")

    def _read_cache(self, z: int, x: int, y: int):
        path = self._cache_path(z, x, y)
        if not os.path.exists(path):
            return None
        with open(path, "rb") as f:
            return f.read()

    def _write_cache(self, z: int, x: int, y: int, data: bytes):
        path = self._cache_path(z, x, y)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)

    def _download(self, z: int, x: int, y: int, timeout: float = 5.0):
        url = self.url_template.format(z=z, x=x, y=y)
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, OSError, TimeoutError):
            return None


def bgr_to_ppm_bytes(arr) -> bytes:
    """numpy BGR (H, W, 3) -> байты PPM (P6), которые tkinter.PhotoImage
    понимает нативно через PhotoImage(data=..., format='PPM') — без Pillow
    и без зависимости от того, собран ли Tk с поддержкой PNG."""
    h, w = arr.shape[:2]
    rgb = np.ascontiguousarray(arr[:, :, 2::-1])  # BGR -> RGB
    header = f"P6 {w} {h} 255\n".encode("ascii")
    return header + rgb.tobytes()
