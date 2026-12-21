"""Инструменты рисования/редактирования на Tkinter-событиях канваса —
замена QgsMapTool/QgsRubberBand. Координаты клика переводятся в карту
через canvas.screen_to_map(); превью рисуется временными canvas-item'ами,
которые удаляются при следующем шаге/деактивации.

Только один инструмент активен одновременно (как и раньше — переключение
через тулбар), поэтому unbind(sequence) без funcid безопасен: сначала
деактивируется старый инструмент (снимает свои bind), потом активируется
новый.
"""
import math
import tkinter

from core.events import Signal
from core.geometry import (
    point_in_radius, point_in_rect, line_intersects_rect, polygon_intersects_rect,
    nearest_vertex_index, move_vertex,
    nearest_segment_index, insert_vertex, delete_vertex, translate_points,
    circle_to_polygon, ellipse_to_polygon, square_from_center,
)
from mapview.overlay_geometry import (
    scale_factor, angle_delta, rotate_points, scale_points,
)

HIT_RADIUS_PX = 15
FIXED_COLOR = "#185FA5"
VERTEX_MARKER_COLOR = "#E24B4A"
MIN_SHAPE_RADIUS_PX = 5  # порог, ниже которого драг считается случайным кликом
VERTEX_HOVER_CURSOR = "hand2"  # наведение на вершину: тащить/ПКМ удалить
EDGE_HOVER_CURSOR = "plus"     # наведение на ребро: клик добавит вершину
TRANSFORM_HANDLE_COLOR = "#185FA5"
TRANSFORM_SCALE_MARGIN = 10   # px, допуск попадания в маркер масштаба
TRANSFORM_ROTATE_OFFSET = 24  # px, вынос маркера поворота над bbox
TRANSFORM_ROTATE_MARGIN = 10  # px, допуск попадания в маркер поворота


def find_feature_at(store, point, radius: float):
    """Ищет фичу под точкой (радиус в единицах карты). Возвращает
    (geom_type, feature) или (None, None). Порядок типов — точки, линии,
    полигоны, как в исходном приложении; внутри типа — от последней
    добавленной к первой: tk_canvas._draw_features рисует фичи в порядке
    store.get_all(), и более поздние оказываются визуально СВЕРХУ (Tk
    рисует поверх предыдущих). Клик должен попадать в то, что видно —
    иначе, например, круг/овал, нарисованный поверх старой комнаты,
    незаметно "не удаляется": вместо него находится и удаляется
    накрытая им комната, а сверху лежащая фигура остаётся на месте."""
    for feature in reversed(store.get_all("Point")):
        if point_in_radius(feature["geometry"], point, radius):
            return "Point", feature

    rect = (point[0] - radius, point[1] - radius,
            point[0] + radius, point[1] + radius)
    for feature in reversed(store.get_all("Line")):
        if line_intersects_rect(feature["geometry"], rect):
            return "Line", feature
    for feature in reversed(store.get_all("Relation")):
        if line_intersects_rect(feature["geometry"], rect):
            return "Relation", feature
    for feature in reversed(store.get_all("Polygon")):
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


class RelationTool(Tool):
    """Связь (3.2.5): клик по точке-источнику (from), затем по точке-цели
    (to) — эмитит relation_created(from_id, to_id), сама фичу не создаёт
    (как и остальные инструменты — создание идёт через ObjectManager).
    Клик мимо точки игнорируется — ждём клика именно по существующей
    Point, а не рисуем произвольную линию. Escape сбрасывает выбранный
    источник."""

    def __init__(self, canvas, store):
        super().__init__(canvas)
        self.store = store
        self.relation_created = Signal()  # from_id, to_id
        self._from_id = None
        self._preview_item = None

    def activate(self):
        self.canvas.widget.focus_set()
        self._bind("<Motion>", self._on_move)
        self._bind("<ButtonRelease-1>", self._on_click)
        self._bind("<Key-Escape>", lambda e: self._reset())

    def _find_point(self, event):
        pt = self.canvas.screen_to_map(event.x, event.y)
        radius = HIT_RADIUS_PX * self.canvas.meters_per_pixel
        for feature in reversed(self.store.get_all("Point")):
            if point_in_radius(feature["geometry"], pt, radius):
                return feature
        return None

    def _on_click(self, event):
        feature = self._find_point(event)
        if feature is None:
            return
        obj_id = feature["attrs"]["id"]
        if self._from_id is None:
            self._from_id = obj_id
            return
        if obj_id == self._from_id:
            return  # источник и цель совпали — ждём другую точку-цель
        self.relation_created.emit(self._from_id, obj_id)
        self._reset()

    def _on_move(self, event):
        if self._from_id is None:
            return
        from_feature = self.store.find("Point", self._from_id)
        if from_feature is None:
            self._reset()  # источник успели удалить, пока висел в ожидании
            return
        cursor_pt = self.canvas.screen_to_map(event.x, event.y)
        self._redraw_preview(from_feature["geometry"], cursor_pt)

    def _redraw_preview(self, from_pt, cursor_pt):
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
        p0 = self.canvas.map_to_screen(*from_pt)
        p1 = self.canvas.map_to_screen(*cursor_pt)
        # state="disabled" — линия не должна перехватывать курсор у точки
        # под ней: иначе "current item" Tk становится линией, а не точкой
        # прямо перед кликом на неё, и наведение (_bind_point_hover) на
        # точку-цель просто не срабатывает, пока висит предпросмотр.
        self._preview_item = self.canvas.widget.create_line(
            *p0, *p1, fill=FIXED_COLOR, width=1, dash=(4, 2),
            state="disabled")

    def _reset(self):
        self._from_id = None
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
            self._preview_item = None

    def deactivate(self):
        self._reset()
        super().deactivate()


