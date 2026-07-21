"""Инструменты рисования/редактирования на Tkinter-событиях канваса —
замена QgsMapTool/QgsRubberBand. Координаты клика переводятся в карту
через canvas.screen_to_map(); превью рисуется временными canvas-item'ами,
которые удаляются при следующем шаге/деактивации.

Только один инструмент активен одновременно (как и раньше — переключение
через тулбар), поэтому unbind(sequence) без funcid безопасен: сначала
деактивируется старый инструмент (снимает свои bind), потом активируется
новый.
"""
from core.events import Signal
from core.geometry import (
    point_in_radius, line_intersects_rect, polygon_intersects_rect,
    nearest_vertex_index, move_vertex,
)

HIT_RADIUS_PX = 15
FIXED_COLOR = "#185FA5"
VERTEX_MARKER_COLOR = "#E24B4A"


def find_feature_at(store, point, radius: float):
    """Ищет фичу под точкой (радиус в единицах карты). Возвращает
    (geom_type, feature) или (None, None). Порядок — точки, линии,
    полигоны, как в исходном приложении."""
    for feature in store.get_all("Point"):
        if point_in_radius(feature["geometry"], point, radius):
            return "Point", feature

    rect = (point[0] - radius, point[1] - radius,
            point[0] + radius, point[1] + radius)
    for feature in store.get_all("Line"):
        if line_intersects_rect(feature["geometry"], rect):
            return "Line", feature
    for feature in store.get_all("Polygon"):
        if polygon_intersects_rect(feature["geometry"], rect):
            return "Polygon", feature
    return None, None


class Tool:
    """Общий предок: подписка/отписка обработчиков на canvas.widget."""

    def __init__(self, canvas):
        self.canvas = canvas
        self._sequences = []

    def _bind(self, sequence, handler):
        self.canvas.widget.bind(sequence, handler)
        self._sequences.append(sequence)

    def activate(self):
        pass

    def deactivate(self):
        for sequence in self._sequences:
            self.canvas.widget.unbind(sequence)
        self._sequences = []


class PanTool(Tool):
    """Перемещение карты драгом ЛКМ (аналог QgsMapToolPan) — оформлено как
    переключаемый инструмент, а не биндинг по умолчанию на canvas, потому
    что ту же левую кнопку используют инструменты рисования/выбора."""

    def activate(self):
        self._bind("<ButtonPress-1>", self.canvas.pan_start)
        self._bind("<B1-Motion>", self.canvas.pan_move)
        self._bind("<ButtonRelease-1>", self.canvas.pan_end)


class ZoomClickTool(Tool):
    """Клик по карте — зум в точке клика (аналог QgsMapToolZoom): остаётся
    активным для повторных кликов, пока не выбран другой инструмент."""

    def __init__(self, canvas, zoom_in: bool, factor: float = 1.2):
        super().__init__(canvas)
        self._factor = (1 / factor) if zoom_in else factor

    def activate(self):
        self._bind("<ButtonRelease-1>", self._on_release)

    def _on_release(self, event):
        self.canvas.zoom_at(event.x, event.y, self._factor)


class PointTool(Tool):
    """Клик — создать точку."""

    def __init__(self, canvas, snap_fn=None):
        super().__init__(canvas)
        self.snap_fn = snap_fn or (lambda pt: pt)
        self.point_created = Signal()

    def activate(self):
        self._bind("<ButtonRelease-1>", self._on_release)

    def _on_release(self, event):
        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))
        self.point_created.emit(pt[0], pt[1])


