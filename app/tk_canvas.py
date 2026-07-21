"""Карта на tkinter.Canvas: замена QgsMapCanvas.

Пан (drag левой кнопкой), зум (колесо мыши, к курсору), подложка OSM
(тайлы через TileProvider), отрисовка векторных фич из feature_store
(точки/линии/полигоны + подписи — упрощённая версия PAL: подпись у первой
точки геометрии, без обхода коллизий).
"""
import tkinter

from tile_math import zoom_for_scale, native_mupp, tile_origin, visible_tiles, TILE_SIZE
from tile_provider import TileProvider, bgr_to_ppm_bytes

DEFAULT_POINT_COLOR = "#185FA5"
DEFAULT_LINE_COLOR = "#1D9E75"
DEFAULT_POLYGON_COLOR = "#185FA5"
LABEL_COLOR = "#0C447C"


class MapCanvas:
    """Состояние вида (центр в EPSG:3857, метров/пиксель) + рендер."""

    def __init__(self, parent, tile_cache_dir: str = None,
                 width: int = 900, height: int = 700):
        self.widget = tkinter.Canvas(
            parent, width=width, height=height,
            bg="white", highlightthickness=0)

        self.center = (0.0, 0.0)
        self.meters_per_pixel = native_mupp(15)
        self._features = {"Point": [], "Line": [], "Polygon": []}
        self._hidden_floors = set()
        self._tile_images = []  # держим ссылки, иначе Tk соберёт PhotoImage
        self._drag_start = None
        self._drag_start_center = None

        # winfo_width()/winfo_height() отдают реальный размер только после
        # того, как окно замаплено оконным менеджером — до первого показа
        # (и в безголовых средах без него) они вернут 1x1. Поэтому размер
        # держим сами и обновляем по <Configure>, а не спрашиваем Tk каждый раз.
        self._width = width
        self._height = height
        self._redraw_callbacks = []

        self.tiles = TileProvider(tile_cache_dir) if tile_cache_dir else None

        # Пан по левой кнопке НЕ биндится здесь напрямую — этой же кнопкой
        # пользуются инструменты рисования/выбора (tk_tools.py), поэтому
        # пан оформлен как отдельный переключаемый PanTool (как и в
        # исходном приложении QgsMapToolPan — не "всегда включено", а
        # выбирается на тулбаре). Колесо мыши — общий для всех
        # инструментов зум, конфликтов с другими биндами нет.
        self.widget.bind("<MouseWheel>", self._on_wheel_windows_mac)
        self.widget.bind("<Button-4>", lambda e: self.zoom_at(e.x, e.y, 1 / 1.2))
        self.widget.bind("<Button-5>", lambda e: self.zoom_at(e.x, e.y, 1.2))
        self.widget.bind("<Configure>", self._on_configure)

    def _on_configure(self, event):
        self._width, self._height = event.width, event.height
        self.redraw()

    # ─── координаты ──────────────────────────────────────────────────────

    def map_to_screen(self, x: float, y: float):
        px = self._width / 2 + (x - self.center[0]) / self.meters_per_pixel
        py = self._height / 2 - (y - self.center[1]) / self.meters_per_pixel
        return px, py

    def screen_to_map(self, px: float, py: float):
        x = self.center[0] + (px - self._width / 2) * self.meters_per_pixel
        y = self.center[1] - (py - self._height / 2) * self.meters_per_pixel
        return x, y

    def set_view(self, center_x: float, center_y: float,
                 meters_per_pixel: float = None):
        self.center = (center_x, center_y)
        if meters_per_pixel is not None:
            self.meters_per_pixel = meters_per_pixel
        self.redraw()

    # ─── зум ─────────────────────────────────────────────────────────────

    def zoom_in(self, factor: float = 1.2):
        self.zoom_at(self._width / 2, self._height / 2, 1 / factor)

    def zoom_out(self, factor: float = 1.2):
        self.zoom_at(self._width / 2, self._height / 2, factor)

    def zoom_at(self, px: float, py: float, factor: float):
        """Зумирует так, чтобы точка под экранными (px, py) осталась на
        месте — привычное поведение зума колесом к курсору."""
        mx, my = self.screen_to_map(px, py)
        self.meters_per_pixel *= factor
        self.center = (
            mx - (px - self._width / 2) * self.meters_per_pixel,
            my + (py - self._height / 2) * self.meters_per_pixel,
        )
        self.redraw()

    def _on_wheel_windows_mac(self, event):
        factor = (1 / 1.2) if event.delta > 0 else 1.2
        self.zoom_at(event.x, event.y, factor)

    # ─── пан (вызывается из tk_tools.PanTool, когда он активен) ──────────

    def pan_start(self, event):
        self._drag_start = (event.x, event.y)
        self._drag_start_center = self.center

    def pan_move(self, event):
        if self._drag_start is None:
            return
        dx = event.x - self._drag_start[0]
        dy = event.y - self._drag_start[1]
        cx, cy = self._drag_start_center
        self.center = (cx - dx * self.meters_per_pixel,
                       cy + dy * self.meters_per_pixel)
        self.redraw()

    def pan_end(self, event):
        self._drag_start = None

    # ─── данные ──────────────────────────────────────────────────────────

    def set_features(self, features_by_type: dict):
        """features_by_type: {"Point"/"Line"/"Polygon": [feature, ...]},
        feature = {"geometry": ..., "attrs": {...}} (формат feature_store)."""
        self._features = features_by_type
        self.redraw()

    def set_hidden_floors(self, floors: set):
        self._hidden_floors = set(floors)
        self.redraw()

    def get_hidden_floors(self) -> set:
        return set(self._hidden_floors)

    @property
    def width(self) -> int:
        return self._width

    @property
    def height(self) -> int:
        return self._height

    # ─── рендер ──────────────────────────────────────────────────────────

    def add_redraw_callback(self, callback):
        """Регистрирует callback, вызываемый в конце каждого redraw() —
        точка расширения для того, что рисуется поверх карты и должно
        оставаться на месте при пане/зуме (например, оверлей-изображение)."""
        self._redraw_callbacks.append(callback)

    def redraw(self):
        self.widget.delete("all")
        self._tile_images = []
        if self.tiles is not None:
            self._draw_basemap()
        self._draw_features()
        for callback in self._redraw_callbacks:
            callback()

    def _visible(self, attrs: dict) -> bool:
        return attrs.get("floor", 1) not in self._hidden_floors

    def _draw_basemap(self):
        w, h = self._width, self._height
        if w <= 1 or h <= 1:
            return
        z = zoom_for_scale(self.meters_per_pixel)
        native = native_mupp(z)
        screen_tile_size = TILE_SIZE * native / self.meters_per_pixel

        for tx, ty, tz in visible_tiles(
                self.center[0], self.center[1], self.meters_per_pixel,
                w, h, z):
            arr = self.tiles.get_tile(tz, tx, ty)
            if arr is None:
                continue
            ox, oy = tile_origin(tx, ty, tz)
            px, py = self.map_to_screen(ox, oy)
            resized = _resize_nearest(arr, round(screen_tile_size),
                                       round(screen_tile_size))
            photo = tkinter.PhotoImage(
                data=bgr_to_ppm_bytes(resized), format="PPM")
            self._tile_images.append(photo)
            self.widget.create_image(px, py, image=photo, anchor="nw")

    def _draw_features(self):
        for f in self._features.get("Polygon", []):
            if not self._visible(f["attrs"]):
                continue
            pts = [self.map_to_screen(x, y) for x, y in f["geometry"]]
            flat = [c for p in pts for c in p]
            color = f["attrs"].get("color") or DEFAULT_POLYGON_COLOR
            width = max(0.5, float(f["attrs"].get("stroke_width", 1.5) or 1.5))
            self.widget.create_polygon(
                *flat, outline=color, fill=color, stipple="gray25", width=width)
            self._draw_label(f, f["geometry"][0])

        for f in self._features.get("Line", []):
            if not self._visible(f["attrs"]):
                continue
            pts = [self.map_to_screen(x, y) for x, y in f["geometry"]]
            flat = [c for p in pts for c in p]
            color = f["attrs"].get("color") or DEFAULT_LINE_COLOR
            width = max(0.5, float(f["attrs"].get("stroke_width", 1.5) or 1.5))
            self.widget.create_line(*flat, fill=color, width=width)
            mid = f["geometry"][len(f["geometry"]) // 2]
            self._draw_label(f, mid)

        for f in self._features.get("Point", []):
            if not self._visible(f["attrs"]):
                continue
            x, y = f["geometry"]
            px, py = self.map_to_screen(x, y)
            r = 4
            color = f["attrs"].get("color") or DEFAULT_POINT_COLOR
            self.widget.create_oval(
                px - r, py - r, px + r, py + r, fill=color, outline="white")
            self._draw_label(f, (x, y))

    def _draw_label(self, feature: dict, anchor_point):
        obj_id = feature["attrs"].get("id", "")
        if not obj_id:
            return
        px, py = self.map_to_screen(*anchor_point)
        self.widget.create_text(
            px + 8, py - 8, text=str(obj_id), anchor="w",
            fill=LABEL_COLOR, font=("Arial", 8))


def _resize_nearest(arr, new_w: int, new_h: int):
    """Подгоняет 256x256 тайл под текущий масштаб холста (между целыми
    уровнями зума). cv2 импортируется здесь, а не в модуле верхнего
    уровня — tk_canvas.py используется и там, где отрисовка идёт без
    подложки (self.tiles is None) и cv2 не нужен."""
    import cv2
    if new_w <= 0 or new_h <= 0:
        return arr
    if (new_w, new_h) == (arr.shape[1], arr.shape[0]):
        return arr
    return cv2.resize(arr, (new_w, new_h), interpolation=cv2.INTER_NEAREST)