class _MultiPointTool(Tool):
    """Общая логика для линии/полигона: накопление точек с превью.

    Двойной клик, завершающий фигуру, физически состоит из ДВУХ пар
    press/release — Tk детектирует "двойной клик" и шлёт <Double-Button-1>
    уже на press второго клика, а его собственный <ButtonRelease-1>
    приходит ПОСЛЕ (это его штатный порядок событий). Без специальной
    обработки этот release долетал бы уже после _finish()/_reset() и
    добавлял бы точку в только что очищенный список — новая фигура
    незаметно "наследовала" точку в месте, где закончилась предыдущая,
    вместо старта с чистого листа."""

    MIN_POINTS = 2

    def __init__(self, canvas, snap_fn=None):
        super().__init__(canvas)
        self.snap_fn = snap_fn or (lambda pt: pt)
        self._points = []
        self._fixed_item = None
        self._preview_item = None
        self._suppress_next_click = False

    def activate(self):
        self.canvas.widget.focus_set()
        self._bind("<Motion>", self._on_move)
        self._bind("<ButtonRelease-1>", self._on_left)
        self._bind("<ButtonRelease-3>", lambda e: self._finish())
        self._bind("<Double-Button-1>", self._on_double_click)
        self._bind("<Key-Return>", lambda e: self._finish())
        self._bind("<Key-Escape>", lambda e: self._reset())

    def _on_move(self, event):
        if not self._points:
            return
        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))
        self._redraw_preview(pt)

    def _on_left(self, event):
        if self._suppress_next_click:
            # "Хвостовой" release второго клика двойного клика — точку он
            # уже внёс через _on_double_click/_finish, тут не считаем.
            self._suppress_next_click = False
            return
        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))
        self._points.append(pt)
        self._redraw_fixed()

    def _on_double_click(self, event):
        # <Double-Button-1> у Tk шлётся на press второго клика, РАНЬШЕ его
        # собственного <ButtonRelease-1> — точку этого клика ещё никто не
        # добавил (обычный _on_left для него сработает только следом,
        # после этого метода), поэтому добавляем её сами перед финишем.
        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))
        self._points.append(pt)
        self._suppress_next_click = True
        self._finish()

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
        self._suppress_next_click = False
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


class _CenterDragShapeTool(Tool):
    """Общая логика фигур, задаваемых одним движением от центра (3.2.4):
    press — центр, drag — пунктирное превью, release — фиксирует и
    эмитит polygon_created. Подклассы задают только points_for(center,
    cursor) — точки итогового полигона для текущего положения курсора."""

    def __init__(self, canvas, snap_fn=None):
        super().__init__(canvas)
        self.snap_fn = snap_fn or (lambda pt: pt)
        self.polygon_created = Signal()
        self._center = None
        self._preview_item = None

    def activate(self):
        self.canvas.widget.focus_set()
        self._bind("<ButtonPress-1>", self._on_press)
        self._bind("<B1-Motion>", self._on_drag)
        self._bind("<ButtonRelease-1>", self._on_release)
        self._bind("<Key-Escape>", lambda e: self._reset())

    def points_for(self, center, cursor):
        raise NotImplementedError

    def _on_press(self, event):
        self._center = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))

    def _on_drag(self, event):
        if self._center is None:
            return
        cursor = self.canvas.screen_to_map(event.x, event.y)
        self._redraw_preview(self.points_for(self._center, cursor))

    def _on_release(self, event):
        if self._center is None:
            return
        center = self._center
        cursor = self.canvas.screen_to_map(event.x, event.y)
        self._reset()
        min_size = MIN_SHAPE_RADIUS_PX * self.canvas.meters_per_pixel
        if math.hypot(cursor[0] - center[0], cursor[1] - center[1]) >= min_size:
            self.polygon_created.emit(self.points_for(center, cursor))

    def _redraw_preview(self, points):
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
        closed = points + [points[0]]
        flat = [c for p in closed for c in self.canvas.map_to_screen(*p)]
        self._preview_item = self.canvas.widget.create_line(
            *flat, fill=FIXED_COLOR, width=1, dash=(4, 2))

    def _reset(self):
        self._center = None
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
            self._preview_item = None

    def deactivate(self):
        self._reset()
        super().deactivate()