class _MultiPointTool(Tool):
    """Общая логика для линии/полигона: накопление точек с превью."""

    MIN_POINTS = 2

    def __init__(self, canvas, snap_fn=None):
        super().__init__(canvas)
        self.snap_fn = snap_fn or (lambda pt: pt)
        self._points = []
        self._fixed_item = None
        self._preview_item = None

    def activate(self):
        self.canvas.widget.focus_set()
        self._bind("<Motion>", self._on_move)
        self._bind("<ButtonRelease-1>", self._on_left)
        self._bind("<ButtonRelease-3>", lambda e: self._finish())
        self._bind("<Double-Button-1>", lambda e: self._finish())
        self._bind("<Key-Return>", lambda e: self._finish())
        self._bind("<Key-Escape>", lambda e: self._reset())

    def _on_move(self, event):
        if not self._points:
            return
        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))
        self._redraw_preview(pt)

    def _on_left(self, event):
        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))
        self._points.append(pt)
        self._redraw_fixed()

    def _finish(self):
        if len(self._points) >= self.MIN_POINTS:
            self._emit(list(self._points))
        self._reset()

    def _emit(self, points):
        raise NotImplementedError

    def _redraw_fixed(self):
        raise NotImplementedError

    def _redraw_preview(self, cursor_pt):
        raise NotImplementedError

    def _reset(self):
        self._points = []
        if self._fixed_item is not None:
            self.canvas.widget.delete(self._fixed_item)
            self._fixed_item = None
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
            self._preview_item = None

    def deactivate(self):
        self._reset()
        super().deactivate()


class LineTool(_MultiPointTool):
    """ЛКМ добавляет точку, ПКМ/двойной клик/Enter завершает линию (от 2
    точек), Escape отменяет."""

    def __init__(self, canvas, snap_fn=None):
        super().__init__(canvas, snap_fn)
        self.line_created = Signal()

    def _emit(self, points):
        self.line_created.emit(points)

    def _redraw_fixed(self):
        if self._fixed_item is not None:
            self.canvas.widget.delete(self._fixed_item)
            self._fixed_item = None
        if len(self._points) >= 2:
            flat = [c for p in self._points for c in self.canvas.map_to_screen(*p)]
            self._fixed_item = self.canvas.widget.create_line(
                *flat, fill=FIXED_COLOR, width=2)

    def _redraw_preview(self, cursor_pt):
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
        p0 = self.canvas.map_to_screen(*self._points[-1])
        p1 = self.canvas.map_to_screen(*cursor_pt)
        self._preview_item = self.canvas.widget.create_line(
            *p0, *p1, fill=FIXED_COLOR, width=1, dash=(4, 2))


class PolygonTool(_MultiPointTool):
    """Как LineTool, но нужно от 3 точек, и превью включает замыкающее
    ребро (курсор -> первая точка)."""

    MIN_POINTS = 3

    def __init__(self, canvas, snap_fn=None):
        super().__init__(canvas, snap_fn)
        self.polygon_created = Signal()
        self._close_item = None

    def _emit(self, points):
        self.polygon_created.emit(points)

    def _redraw_fixed(self):
        if self._fixed_item is not None:
            self.canvas.widget.delete(self._fixed_item)
            self._fixed_item = None
        if len(self._points) >= 2:
            flat = [c for p in self._points for c in self.canvas.map_to_screen(*p)]
            self._fixed_item = self.canvas.widget.create_line(
                *flat, fill=FIXED_COLOR, width=2)

    def _redraw_preview(self, cursor_pt):
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
        if self._close_item is not None:
            self.canvas.widget.delete(self._close_item)
            self._close_item = None

        p_last = self.canvas.map_to_screen(*self._points[-1])
        p_cursor = self.canvas.map_to_screen(*cursor_pt)
        self._preview_item = self.canvas.widget.create_line(
            *p_last, *p_cursor, fill=FIXED_COLOR, width=1, dash=(4, 2))

        if len(self._points) >= 2:
            p_first = self.canvas.map_to_screen(*self._points[0])
            self._close_item = self.canvas.widget.create_line(
                *p_cursor, *p_first, fill=FIXED_COLOR, width=1, dash=(1, 2))

    def _reset(self):
        if self._close_item is not None:
            self.canvas.widget.delete(self._close_item)
            self._close_item = None
        super()._reset()


