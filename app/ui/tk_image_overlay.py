"""Наложение изображения на Tkinter-карту (геопривязка «на глаз»).

Замена image_overlay.py (написанного для QGIS) для нового стека: те же
роли (item/tool/panel/manager) и тот же overlay_geometry.py для хит-теста
и математики поворота/масштаба, но рендер — через cv2 (загрузка,
warpAffine/resize) и tkinter.PhotoImage вместо QImage/QgsMapCanvasItem.

Оверлей — обычные canvas-item'ы, не связан ни с каким слоем данных,
поэтому не сохраняется в проект/GeoJSON — как и требовала спека.
"""
import math
import os

import cv2
import numpy as np
import tkinter
from tkinter import filedialog

from core.events import Signal
from mapview.overlay_geometry import hit_test, scale_factor, angle_delta, rotate_point
from mapview.tile_provider import bgr_to_ppm_bytes
from .tk_tools import Tool

HANDLE_RADIUS = 5
ROTATE_HANDLE_OFFSET = 24
HANDLE_COLOR = "#185FA5"


# ─── загрузка и рендер (cv2/numpy, без Tk) ─────────────────────────────────

def load_image_bgra(path: str):
    """Загружает PNG/JPG/TIFF (что угодно, что понимает cv2) как BGRA."""
    img = cv2.imread(path, cv2.IMREAD_UNCHANGED)
    if img is None:
        return None
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGRA)
    if img.shape[2] == 3:
        return cv2.cvtColor(img, cv2.COLOR_BGR2BGRA)
    return img


def rotated_bbox_size(w: int, h: int, angle_deg: float):
    """Размер прямоугольника, описывающего WxH после поворота на angle_deg.

    math.cos(radians(90)) — не ровно 0 (~6e-17), из-за чего ceil() без
    поправки на этот шум иногда завышал размер на 1px (например, для 90°
    получалось 51 вместо 50) — отсюда небольшой эпсилон перед ceil.
    """
    theta = math.radians(angle_deg)
    c, s = abs(math.cos(theta)), abs(math.sin(theta))
    eps = 1e-9
    return (max(1, math.ceil(w * c + h * s - eps)),
            max(1, math.ceil(h * c + w * s - eps)))


def render_overlay_bgra(bgra, out_w: int, out_h: int,
                         rotation_deg: float, opacity: float):
    """Масштабирует bgra под (out_w, out_h), поворачивает на rotation_deg
    вокруг центра (та же экранная конвенция, что и overlay_geometry —
    см. tests: cv2 крутит в обратную сторону, поэтому здесь -rotation_deg)
    и умножает альфа-канал на opacity. Вне повёрнутого прямоугольника —
    полностью прозрачно. Возвращает (bbox_w, bbox_h, rotated_bgra)."""
    out_w, out_h = max(1, out_w), max(1, out_h)
    resized = cv2.resize(bgra, (out_w, out_h), interpolation=cv2.INTER_LINEAR)

    bbox_w, bbox_h = rotated_bbox_size(out_w, out_h, rotation_deg)
    # Центр по пиксельной сетке (w-1)/2, а не w/2 — иначе для чётных
    # размеров крайние пиксели при повороте на ровно 90/270° округляются
    # ровно на границу и вылетают за пределы холста.
    cx, cy = (out_w - 1) / 2.0, (out_h - 1) / 2.0
    M = cv2.getRotationMatrix2D((cx, cy), -rotation_deg, 1.0)
    M[0, 2] += (bbox_w - out_w) / 2.0
    M[1, 2] += (bbox_h - out_h) / 2.0
    rotated = cv2.warpAffine(
        resized, M, (bbox_w, bbox_h),
        flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0, 0))

    if opacity < 1.0:
        rotated = rotated.copy()
        rotated[:, :, 3] = (rotated[:, :, 3].astype(np.float32) * opacity).astype(np.uint8)

    return bbox_w, bbox_h, rotated