class CircleTool(_CenterDragShapeTool):
    """Круг (центр + радиус): press — центр, drag задаёт радиус (расстояние
    до курсора). Хранится как Polygon — аппроксимация окружности SEGMENTS
    вершинами."""

    SEGMENTS = 64

    def points_for(self, center, cursor):
        radius = math.hypot(cursor[0] - center[0], cursor[1] - center[1])
        return circle_to_polygon(center, radius, self.SEGMENTS)


class SquareTool(_CenterDragShapeTool):
    """Квадрат: press — центр, drag определяет половину стороны (по
    большей из dx/dy — как зажатый Shift при рисовании прямоугольника).
    Без поворота — в спецификации у квадрата, в отличие от овала, угла нет."""

    def points_for(self, center, cursor):
        half_side = max(abs(cursor[0] - center[0]), abs(cursor[1] - center[1]))
        return square_from_center(center, half_side)


class OvalTool(Tool):
    """Овал (центр + полуоси + угол), в два драга — как классический
    инструмент "эллипс от центра": 1-й драг от центра задаёт длину и угол
    первой полуоси; 2-й драг (после отпускания первого) — расстояние от
    курсора до оси первой полуоси (перпендикулярная проекция) задаёт длину
    второй. Пунктирное превью на обоих этапах. Хранится как Polygon —
    аппроксимация эллипса SEGMENTS вершинами."""

    SEGMENTS = 64

    def __init__(self, canvas, snap_fn=None):
        super().__init__(canvas)
        self.snap_fn = snap_fn or (lambda pt: pt)
        self.polygon_created = Signal()
        self._center = None
        self._semi_a = None
        self._angle = None
        self._preview_item = None

    def activate(self):
        self.canvas.widget.focus_set()
        self._bind("<ButtonPress-1>", self._on_press)
        self._bind("<B1-Motion>", self._on_drag)
        self._bind("<ButtonRelease-1>", self._on_release)
        self._bind("<Key-Escape>", lambda e: self._reset())

    def _on_press(self, event):
        if self._center is None:
            self._center = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))
        # второй press лишь начинает второй драг — сам центр не трогаем,
        # значения снимаются по курсору в _on_drag/_on_release

    def _on_drag(self, event):
        if self._center is None:
            return
        cursor = self.canvas.screen_to_map(event.x, event.y)
        if self._semi_a is None:
            self._redraw_preview([self._center, cursor])
        else:
            semi_b = self._perp_distance(cursor)
            self._redraw_preview(ellipse_to_polygon(
                self._center, self._semi_a, semi_b, self._angle, self.SEGMENTS))

    def _on_release(self, event):
        if self._center is None:
            return
        cursor = self.canvas.screen_to_map(event.x, event.y)
        min_size = MIN_SHAPE_RADIUS_PX * self.canvas.meters_per_pixel

        if self._semi_a is None:
            dx = cursor[0] - self._center[0]
            dy = cursor[1] - self._center[1]
            semi_a = math.hypot(dx, dy)
            if semi_a < min_size:
                self._reset()
                return
            self._semi_a = semi_a
            self._angle = math.atan2(dy, dx)
            return  # ждём второй драг — превью первой полуоси остаётся

        semi_b = self._perp_distance(cursor)
        center, semi_a, angle = self._center, self._semi_a, self._angle
        self._reset()
        if semi_b >= min_size:
            self.polygon_created.emit(
                ellipse_to_polygon(center, semi_a, semi_b, angle, self.SEGMENTS))

    def _perp_distance(self, cursor) -> float:
        dx = cursor[0] - self._center[0]
        dy = cursor[1] - self._center[1]
        return abs(-dx * math.sin(self._angle) + dy * math.cos(self._angle))

    def _redraw_preview(self, points):
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
        closed = points if len(points) <= 2 else points + [points[0]]
        flat = [c for p in closed for c in self.canvas.map_to_screen(*p)]
        self._preview_item = self.canvas.widget.create_line(
            *flat, fill=FIXED_COLOR, width=1, dash=(4, 2))

    def _reset(self):
        self._center = None
        self._semi_a = None
        self._angle = None
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
            self._preview_item = None

    def deactivate(self):
        self._reset()
        super().deactivate()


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