class SelectTool(Tool):
    """Клик — выбрать объект под курсором."""

    def __init__(self, canvas, store):
        super().__init__(canvas)
        self.store = store
        self.object_selected = Signal()

    def activate(self):
        self._bind("<ButtonRelease-1>", self._on_release)

    def _on_release(self, event):
        pt = self.canvas.screen_to_map(event.x, event.y)
        radius = HIT_RADIUS_PX * self.canvas.meters_per_pixel
        geom_type, feature = find_feature_at(self.store, pt, radius)
        if feature is not None:
            self.object_selected.emit(
                feature["attrs"]["id"], geom_type, dict(feature["attrs"]))


class DeleteTool(Tool):
    """Клик — удалить объект под курсором (сам store не трогает — только
    сообщает, что удалить; удаление делает ObjectManager, как и раньше)."""

    def __init__(self, canvas, store):
        super().__init__(canvas)
        self.store = store
        self.object_deleted = Signal()

    def activate(self):
        self._bind("<ButtonRelease-1>", self._on_release)

    def _on_release(self, event):
        pt = self.canvas.screen_to_map(event.x, event.y)
        radius = HIT_RADIUS_PX * self.canvas.meters_per_pixel
        geom_type, feature = find_feature_at(self.store, pt, radius)
        if feature is not None:
            self.object_deleted.emit(feature["attrs"]["id"], geom_type)


class EditGeomTool(Tool):
    """Перетаскивание вершины: press рядом с вершиной -> drag -> release
    фиксирует новую геометрию в store и эмитит geom_changed."""

    def __init__(self, canvas, store, snap_fn=None):
        super().__init__(canvas)
        self.store = store
        self.snap_fn = snap_fn or (lambda pt: pt)
        self.geom_changed = Signal()
        self._dragging = None  # (geom_type, obj_id, vertex_index)
        self._marker_item = None

    def activate(self):
        self._bind("<ButtonPress-1>", self._on_press)
        self._bind("<B1-Motion>", self._on_drag)
        self._bind("<ButtonRelease-1>", self._on_release)

    def _on_press(self, event):
        pt = self.canvas.screen_to_map(event.x, event.y)
        tolerance = HIT_RADIUS_PX * self.canvas.meters_per_pixel
        for geom_type in ("Point", "Line", "Polygon"):
            for feature in self.store.get_all(geom_type):
                vertices = ([feature["geometry"]] if geom_type == "Point"
                            else feature["geometry"])
                idx = nearest_vertex_index(vertices, pt, tolerance)
                if idx is not None:
                    self._dragging = (geom_type, feature["attrs"]["id"], idx)
                    self._draw_marker(vertices[idx])
                    return

    def _on_drag(self, event):
        if self._dragging is None:
            return
        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))
        self._draw_marker(pt)

    def _on_release(self, event):
        if self._dragging is None:
            return
        geom_type, obj_id, idx = self._dragging
        self._dragging = None
        self._clear_marker()

        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))
        feature = self.store.find(geom_type, obj_id)
        if feature is None:
            return

        new_geometry = pt if geom_type == "Point" else move_vertex(
            feature["geometry"], idx, pt)
        self.store.set_geometry(geom_type, obj_id, new_geometry)
        self.geom_changed.emit(obj_id, geom_type, new_geometry)

    def _draw_marker(self, pt):
        self._clear_marker()
        px, py = self.canvas.map_to_screen(*pt)
        r = 5
        self._marker_item = self.canvas.widget.create_oval(
            px - r, py - r, px + r, py + r,
            outline=VERTEX_MARKER_COLOR, width=2)

    def _clear_marker(self):
        if self._marker_item is not None:
            self.canvas.widget.delete(self._marker_item)
            self._marker_item = None

    def deactivate(self):
        self._dragging = None
        self._clear_marker()
        super().deactivate()