def bgra_to_photoimage(bgra):
    """PNG+альфа (Tk 8.6+ композитит настоящей прозрачностью). На старом
    Tk без builtin PNG — откат на смешивание с белым фоном через PPM."""
    ok, buf = cv2.imencode(".png", bgra)
    if ok:
        try:
            return tkinter.PhotoImage(data=buf.tobytes())
        except tkinter.TclError:
            pass

    alpha = bgra[:, :, 3:4].astype(np.float32) / 255.0
    bgr = bgra[:, :, :3].astype(np.float32)
    blended = (bgr * alpha + 255.0 * (1.0 - alpha)).astype(np.uint8)
    return tkinter.PhotoImage(data=bgr_to_ppm_bytes(blended), format="PPM")


# ─── canvas item ────────────────────────────────────────────────────────────

class ImageOverlayItem:
    """Оверлей на канвасе: центр в координатах карты, ширина в единицах
    карты (высота — по пропорции), поворот в градусах, прозрачность 0..1."""

    def __init__(self, canvas, bgra, center, width_map: float,
                 name: str = "", floor: int = 1):
        self.canvas = canvas
        self.bgra = bgra
        self.center = center
        self.width_map = width_map
        self.rotation = 0.0
        self.opacity = 1.0
        self.show_handles = False
        self.locked = False
        self.name = name
        self.floor = floor
        self._aspect = (bgra.shape[0] / bgra.shape[1]) if bgra.shape[1] else 1.0
        self._canvas_item = None
        self._handle_items = []
        self._photo = None  # держим ссылку — иначе Tk соберёт PhotoImage
        self._render_key = None  # (out_w, out_h, rotation, opacity) последнего рендера

    def half_size_px(self):
        mupp = self.canvas.meters_per_pixel or 1.0
        half_w = (self.width_map / mupp) / 2.0
        half_h = half_w * self._aspect
        return half_w, half_h

    def redraw(self):
        self._clear()
        if self.floor in self.canvas.get_hidden_floors():
            return  # этаж скрыт левой панелью — оверлей тоже не рисуем
        half_w, half_h = self.half_size_px()
        out_w, out_h = round(half_w * 2), round(half_h * 2)

        # cv2.warpAffine/resize/imencode — не бесплатны на крупных сканах
        # плана, а redraw() дёргается на каждый пиксель пана/зума канваса
        # и по нескольку раз подряд при "Сохранить" (locked/handles меняют
        # только видимость, не сам рендер) — пересчитываем картинку, только
        # если реально изменился размер на экране/поворот/прозрачность.
        render_key = (out_w, out_h, round(self.rotation, 3), round(self.opacity, 3))
        if self._photo is None or self._render_key != render_key:
            _, _, rotated = render_overlay_bgra(
                self.bgra, out_w, out_h, self.rotation, self.opacity)
            self._photo = bgra_to_photoimage(rotated)
            self._render_key = render_key

        px, py = self.canvas.map_to_screen(*self.center)
        self._canvas_item = self.canvas.widget.create_image(
            px, py, image=self._photo, anchor="center")
        if self.show_handles:
            self._draw_handles(px, py, half_w, half_h)

    def _to_screen(self, cx, cy, local_x, local_y):
        sx, sy = rotate_point(local_x, local_y, self.rotation)
        return cx + sx, cy + sy

    def _draw_handles(self, cx, cy, half_w, half_h):
        corners = [(-half_w, -half_h), (half_w, -half_h),
                   (half_w, half_h), (-half_w, half_h)]
        screen_corners = [self._to_screen(cx, cy, x, y) for x, y in corners]
        flat = [c for p in screen_corners for c in p]
        self._handle_items.append(self.canvas.widget.create_polygon(
            *flat, outline=HANDLE_COLOR, fill="", width=1))

        sx, sy = self._to_screen(cx, cy, half_w, half_h)
        r = HANDLE_RADIUS
        self._handle_items.append(self.canvas.widget.create_oval(
            sx - r, sy - r, sx + r, sy + r,
            fill="white", outline=HANDLE_COLOR, width=1))

        top_x, top_y = self._to_screen(cx, cy, 0, -half_h)
        rot_x, rot_y = self._to_screen(cx, cy, 0, -half_h - ROTATE_HANDLE_OFFSET)
        self._handle_items.append(self.canvas.widget.create_line(
            top_x, top_y, rot_x, rot_y, fill=HANDLE_COLOR))
        self._handle_items.append(self.canvas.widget.create_oval(
            rot_x - r, rot_y - r, rot_x + r, rot_y + r,
            fill="white", outline=HANDLE_COLOR, width=1))

    def _clear(self):
        if self._canvas_item is not None:
            self.canvas.widget.delete(self._canvas_item)
            self._canvas_item = None
        for item in self._handle_items:
            self.canvas.widget.delete(item)
        self._handle_items = []

    def set_center(self, center):
        self.center = center
        self.redraw()

    def set_width_map(self, width_map: float):
        self.width_map = max(width_map, 1e-6)
        self.redraw()

    def set_rotation(self, degrees: float):
        self.rotation = degrees % 360
        self.redraw()

    def set_opacity(self, opacity: float):
        self.opacity = max(0.0, min(1.0, opacity))
        self.redraw()

    def set_handles_visible(self, visible: bool):
        self.show_handles = visible and not self.locked
        self.redraw()

    def set_locked(self, locked: bool):
        """После «Сохранить» — изображение остаётся на карте, но больше
        не тащится и не показывает маркеры, даже если инструмент оверлея
        снова выбрать на тулбаре."""
        self.locked = locked
        if locked:
            self.show_handles = False
        self.redraw()

    def remove(self):
        self._clear()