CLICK_DRAG_THRESHOLD_PX = 3  # меньше — считаем кликом, не рамкой
SELECTABLE_TYPES = ("Point", "Line", "Polygon", "Relation")
SHIFT_STATE_MASK = 0x0001  # стандартный бит Shift в event.state (X11/Win/macOS Tk)


class MultiSelectTool(Tool):
    """Выделение нескольких объектов сразу: рамкой, по типу или всех.

    Драг на пустом месте — резиновая рамка, при отпускании выделяются все
    объекты, чья геометрия пересекает рамку. Обычный клик (без сдвига
    курсора) выделяет один объект под курсором — как SelectTool. Правый
    клик открывает меню "выбрать всё"/по типу/снять выделение.

    Shift + клик/рамка — добавляет найденное к уже выделенному, а не
    заменяет его; Shift + клик по уже выделенному объекту снимает выбор
    именно с него (toggle). Без Shift — как раньше, полная замена.
    Текущее выделение тул не хранит сам (иначе рассинхронизировалось бы с
    tk_app.py при удалении объектов извне) — получает его через
    get_selection() перед каждым объединением."""

    def __init__(self, canvas, store, get_selection=None):
        super().__init__(canvas)
        self.store = store
        self.get_selection = get_selection or (lambda: [])
        self.selection_changed = Signal()  # [(geom_type, obj_id), ...]
        self._press_pt = None
        self._rect_item = None

    def activate(self):
        self._bind("<ButtonPress-1>", self._on_press)
        self._bind("<B1-Motion>", self._on_drag)
        self._bind("<ButtonRelease-1>", self._on_release)
        self._bind("<ButtonPress-3>", self._on_right_press)

    def _on_press(self, event):
        self._press_pt = (event.x, event.y)

    def _on_drag(self, event):
        if self._press_pt is None:
            return
        if self._rect_item is not None:
            self.canvas.widget.delete(self._rect_item)
        x0, y0 = self._press_pt
        self._rect_item = self.canvas.widget.create_rectangle(
            x0, y0, event.x, event.y, outline=FIXED_COLOR, dash=(4, 2))

    def _on_release(self, event):
        if self._press_pt is None:
            return
        x0, y0 = self._press_pt
        self._press_pt = None
        if self._rect_item is not None:
            self.canvas.widget.delete(self._rect_item)
            self._rect_item = None

        is_click = (abs(event.x - x0) < CLICK_DRAG_THRESHOLD_PX and
                    abs(event.y - y0) < CLICK_DRAG_THRESHOLD_PX)
        if is_click:
            hits = self._hits_at_click(event.x, event.y)
        else:
            hits = self._hits_in_rect(x0, y0, event.x, event.y)

        if not bool(event.state & SHIFT_STATE_MASK):
            self.selection_changed.emit(hits)
            return
        if not hits:
            return  # Shift + мимо всего — выделение не трогаем
        current = list(self.get_selection())
        if is_click and len(hits) == 1 and hits[0] in current:
            current.remove(hits[0])  # Shift + клик по уже выделенному — снять
        else:
            for item in hits:
                if item not in current:
                    current.append(item)
        self.selection_changed.emit(current)

    def _hits_at_click(self, ex, ey):
        pt = self.canvas.screen_to_map(ex, ey)
        radius = HIT_RADIUS_PX * self.canvas.meters_per_pixel
        geom_type, feature = find_feature_at(self.store, pt, radius)
        if feature is None:
            return []
        return [(geom_type, feature["attrs"]["id"])]

    def _hits_in_rect(self, sx0, sy0, sx1, sy1):
        p0 = self.canvas.screen_to_map(sx0, sy0)
        p1 = self.canvas.screen_to_map(sx1, sy1)
        rect = (min(p0[0], p1[0]), min(p0[1], p1[1]),
                max(p0[0], p1[0]), max(p0[1], p1[1]))
        selected = []
        for feature in self.store.get_all("Point"):
            if point_in_rect(feature["geometry"], rect):
                selected.append(("Point", feature["attrs"]["id"]))
        for geom_type in ("Line", "Relation"):
            for feature in self.store.get_all(geom_type):
                if line_intersects_rect(feature["geometry"], rect):
                    selected.append((geom_type, feature["attrs"]["id"]))
        for feature in self.store.get_all("Polygon"):
            if polygon_intersects_rect(feature["geometry"], rect):
                selected.append(("Polygon", feature["attrs"]["id"]))
        return selected

    def _on_right_press(self, event):
        menu = tkinter.Menu(self.canvas.widget, tearoff=0)
        menu.add_command(label="Выбрать всё", command=self._select_all)
        menu.add_separator()
        for geom_type, label in (("Point", "точки"), ("Line", "линии"),
                                  ("Polygon", "полигоны"), ("Relation", "связи")):
            menu.add_command(
                label=f"Выбрать все: {label}",
                command=lambda gt=geom_type: self._select_by_type(gt))
        menu.add_separator()
        menu.add_command(label="Снять выделение", command=self._clear_selection)
        menu.tk_popup(event.x_root, event.y_root)

    def _select_all(self):
        selected = [(gt, f["attrs"]["id"])
                    for gt in SELECTABLE_TYPES
                    for f in self.store.get_all(gt)]
        self.selection_changed.emit(selected)

    def _select_by_type(self, geom_type):
        selected = [(geom_type, f["attrs"]["id"])
                    for f in self.store.get_all(geom_type)]
        self.selection_changed.emit(selected)

    def _clear_selection(self):
        self.selection_changed.emit([])

    def deactivate(self):
        self._press_pt = None
        if self._rect_item is not None:
            self.canvas.widget.delete(self._rect_item)
            self._rect_item = None
        super().deactivate()


