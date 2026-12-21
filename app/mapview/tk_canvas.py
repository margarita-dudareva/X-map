"""Карта на tkinter.Canvas: замена QgsMapCanvas.

Пан (drag левой кнопкой), зум (колесо мыши, к курсору), подложка OSM
(тайлы через TileProvider), отрисовка векторных фич из feature_store
(точки/линии/полигоны + подписи — упрощённая версия PAL: подпись у первой
точки геометрии, без обхода коллизий).
"""
import tkinter

from core.events import Signal
from .tile_math import zoom_for_scale, native_mupp, tile_origin, visible_tiles, TILE_SIZE
from .tile_provider import TileProvider, bgr_to_ppm_bytes

DEFAULT_POINT_COLOR = "#185FA5"
DEFAULT_LINE_COLOR = "#1D9E75"
DEFAULT_POLYGON_COLOR = "#185FA5"
DEFAULT_RELATION_COLOR = "#D68910"
LABEL_COLOR = "#0C447C"
POINT_HOVER_COLOR = "#FFD400"
SELECTION_COLOR = "#2ECC71"
SELECTION_WIDTH = 3

# Дальше последнего тайлового уровня (z=19, см. zoom_for_scale) новых
# тайлов не появляется — meters_per_pixel без ограничения снизу продолжает
# уменьшаться, а screen_tile_size в _draw_basemap растёт без остановки:
# cv2.resize пытается растянуть тайл 256x256 до тысяч пикселей, и на
# каждый скролл это подвисание/зависание. Ограничиваем зум небольшим
# запасом (4x) сверх нативного разрешения последнего уровня.
MIN_METERS_PER_PIXEL = native_mupp(19) / 4

# Шаг зума на одно событие колеса/тачпада. Было 1.2 (20% за щелчок) —
# ощущалось как рывок; теперь мельче, зум колесом/скроллом идёт
# заметно плавнее. Кнопки +/- на тулбаре (ZoomClickTool) — отдельный,
# осознанный клик, их шаг не трогаем.
WHEEL_ZOOM_FACTOR = 1.08
TOUCHPAD_ZOOM_SENSITIVITY = 0.004
TOUCHPAD_ZOOM_CLAMP = (0.9, 1.1)


def decode_touchpad_delta(raw: int):
    """Распаковывает поле delta (keycode) события <TouchpadScroll> (TIP 684,
    Tk 9): dx в старших 16 битах, dy — в младших, оба знаковые."""
    raw &= 0xFFFFFFFF
    dx, dy = raw >> 16, raw & 0xFFFF
    if dx >= 0x8000:
        dx -= 0x10000
    if dy >= 0x8000:
        dy -= 0x10000
    return dx, dy