# ─── инструмент перетаскивания ──────────────────────────────────────────────

class ImageOverlayTool(Tool):
    """Тело — перемещение, угловой маркер — масштаб, верхний — поворот."""

    def __init__(self, canvas, item_getter, on_deactivate=None):
        super().__init__(canvas)
        self.get_item = item_getter
        self.on_deactivate = on_deactivate
        self._mode = None
        self._press_map_pt = None
        self._press_center = None
        self._press_width = None
        self._press_rotation = None
        self._press_dx = 0.0
        self._press_dy = 0.0

    def activate(self):
        self._bind("<ButtonPress-1>", self._on_press)
        self._bind("<B1-Motion>", self._on_drag)
        self._bind("<ButtonRelease-1>", self._on_release)
        item = self.get_item()
        if item is not None:
            item.set_handles_visible(True)

    def deactivate(self):
        item = self.get_item()
        if item is not None:
            item.set_handles_visible(False)
        self._mode = None
        super().deactivate()
        # Переключились на любой другой инструмент (Перемещение, Выбор,
        # Точка...) — плавающая панель (прозрачность/сохранить/удалить)
        # не должна оставаться висеть на экране сама по себе.
        if self.on_deactivate is not None:
            self.on_deactivate()

    def _screen_delta(self, item, event):
        cx, cy = self.canvas.map_to_screen(*item.center)
        return event.x - cx, event.y - cy

    def _on_press(self, event):
        item = self.get_item()
        if item is None or item.locked:
            return
        dx, dy = self._screen_delta(item, event)
        half_w, half_h = item.half_size_px()
        self._mode = hit_test(dx, dy, half_w, half_h, item.rotation)
        if self._mode is None:
            return
        self._press_map_pt = self.canvas.screen_to_map(event.x, event.y)
        self._press_center = item.center
        self._press_width = item.width_map
        self._press_rotation = item.rotation
        self._press_dx, self._press_dy = dx, dy

    def _on_drag(self, event):
        item = self.get_item()
        if item is None or self._mode is None:
            return

        if self._mode == "move":
            cur = self.canvas.screen_to_map(event.x, event.y)
            item.set_center((
                self._press_center[0] + (cur[0] - self._press_map_pt[0]),
                self._press_center[1] + (cur[1] - self._press_map_pt[1]),
            ))
        elif self._mode == "scale":
            dx, dy = self._screen_delta(item, event)
            factor = scale_factor(self._press_dx, self._press_dy, dx, dy)
            item.set_width_map(self._press_width * factor)
        elif self._mode == "rotate":
            dx, dy = self._screen_delta(item, event)
            delta = angle_delta(self._press_dx, self._press_dy, dx, dy)
            item.set_rotation(self._press_rotation + delta)

    def _on_release(self, event):
        self._mode = None