class MoveTool(Tool):
    """Выделить объект и перетащить его целиком (все точки разом сдвигаются
    на один и тот же вектор), в отличие от EditGeomTool — тот двигает по
    одной вершине. Point двигается как обычно; Relation исключена — её
    geometry снята с исходных точек в момент создания (см.
    ObjectManager.create_relation), независимое перемещение оторвало бы
    линию от точек, которые она соединяет."""

    MOVABLE_TYPES = ("Point", "Line", "Polygon")

    def __init__(self, canvas, store):
        super().__init__(canvas)
        self.store = store
        self.geom_changed = Signal()  # obj_id, geom_type, geometry
        self._dragging = None  # (geom_type, obj_id, исходная geometry, точка press)
        self._preview_item = None

    def activate(self):
        self._bind("<ButtonPress-1>", self._on_press)
        self._bind("<B1-Motion>", self._on_drag)
        self._bind("<ButtonRelease-1>", self._on_release)

    def _on_press(self, event):
        pt = self.canvas.screen_to_map(event.x, event.y)
        radius = HIT_RADIUS_PX * self.canvas.meters_per_pixel
        geom_type, feature = find_feature_at(self.store, pt, radius)
        if feature is None or geom_type not in self.MOVABLE_TYPES:
            return
        self._dragging = (geom_type, feature["attrs"]["id"], feature["geometry"], pt)

    def _on_drag(self, event):
        if self._dragging is None:
            return
        geom_type, _obj_id, original, start_pt = self._dragging
        pt = self.canvas.screen_to_map(event.x, event.y)
        self._draw_preview(geom_type, original, pt[0] - start_pt[0], pt[1] - start_pt[1])

    def _on_release(self, event):
        if self._dragging is None:
            return
        geom_type, obj_id, original, start_pt = self._dragging
        self._dragging = None
        self._clear_preview()

        pt = self.canvas.screen_to_map(event.x, event.y)
        new_geometry = _translate_geometry(
            geom_type, original, pt[0] - start_pt[0], pt[1] - start_pt[1])
        self.store.set_geometry(geom_type, obj_id, new_geometry)
        self.geom_changed.emit(obj_id, geom_type, new_geometry)

    def _draw_preview(self, geom_type, original, dx, dy):
        self._clear_preview()
        moved = _translate_geometry(geom_type, original, dx, dy)
        if geom_type == "Point":
            px, py = self.canvas.map_to_screen(*moved)
            r = 6
            self._preview_item = self.canvas.widget.create_oval(
                px - r, py - r, px + r, py + r,
                outline=VERTEX_MARKER_COLOR, width=2)
        else:
            screen_points = [self.canvas.map_to_screen(*p) for p in moved]
            if geom_type == "Polygon":
                screen_points.append(screen_points[0])
            flat = [c for p in screen_points for c in p]
            self._preview_item = self.canvas.widget.create_line(
                *flat, fill=VERTEX_MARKER_COLOR, width=1.5, dash=(4, 2))

    def _clear_preview(self):
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
            self._preview_item = None

    def deactivate(self):
        self._dragging = None
        self._clear_preview()
        super().deactivate()