class MapCanvas:
    """Состояние вида (центр в EPSG:3857, метров/пиксель) + рендер."""

    def __init__(self, parent, tile_cache_dir: str = None,
                 width: int = 900, height: int = 700):
        self.widget = tkinter.Canvas(
            parent, width=width, height=height,
            bg="white", highlightthickness=0)

        self.center = (0.0, 0.0)
        self.meters_per_pixel = native_mupp(15)
        self.feature_double_clicked = Signal()  # geom_type, obj_id
        self._features = {"Point": [], "Line": [], "Polygon": [], "Relation": []}
        # Заливка полигонов. stipple на macOS не поддерживается — заливка
        # получается сплошной и закрывает всё под собой; редактору плана,
        # где под объектами лежит подложка, нужен только контур.
        self.polygon_fill = True
        self.show_labels = True  # подписи id у объектов
        self._hidden_floors = set()
        self._selected_ids = set()  # {(geom_type, obj_id), ...} — подсветка выделения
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
        self._tile_poll_scheduled = False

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
        # Tk 9 завёл отдельное событие для скролла двумя пальцами по
        # тачпаду на macOS/Windows — <MouseWheel> с этого момента шлют
        # только настоящие колёсики мышей (см. TIP 684). dx/dy упакованы
        # в поле keycode (%D у tkinter приходит в event.delta) как два
        # знаковых 16-битных числа: dx в старших 16 битах, dy — в младших.
        self.widget.bind("<TouchpadScroll>", self._on_touchpad_scroll)
        self.widget.bind("<Configure>", self._on_configure)
        # На macOS Tk доставляет <MouseWheel>/<TouchpadScroll> виджету,
        # у которого клавиатурный фокус, а не тому, что под курсором (в
        # отличие от Windows/Linux) — без явного focus_set() колесо/тачпад
        # над канвасом вообще не долетает ни до какого обработчика.
        self.widget.bind("<Enter>", lambda e: self.widget.focus_set())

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
        self.meters_per_pixel = max(
            MIN_METERS_PER_PIXEL, self.meters_per_pixel * factor)
        self.center = (
            mx - (px - self._width / 2) * self.meters_per_pixel,
            my + (py - self._height / 2) * self.meters_per_pixel,
        )
        self.redraw()

    def _on_wheel_windows_mac(self, event):
        factor = (1 / WHEEL_ZOOM_FACTOR) if event.delta > 0 else WHEEL_ZOOM_FACTOR
        self.zoom_at(event.x, event.y, factor)

    def _on_touchpad_scroll(self, event):
        _dx, dy = decode_touchpad_delta(event.delta)
        if dy == 0:
            return
        lo, hi = TOUCHPAD_ZOOM_CLAMP
        factor = max(lo, min(hi, 1.0 - dy * TOUCHPAD_ZOOM_SENSITIVITY))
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

    def set_selection(self, items):
        """items: [(geom_type, obj_id), ...] — какие объекты подсвечивать
        как выделенные (MultiSelectTool и одиночный SelectTool)."""
        self._selected_ids = set(items)
        self.redraw()

    def _is_selected(self, geom_type: str, obj_id: str) -> bool:
        return (geom_type, obj_id) in self._selected_ids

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
            arr = self.tiles.get_cached_tile(tz, tx, ty)
            if arr is None:
                # Тайла нет ни в памяти, ни на диске — качаем в фоне, не
                # блокируя интерфейс; опрашиваем готовность сами (см.
                # _schedule_tile_poll) — фоновый поток НЕ дёргает Tk
                # напрямую (на macOS system Tk 8.5 это кидает
                # "RuntimeError: main thread is not in main loop" и вешает
                # приложение).
                self.tiles.request_tile_async(tz, tx, ty)
                self._schedule_tile_poll()
                continue
            ox, oy = tile_origin(tx, ty, tz)
            px, py = self.map_to_screen(ox, oy)
            resized = _resize_nearest(arr, round(screen_tile_size),
                                       round(screen_tile_size))
            photo = tkinter.PhotoImage(
                data=bgr_to_ppm_bytes(resized), format="PPM")
            self._tile_images.append(photo)
            self.widget.create_image(px, py, image=photo, anchor="nw")

    def _schedule_tile_poll(self):
        if self._tile_poll_scheduled:
            return
        self._tile_poll_scheduled = True
        self.widget.after(200, self._poll_pending_tiles)

    def _poll_pending_tiles(self):
        # Мы уже в главном потоке (после() сам себя планирует и
        # выполняется в цикле событий Tk) — здесь трогать Tk безопасно.
        self._tile_poll_scheduled = False
        if self.tiles is not None and self.tiles.has_pending():
            self._tile_poll_scheduled = True
            self.widget.after(200, self._poll_pending_tiles)
        else:
            self.redraw()

    def _draw_features(self):
        for f in self._features.get("Polygon", []):
            if not self._visible(f["attrs"]):
                continue
            pts = [self.map_to_screen(x, y) for x, y in f["geometry"]]
            flat = [c for p in pts for c in p]
            color = f["attrs"].get("color") or DEFAULT_POLYGON_COLOR
            width = max(0.5, float(f["attrs"].get("stroke_width", 1.5) or 1.5))
            if self.polygon_fill:
                item = self.widget.create_polygon(
                    *flat, outline=color, fill=color, stipple="gray25",
                    width=width)
            else:
                item = self.widget.create_polygon(
                    *flat, outline=color, fill="", width=width)
            self._bind_double_click(item, "Polygon", f["attrs"].get("id", ""))
            if self._is_selected("Polygon", f["attrs"].get("id", "")):
                self.widget.create_polygon(
                    *flat, outline=SELECTION_COLOR, fill="",
                    width=SELECTION_WIDTH, dash=(6, 3))
            self._draw_label(f, f["geometry"][0])

        for f in self._features.get("Line", []):
            if not self._visible(f["attrs"]):
                continue
            pts = [self.map_to_screen(x, y) for x, y in f["geometry"]]
            flat = [c for p in pts for c in p]
            color = f["attrs"].get("color") or DEFAULT_LINE_COLOR
            width = max(0.5, float(f["attrs"].get("stroke_width", 1.5) or 1.5))
            item = self.widget.create_line(*flat, fill=color, width=width)
            self._bind_double_click(item, "Line", f["attrs"].get("id", ""))
            if self._is_selected("Line", f["attrs"].get("id", "")):
                self.widget.create_line(*flat, fill=SELECTION_COLOR,
                                         width=SELECTION_WIDTH, dash=(6, 3))
            mid = f["geometry"][len(f["geometry"]) // 2]
            self._draw_label(f, mid)

        for f in self._features.get("Relation", []):
            if not self._visible(f["attrs"]):
                continue
            pts = [self.map_to_screen(x, y) for x, y in f["geometry"]]
            flat = [c for p in pts for c in p]
            color = f["attrs"].get("color") or DEFAULT_RELATION_COLOR
            width = max(0.5, float(f["attrs"].get("stroke_width", 1.5) or 1.5))
            item = self.widget.create_line(*flat, fill=color, width=width)
            self._bind_double_click(item, "Relation", f["attrs"].get("id", ""))
            if self._is_selected("Relation", f["attrs"].get("id", "")):
                self.widget.create_line(*flat, fill=SELECTION_COLOR,
                                         width=SELECTION_WIDTH, dash=(6, 3))
            mid = f["geometry"][len(f["geometry"]) // 2]
            self._draw_label(f, mid)

        for f in self._features.get("Point", []):
            if not self._visible(f["attrs"]):
                continue
            x, y = f["geometry"]
            px, py = self.map_to_screen(x, y)
            r = 4
            color = f["attrs"].get("color") or DEFAULT_POINT_COLOR
            selected = self._is_selected("Point", f["attrs"].get("id", ""))
            rest_outline = SELECTION_COLOR if selected else "white"
            rest_width = SELECTION_WIDTH if selected else 1
            item = self.widget.create_oval(
                px - r, py - r, px + r, py + r,
                fill=color, outline=rest_outline, width=rest_width)
            self._bind_point_hover(item, px, py, r, rest_outline, rest_width)
            self._bind_double_click(item, "Point", f["attrs"].get("id", ""))
            self._draw_label(f, (x, y))

    def _bind_double_click(self, item, geom_type: str, obj_id: str):
        """Двойной клик по фиче — открыть панель атрибутов, независимо от
        того, какой инструмент сейчас активен (tag_bind на самом элементе,
        а не <Double-Button-1> на виджете — иначе конфликтовало бы с
        LineTool/PolygonTool, которые тем же двойным кликом завершают
        рисование, см. _MultiPointTool.activate)."""
        self.widget.tag_bind(
            item, "<Double-Button-1>",
            lambda e: self.feature_double_clicked.emit(geom_type, obj_id))

    def _bind_point_hover(self, item, px: float, py: float, r: int,
                           rest_outline: str = "white", rest_width: int = 1):
        """Подсветка точки под курсором — через tag_bind на самом
        canvas-элементе, а не через <Motion> на виджете: Motion уже занят
        активным инструментом (tools.Tool._bind перезаписывает биндинг на
        widget при переключении), а tag_bind на <Enter>/<Leave> Tk
        диспетчеризует независимо от них, для любого активного
        инструмента. rest_outline/rest_width — вид точки, когда курсор
        НЕ наведён (обычно белая обводка 1px, но для выделенной точки —
        подсветка выделения, чтобы Leave не затирал её белым)."""
        hover_r = r + 3

        def on_enter(event):
            self.widget.coords(item, px - hover_r, py - hover_r,
                                px + hover_r, py + hover_r)
            self.widget.itemconfig(item, outline=POINT_HOVER_COLOR, width=2)

        def on_leave(event):
            self.widget.coords(item, px - r, py - r, px + r, py + r)
            self.widget.itemconfig(item, outline=rest_outline, width=rest_width)

        self.widget.tag_bind(item, "<Enter>", on_enter)
        self.widget.tag_bind(item, "<Leave>", on_leave)

    def _draw_label(self, feature: dict, anchor_point):
        if not self.show_labels:
            return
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