# ─── плавающая панель управления ─────────────────────────────────────────────

class OverlayControlPanel:
    """Прозрачность + удаление — поверх канваса, в правом верхнем углу.
    place(relx=1.0, ...) сам пересчитывается при ресайзе окна, вручную
    ничего пересчитывать не нужно (в отличие от Qt-версии)."""

    def __init__(self, canvas_widget):
        self._canvas_widget = canvas_widget
        self.frame = tkinter.Frame(
            canvas_widget.master, bg="#ffffff", bd=1, relief="solid")

        self.opacity_var = tkinter.IntVar(value=100)
        tkinter.Label(self.frame, text="🖼 Оверлей:", bg="#ffffff").pack(
            side="left", padx=(6, 2))
        self.scale = tkinter.Scale(
            self.frame, from_=0, to=100, orient="horizontal",
            variable=self.opacity_var, showvalue=False, length=120,
            bg="#ffffff", highlightthickness=0, command=self._on_scale)
        self.scale.pack(side="left")
        tkinter.Button(self.frame, text="💾 Сохранить",
                       command=self._on_save_click).pack(
            side="left", padx=(6, 0))
        tkinter.Button(self.frame, text="✕ Удалить",
                       command=self._on_remove_click).pack(
            side="left", padx=6)

        self.opacity_changed = Signal()
        self.remove_clicked = Signal()
        self.save_clicked = Signal()

    def _on_scale(self, value):
        self.opacity_changed.emit(int(float(value)))

    def _on_remove_click(self):
        self.remove_clicked.emit()

    def _on_save_click(self):
        self.save_clicked.emit()

    def show(self):
        self.frame.place(in_=self._canvas_widget, relx=1.0, x=-10, y=10, anchor="ne")

    def hide(self):
        self.frame.place_forget()

    def reset_opacity(self):
        self.opacity_var.set(100)

    def set_opacity_value(self, percent: int):
        """В отличие от reset_opacity() — выставляет слайдер под уже
        существующую прозрачность (при возврате в редактирование через
        левую панель, а не при первой загрузке картинки)."""
        self.opacity_var.set(percent)


# ─── менеджер ────────────────────────────────────────────────────────────────