def _translate_geometry(geom_type, geometry, dx, dy):
    if geom_type == "Point":
        return (geometry[0] + dx, geometry[1] + dy)
    return translate_points(geometry, dx, dy)


class TransformTool(Tool):
    """Масштаб/поворот полигона или линии целиком через маркеры — по
    образцу маркеров оверлея изображения (tk_image_overlay.py), но на
    векторной геометрии. Первый клик по фигуре выбирает её и показывает
    маркеры, не двигая; дальше маркер "поворот" сверху описанного
    прямоугольника и маркер "масштаб" в его правом нижнем углу. Клик мимо
    фигуры и маркеров снимает выделение.

    Point/Relation не поддерживаются: у точки нет ни размера, ни
    ориентации, чтобы их менять; у Relation geometry — снимок координат
    двух точек на момент создания (см. ObjectManager.create_relation),
    трансформировать её отдельно от них бессмысленно — как и с MoveTool.

    Вся арифметика поворота/масштаба — в экранных координатах (см.
    overlay_geometry.rotate_points): ось Y карты направлена вверх, экрана —
    вниз, и если считать в координатах карты, поворот на глаз шёл бы в
    обратную от перетаскивания курсора сторону."""

    TRANSFORMABLE_TYPES = ("Line", "Polygon")

    def __init__(self, canvas, store):
        super().__init__(canvas)
        self.store = store
        self.geom_changed = Signal()  # obj_id, geom_type, geometry
        self._selected = None  # (geom_type, obj_id)
        self._handle_items = []
        self._preview_item = None
        self._drag = None  # (mode, original_screen_points, pivot, press_dx, press_dy)
        self.canvas.add_redraw_callback(self._on_canvas_redraw)

    def activate(self):
        self._bind("<ButtonPress-1>", self._on_press)
        self._bind("<B1-Motion>", self._on_drag)
        self._bind("<ButtonRelease-1>", self._on_release)

    def _on_canvas_redraw(self):
        # redraw() уже стёр все item'ы (delete("all")) — рисуем маркеры
        # заново поверх свежеотрисованной фигуры, если что-то выбрано.
        if self._selected is not None:
            self._draw_handles()

    def _current_feature(self):
        if self._selected is None:
            return None
        geom_type, obj_id = self._selected
        feature = self.store.find(geom_type, obj_id)
        if feature is None:
            self._selected = None
        return feature

    def _screen_points(self, feature):
        return [self.canvas.map_to_screen(x, y) for x, y in feature["geometry"]]

    def _bbox_handles(self, screen_points):
        xs = [p[0] for p in screen_points]
        ys = [p[1] for p in screen_points]
        x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
        scale_pt = (x1, y1)
        rotate_pt = ((x0 + x1) / 2.0, y0 - TRANSFORM_ROTATE_OFFSET)
        return scale_pt, rotate_pt

    def _hit_test_handle(self, ex, ey):
        feature = self._current_feature()
        if feature is None:
            return None
        scale_pt, rotate_pt = self._bbox_handles(self._screen_points(feature))
        if math.hypot(ex - rotate_pt[0], ey - rotate_pt[1]) <= TRANSFORM_ROTATE_MARGIN:
            return "rotate"
        if math.hypot(ex - scale_pt[0], ey - scale_pt[1]) <= TRANSFORM_SCALE_MARGIN:
            return "scale"
        return None

    def _on_press(self, event):
        if self._selected is not None:
            mode = self._hit_test_handle(event.x, event.y)
            if mode is not None:
                self._start_drag(mode, event.x, event.y)
                return
        self._select_at(event.x, event.y)

    def _select_at(self, ex, ey):
        pt = self.canvas.screen_to_map(ex, ey)
        radius = HIT_RADIUS_PX * self.canvas.meters_per_pixel
        geom_type, feature = find_feature_at(self.store, pt, radius)
        self._clear_handles()
        if feature is not None and geom_type in self.TRANSFORMABLE_TYPES:
            self._selected = (geom_type, feature["attrs"]["id"])
            self._draw_handles()
        else:
            self._selected = None

    def _start_drag(self, mode, ex, ey):
        feature = self._current_feature()
        screen_points = self._screen_points(feature)
        xs = [p[0] for p in screen_points]
        ys = [p[1] for p in screen_points]
        pivot = ((min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0)
        self._drag = (mode, screen_points, pivot, ex - pivot[0], ey - pivot[1])

    def _compute_preview(self, ex, ey):
        mode, original, pivot, press_dx, press_dy = self._drag
        cur_dx, cur_dy = ex - pivot[0], ey - pivot[1]
        if mode == "rotate":
            delta = angle_delta(press_dx, press_dy, cur_dx, cur_dy)
            return rotate_points(original, pivot, delta)
        factor = scale_factor(press_dx, press_dy, cur_dx, cur_dy)
        return scale_points(original, pivot, factor)

    def _on_drag(self, event):
        if self._drag is None:
            return
        self._draw_preview(self._compute_preview(event.x, event.y))

    def _on_release(self, event):
        if self._drag is None:
            return
        geom_type, obj_id = self._selected
        preview_points = self._compute_preview(event.x, event.y)
        self._drag = None
        self._clear_preview()

        new_geometry = [self.canvas.screen_to_map(x, y) for x, y in preview_points]
        self.store.set_geometry(geom_type, obj_id, new_geometry)
        self.geom_changed.emit(obj_id, geom_type, new_geometry)
        self._draw_handles()  # вершины сместились — маркеры переставить

    def _draw_handles(self):
        self._clear_handles()
        feature = self._current_feature()
        if feature is None:
            return
        screen_points = self._screen_points(feature)
        scale_pt, rotate_pt = self._bbox_handles(screen_points)
        top_x = (min(p[0] for p in screen_points) + max(p[0] for p in screen_points)) / 2.0
        top_y = min(p[1] for p in screen_points)
        r = 5
        self._handle_items.append(self.canvas.widget.create_line(
            top_x, top_y, rotate_pt[0], rotate_pt[1], fill=TRANSFORM_HANDLE_COLOR))
        self._handle_items.append(self.canvas.widget.create_oval(
            rotate_pt[0] - r, rotate_pt[1] - r, rotate_pt[0] + r, rotate_pt[1] + r,
            fill="white", outline=TRANSFORM_HANDLE_COLOR, width=2))
        self._handle_items.append(self.canvas.widget.create_oval(
            scale_pt[0] - r, scale_pt[1] - r, scale_pt[0] + r, scale_pt[1] + r,
            fill="white", outline=TRANSFORM_HANDLE_COLOR, width=2))

    def _clear_handles(self):
        for item in self._handle_items:
            self.canvas.widget.delete(item)
        self._handle_items = []

    def _draw_preview(self, screen_points):
        self._clear_preview()
        points = list(screen_points)
        if self._selected is not None and self._selected[0] == "Polygon":
            points = points + [points[0]]
        flat = [c for p in points for c in p]
        self._preview_item = self.canvas.widget.create_line(
            *flat, fill=VERTEX_MARKER_COLOR, width=1.5, dash=(4, 2))

    def _clear_preview(self):
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
            self._preview_item = None

    def deactivate(self):
        self._selected = None
        self._drag = None
        self._clear_handles()
        self._clear_preview()
        super().deactivate()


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


MIN_VERTICES = {"Line": 2, "Polygon": 3}


class EditGeomTool(Tool):
    """Перетаскивание вершины: press рядом с вершиной -> drag -> release
    фиксирует новую геометрию в store и эмитит geom_changed. Пока идёт
    драг, поверх исходной фигуры пунктиром рисуется предпросмотр —
    как контур будет выглядеть, если отпустить прямо сейчас (иначе
    результат виден только после release, а не по ходу перетаскивания).

    Добавление вершины: press мимо любой вершины, но рядом с ребром линии
    или полигона — вставляет новую вершину прямо в этом месте и сразу
    начинает её тащить (как обычный drag, дальше вся логика общая).

    Удаление вершины: правый клик рядом с вершиной линии/полигона удаляет
    её — если после удаления геометрия не выродится (у линии минимум 2
    точки, у полигона — 3; иначе клик просто игнорируется). У точки
    вершину не удалить — это была бы уже не правка геометрии, а удаление
    самого объекта (для этого есть DeleteTool)."""

    def __init__(self, canvas, store, snap_fn=None):
        super().__init__(canvas)
        self.store = store
        self.snap_fn = snap_fn or (lambda pt: pt)
        self.geom_changed = Signal()
        self._dragging = None  # (geom_type, obj_id, vertex_index)
        self._marker_item = None
        self._preview_item = None

    def activate(self):
        self._bind("<ButtonPress-1>", self._on_press)
        self._bind("<B1-Motion>", self._on_drag)
        self._bind("<ButtonRelease-1>", self._on_release)
        self._bind("<ButtonPress-3>", self._on_right_press)
        self._bind("<Motion>", self._on_hover)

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
        self._try_insert_vertex(pt, tolerance)

    def _on_hover(self, event):
        """Меняет курсор на подсказку, что случится по клику здесь — на
        вершине "рука" (тащить/ПКМ удалить), на ребре "плюс" (клик
        добавит вершину), иначе обычный курсор. Во время самого драга
        (_dragging уже занят) курсор не дёргаем — B1-Motion шлёт и
        <Motion> тоже, а посреди перетаскивания подсказка неуместна."""
        if self._dragging is not None:
            return
        pt = self.canvas.screen_to_map(event.x, event.y)
        tolerance = HIT_RADIUS_PX * self.canvas.meters_per_pixel
        for geom_type in ("Point", "Line", "Polygon"):
            for feature in self.store.get_all(geom_type):
                vertices = ([feature["geometry"]] if geom_type == "Point"
                            else feature["geometry"])
                if nearest_vertex_index(vertices, pt, tolerance) is not None:
                    self.canvas.widget.config(cursor=VERTEX_HOVER_CURSOR)
                    return
        for geom_type in ("Line", "Polygon"):
            for feature in self.store.get_all(geom_type):
                points = feature["geometry"]
                seg_idx = nearest_segment_index(
                    points, pt, tolerance, closed=(geom_type == "Polygon"))
                if seg_idx is not None:
                    self.canvas.widget.config(cursor=EDGE_HOVER_CURSOR)
                    return
        self.canvas.widget.config(cursor="")

    def _try_insert_vertex(self, pt, tolerance):
        for geom_type in ("Line", "Polygon"):
            for feature in self.store.get_all(geom_type):
                points = feature["geometry"]
                seg_idx = nearest_segment_index(
                    points, pt, tolerance, closed=(geom_type == "Polygon"))
                if seg_idx is None:
                    continue
                obj_id = feature["attrs"]["id"]
                new_points = insert_vertex(points, seg_idx, pt)
                self.store.set_geometry(geom_type, obj_id, new_points)
                self._dragging = (geom_type, obj_id, seg_idx + 1)
                self._draw_marker(pt)
                self.geom_changed.emit(obj_id, geom_type, new_points)
                return

    def _on_right_press(self, event):
        pt = self.canvas.screen_to_map(event.x, event.y)
        tolerance = HIT_RADIUS_PX * self.canvas.meters_per_pixel
        for geom_type in ("Line", "Polygon"):
            for feature in self.store.get_all(geom_type):
                points = feature["geometry"]
                idx = nearest_vertex_index(points, pt, tolerance)
                if idx is None:
                    continue
                if len(points) <= MIN_VERTICES[geom_type]:
                    return  # меньше нельзя — геометрия выродится
                obj_id = feature["attrs"]["id"]
                new_points = delete_vertex(points, idx)
                self.store.set_geometry(geom_type, obj_id, new_points)
                self.geom_changed.emit(obj_id, geom_type, new_points)
                return

    def _on_drag(self, event):
        if self._dragging is None:
            return
        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y))
        self._draw_marker(pt)
        self._draw_preview(pt)

    def _on_release(self, event):
        if self._dragging is None:
            return
        geom_type, obj_id, idx = self._dragging
        self._dragging = None
        self._clear_marker()
        self._clear_preview()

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

    def _draw_preview(self, pt):
        self._clear_preview()
        geom_type, obj_id, idx = self._dragging
        if geom_type == "Point":
            return  # у точки нет контура отдельно от самой вершины — маркер её и показывает
        feature = self.store.find(geom_type, obj_id)
        if feature is None:
            return
        preview_points = move_vertex(feature["geometry"], idx, pt)
        screen_points = [self.canvas.map_to_screen(*p) for p in preview_points]
        if geom_type == "Polygon":
            screen_points.append(screen_points[0])
        flat = [c for p in screen_points for c in p]
        self._preview_item = self.canvas.widget.create_line(
            *flat, fill=VERTEX_MARKER_COLOR, width=1.5, dash=(4, 2))

    def _clear_preview(self):
        if self._preview_item is not None:
            self.canvas.widget.delete(self._preview_item)
            self._preview_item = None

    def deactivate(self):
        self._dragging = None
        self._clear_marker()
        self._clear_preview()
        self.canvas.widget.config(cursor="")
        super().deactivate()
