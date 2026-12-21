"""Инструменты, специфичные для редактора плана."""
import math

from core.events import Signal
from core.geometry import (
    delete_vertex, insert_vertex, move_vertex, nearest_segment_index,
)
from .tk_tools import HIT_RADIUS_PX, MIN_VERTICES, Tool, find_feature_at

HANDLE_RADIUS = 4
HANDLE_HIT_PX = 9            # радиус захвата ручки, пиксели экрана
HANDLE_COLOR = "#E24B4A"
HANDLE_TAG = "vertex_handle"
PREVIEW_COLOR = "#E24B4A"
SHIFT_MASK = 0x0001
MOVED_EPS = 1e-9


class VertexEditTool(Tool):
    """«Выбор» с ручками: клик по объекту выделяет его и показывает точки на
    всех его вершинах; точку можно тащить (прилипание работает, сама вершина
    и её рёбра в прилипании не участвуют).

    - Shift+клик по объекту — добавить его в выделение / убрать из него
      (дальше «Объединить» в панели атрибутов);
    - двойной клик по ребру выделенного объекта — добавить вершину и сразу
      тащить её;
    - правый клик по ручке — удалить вершину (линия не меньше 2 точек,
      полигон — не меньше 3);
    - клик в пустое место — снять выделение.

    Ручки рисуются колбэком на redraw канваса, поэтому остаются на месте при
    пане/зуме. Выделение хранит окно редактора (get_selection): ручки есть у
    всех выделенных объектов, в т.ч. выбранных рамкой в «Мультивыборе»."""

    def __init__(self, canvas, store, get_selection, snap_fn=None):
        super().__init__(canvas)
        self.store = store
        self.get_selection = get_selection
        self.snap_fn = snap_fn or (lambda pt, exclude=None: pt)
        self.object_selected = Signal()   # obj_id, geom_type, attrs
        self.selection_cleared = Signal()
        self.selection_changed = Signal()  # [(geom_type, obj_id), ...] — Shift+клик
        self.geom_changed = Signal()      # obj_id, geom_type, geometry
        self._active = False
        self._drag = None                 # (geom_type, obj_id, idx)
        self._start_pt = None
        self._marker = None
        self._preview = None
        canvas.add_redraw_callback(self._draw_handles)

    # ─── жизненный цикл ──────────────────────────────────────────────────

    def activate(self):
        self._active = True
        self._bind("<ButtonPress-1>", self._on_press)
        self._bind("<Double-Button-1>", self._on_double_press)
        self._bind("<B1-Motion>", self._on_drag)
        self._bind("<ButtonRelease-1>", self._on_release)
        self._bind("<ButtonPress-3>", self._on_right_press)
        self._bind("<Motion>", self._on_hover)
        self._draw_handles()

    def deactivate(self):
        self._active = False
        self._drag = None
        self.canvas.widget.delete(HANDLE_TAG)
        self._clear_temp()
        self.canvas.widget.config(cursor="")
        super().deactivate()

    # ─── ручки ───────────────────────────────────────────────────────────

    def _selected_features(self):
        for geom_type, obj_id in self.get_selection():
            feature = self.store.find(geom_type, obj_id)
            if feature is not None and geom_type in ("Point", "Line", "Polygon"):
                yield geom_type, feature

    def _handles(self):
        """[(geom_type, obj_id, idx, (x, y)), ...] выделенных объектов."""
        for geom_type, feature in self._selected_features():
            obj_id = feature["attrs"]["id"]
            if geom_type == "Point":
                yield geom_type, obj_id, 0, feature["geometry"]
            else:
                for idx, pt in enumerate(feature["geometry"]):
                    yield geom_type, obj_id, idx, pt

    def _draw_handles(self):
        if not self._active:
            return
        widget = self.canvas.widget
        widget.delete(HANDLE_TAG)
        r = HANDLE_RADIUS
        for _, _, _, pt in self._handles():
            px, py = self.canvas.map_to_screen(*pt)
            widget.create_oval(px - r, py - r, px + r, py + r, fill="white",
                               outline=HANDLE_COLOR, width=2, tags=(HANDLE_TAG,))

    def _handle_at(self, ex, ey):
        """Ближайшая ручка в радиусе захвата (экранные пиксели) или None."""
        best, best_d = None, HANDLE_HIT_PX
        for geom_type, obj_id, idx, pt in self._handles():
            px, py = self.canvas.map_to_screen(*pt)
            d = math.hypot(px - ex, py - ey)
            if d <= best_d:
                best, best_d = (geom_type, obj_id, idx), d
        return best

    # ─── мышь ────────────────────────────────────────────────────────────

    def _on_press(self, event):
        handle = self._handle_at(event.x, event.y)
        if handle is not None:
            self._begin_drag(handle)
            return

        pt = self.canvas.screen_to_map(event.x, event.y)
        tolerance = HIT_RADIUS_PX * self.canvas.meters_per_pixel
        geom_type, feature = find_feature_at(self.store, pt, tolerance)

        if event.state & SHIFT_MASK:
            # Shift: выделение набирается/сокращается, промах по пустому —
            # ничего не делает (случайный Shift+клик не должен сбросить набор)
            if feature is not None:
                key = (geom_type, feature["attrs"]["id"])
                selection = list(self.get_selection())
                if key in selection:
                    selection.remove(key)
                else:
                    selection.append(key)
                self.selection_changed.emit(selection)
            return

        if feature is None:
            self.selection_cleared.emit()
        else:
            self.object_selected.emit(
                feature["attrs"]["id"], geom_type, dict(feature["attrs"]))

    def _on_double_press(self, event):
        """Двойной клик по ребру выделенного объекта: новая вершина, которую
        сразу можно тянуть (кнопка ещё зажата)."""
        if self._handle_at(event.x, event.y) is not None:
            return self._on_press(event)  # по ручке — обычный захват
        pt = self.canvas.screen_to_map(event.x, event.y)
        self._insert_vertex(pt, HIT_RADIUS_PX * self.canvas.meters_per_pixel)

    def _begin_drag(self, handle):
        self._drag = handle
        feature = self.store.find(handle[0], handle[1])
        self._start_pt = (feature["geometry"] if handle[0] == "Point"
                          else feature["geometry"][handle[2]])
        self._draw_marker(self._start_pt)

    def _insert_vertex(self, pt, tolerance) -> bool:
        for geom_type, feature in self._selected_features():
            if geom_type == "Point":
                continue
            points = feature["geometry"]
            seg = nearest_segment_index(
                points, pt, tolerance, closed=(geom_type == "Polygon"))
            if seg is None:
                continue
            obj_id = feature["attrs"]["id"]
            # геометрия в store меняется сразу (индекс тащимой вершины должен
            # существовать), а geom_changed — один раз, на отпускании
            self.store.set_geometry(geom_type, obj_id, insert_vertex(points, seg, pt))
            self._drag = (geom_type, obj_id, seg + 1)
            self._start_pt = None  # вершина новая: «не сдвинули» невозможно
            self._draw_marker(pt)
            return True
        return False

    def _on_drag(self, event):
        if self._drag is None:
            return
        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y),
                          exclude=self._drag)
        self._draw_marker(pt)
        self._draw_preview(pt)

    def _on_release(self, event):
        if self._drag is None:
            return
        geom_type, obj_id, idx = self._drag
        start = self._start_pt
        self._drag = None
        self._start_pt = None
        self._clear_temp()

        feature = self.store.find(geom_type, obj_id)
        if feature is None:
            return
        pt = self.snap_fn(self.canvas.screen_to_map(event.x, event.y),
                          exclude=(geom_type, obj_id, idx))
        if start is not None and math.hypot(pt[0] - start[0], pt[1] - start[1]) <= MOVED_EPS:
            self._draw_handles()
            return  # просто кликнули по ручке — геометрия не менялась

        new_geometry = pt if geom_type == "Point" else move_vertex(
            feature["geometry"], idx, pt)
        self.store.set_geometry(geom_type, obj_id, new_geometry)
        self.geom_changed.emit(obj_id, geom_type, new_geometry)

    def _on_right_press(self, event):
        handle = self._handle_at(event.x, event.y)
        if handle is None or handle[0] == "Point":
            return
        geom_type, obj_id, idx = handle
        feature = self.store.find(geom_type, obj_id)
        if feature is None or len(feature["geometry"]) <= MIN_VERTICES[geom_type]:
            return
        new_geometry = delete_vertex(feature["geometry"], idx)
        self.store.set_geometry(geom_type, obj_id, new_geometry)
        self.geom_changed.emit(obj_id, geom_type, new_geometry)

    def _on_hover(self, event):
        if self._drag is not None:
            return
        over = self._handle_at(event.x, event.y) is not None
        self.canvas.widget.config(cursor="hand2" if over else "")

    # ─── временные элементы (маркер и пунктир при перетаскивании) ───────

    def _draw_marker(self, pt):
        if self._marker is not None:
            self.canvas.widget.delete(self._marker)
        px, py = self.canvas.map_to_screen(*pt)
        r = HANDLE_RADIUS + 2
        self._marker = self.canvas.widget.create_oval(
            px - r, py - r, px + r, py + r, outline=HANDLE_COLOR, width=2)

    def _draw_preview(self, pt):
        if self._preview is not None:
            self.canvas.widget.delete(self._preview)
            self._preview = None
        geom_type, obj_id, idx = self._drag
        if geom_type == "Point":
            return
        feature = self.store.find(geom_type, obj_id)
        if feature is None:
            return
        points = [self.canvas.map_to_screen(*p)
                  for p in move_vertex(feature["geometry"], idx, pt)]
        if geom_type == "Polygon":
            points.append(points[0])
        flat = [c for p in points for c in p]
        self._preview = self.canvas.widget.create_line(
            *flat, fill=PREVIEW_COLOR, width=1.5, dash=(4, 2))

    def _clear_temp(self):
        for attr in ("_marker", "_preview"):
            item = getattr(self, attr)
            if item is not None:
                self.canvas.widget.delete(item)
                setattr(self, attr, None)