class ImageOverlayManager:
    """Загрузка/удаление оверлея; владеет инструментом перетаскивания и
    плавающей панелью прозрачности; подписывается на canvas-редрав, чтобы
    оверлей оставался на месте при пане/зуме.

    Сам оверлей не хранится в feature_store (не сохраняется в проект —
    так и задумано), но показывается в левой панели как обычный объект
    (см. OBJ_ID) — под фиксированным техническим id, потому что оверлей
    всегда один; имя и этаж редактируются через панель атрибутов, как у
    точек/линий/полигонов."""

    OBJ_ID = "overlay"

    def __init__(self, canvas, status_cb=None, get_current_floor=None):
        self.canvas = canvas
        self.status_cb = status_cb or (lambda msg: None)
        self.get_current_floor = get_current_floor or (lambda: 1)
        self.item = None

        self.tool = ImageOverlayTool(
            canvas, lambda: self.item, on_deactivate=self._on_tool_deactivated)
        self.panel = OverlayControlPanel(canvas.widget)
        self.panel.opacity_changed.connect(self._on_opacity_changed)
        self.panel.remove_clicked.connect(self.remove)
        self.panel.save_clicked.connect(self._on_save_click)

        self.image_loaded = Signal()
        self.editing_finished = Signal()  # после «Сохранить» — панель/маркеры больше не показываем
        self.overlay_added = Signal()     # после успешной load() — завести строку в левой панели
        self.overlay_removed = Signal()   # после remove() — убрать строку из левой панели
        self.overlay_updated = Signal()   # после save_attrs() — обновить текст/этаж в левой панели
        canvas.add_redraw_callback(self._on_canvas_redraw)

    def load_image_dialog(self) -> bool:
        path = filedialog.askopenfilename(
            title="Изображение для наложения (геопривязка)",
            initialdir=os.path.expanduser("~"),
            filetypes=[("Изображения", "*.png *.jpg *.jpeg *.tif *.tiff"),
                       ("Все файлы", "*.*")])
        if not path:
            return False
        return self.load(path)

    def load(self, path: str) -> bool:
        bgra = load_image_bgra(path)
        if bgra is None:
            self.status_cb(f"Не удалось открыть изображение: {path}")
            return False

        self.remove()
        width_map = self.canvas.width * self.canvas.meters_per_pixel * 0.5
        self.item = ImageOverlayItem(
            self.canvas, bgra, self.canvas.center, width_map,
            name=os.path.basename(path), floor=self.get_current_floor())
        self.item.redraw()
        self.panel.show()
        self.panel.reset_opacity()
        self.status_cb(
            f"Оверлей загружен: {os.path.basename(path)}. "
            "Тащите за тело — перемещение, за угол — масштаб, "
            "за верхний маркер — поворот")
        self.image_loaded.emit()
        self.overlay_added.emit()
        return True

    def remove(self):
        if self.item is not None:
            self.item.remove()
            self.item = None
            self.panel.hide()
            # place_forget() снимает виджет, но canvas — отдельно рисуемый
            # (не через обычный repaint виджетов) и не всегда сам получает
            # событие на перерисовку области, где была плавающая панель —
            # без явного redraw() там остаются "прилипшие" пиксели кнопок.
            self.canvas.redraw()
            self.overlay_removed.emit()

    def save_attrs(self, attrs: dict):
        """Название и этаж — из панели атрибутов (см. tk_app._on_attrs_saved)."""
        if self.item is None:
            return
        new_name = str(attrs.get("name", self.item.name) or self.item.name)
        try:
            new_floor = int(float(attrs.get("floor", self.item.floor)))
        except (TypeError, ValueError):
            new_floor = self.item.floor

        self.item.name = new_name
        floor_changed = new_floor != self.item.floor
        self.item.floor = new_floor
        if floor_changed:
            self.item.redraw()  # мог стать видимым/скрытым при смене этажа
        self.status_cb(f"Оверлей обновлён: {new_name} (этаж {new_floor})")
        self.overlay_updated.emit()

    def start_editing(self):
        """Возврат в режим редактирования — как сразу после наложения:
        снимает блокировку (см. _on_save_click) и снова показывает
        плавающую панель. Вызывается при клике по оверлею в левой
        панели — сам инструмент перетаскивания активирует tk_app.py
        (см. MainWindow._select_overlay), это только состояние оверлея."""
        if self.item is None:
            return
        self.item.set_locked(False)
        self.panel.set_opacity_value(round(self.item.opacity * 100))
        self.panel.show()

    def _on_opacity_changed(self, value):
        if self.item is not None:
            self.item.set_opacity(value / 100.0)

    def _lock_and_hide_panel(self):
        if self.item is not None and not self.item.locked:
            self.item.set_locked(True)
        self.panel.hide()
        self.canvas.redraw()  # см. remove() — иначе панель "прилипает" визуально

    def _on_save_click(self):
        """Фиксирует текущее положение/масштаб/поворот/прозрачность:
        изображение остаётся на карте, но панель и маркеры перетаскивания
        исчезают насовсем (до следующего клика по оверлею в списке)."""
        self._lock_and_hide_panel()
        self.status_cb("Оверлей сохранён на месте")
        self.editing_finished.emit()

    def _on_tool_deactivated(self):
        """Переключились на другой инструмент (Перемещение, Выбор,
        Точка...) — панель настроек и незаблокированный оверлей не
        должны оставаться висеть сами по себе."""
        self._lock_and_hide_panel()

    def _on_canvas_redraw(self):
        # canvas.redraw() уже стёр все item'ы (widget.delete("all")) —
        # перерисовываем оверлей поверх свежей подложки/фич.
        if self.item is not None:
            self.item.redraw()
