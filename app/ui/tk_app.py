"""Оболочка приложения на Tkinter — замена main.py (QGIS/PyQt).

Собирает всё, что построено в Этапах 0-3: feature_store + tk_object_manager
(данные), tk_canvas (карта), tk_tools + tk_snapping (инструменты),
tk_image_overlay (наложение изображений), tk_left_panel/tk_attrs_panel/
tk_toolbar (UI), tk_project_manager (открытие/сохранение).

Параллельно старому main.py — тот всё ещё работает на QGIS, эта точка
входа его не трогает и не заменяет, пока не будет явно решено переключить
run_macos.sh/run_windows.bat сюда (Этап 5 плана).
"""
import tkinter
from tkinter import ttk

from core.feature_store import FeatureStore
from .tk_undo import UndoManager
from .tk_object_manager import ObjectManager
from .tk_snapping import SnappingManager
from mapview.tk_canvas import MapCanvas
from .tk_tools import (
    PanTool, ZoomClickTool, PointTool, LineTool, PolygonTool,
    CircleTool, OvalTool, SquareTool, RelationTool,
    SelectTool, MultiSelectTool, DeleteTool, EditGeomTool, MoveTool, TransformTool,
)
from .tk_image_overlay import ImageOverlayManager
from .tk_left_panel import LeftPanel
from .tk_attrs_panel import AttrsPanel
from .tk_toolbar import Toolbar
from .tk_project_manager import ProjectManager
from core.geometry import centroid


class StatusBar:
    """label.config(text=...) + автосброс через N мс — аналог
    QStatusBar.showMessage(text, timeout)."""

    def __init__(self, parent):
        self.frame = ttk.Frame(parent)
        self.label = ttk.Label(self.frame, text="Готово", anchor="w")
        self.label.pack(side="left", fill="x", expand=True, padx=6)
        self._after_id = None
        self._root = parent

    def show(self, text: str, timeout_ms: int = 4000):
        self.label.config(text=text)
        if self._after_id is not None:
            self._root.after_cancel(self._after_id)
            self._after_id = None
        if timeout_ms:
            self._after_id = self._root.after(timeout_ms, self._clear)

    def _clear(self):
        self.label.config(text="")
        self._after_id = None


class MainWindow:
    def __init__(self, root: tkinter.Tk, tile_cache_dir: str = None):
        self.root = root
        self.root.title("Indoor Mapping Tool — Новый проект")
        self.root.geometry("1280x800")

        # ── layout: тулбар сверху, статусбар снизу, PanedWindow посередине
        self.toolbar = Toolbar(root)
        self.toolbar.frame.pack(side="top", fill="x")

        self.status = StatusBar(root)
        self.status.frame.pack(side="bottom", fill="x")

        paned = tkinter.PanedWindow(root, orient="horizontal", sashwidth=4)
        paned.pack(side="top", fill="both", expand=True)

        self.left_panel = LeftPanel(paned)
        self.canvas = MapCanvas(paned, tile_cache_dir=tile_cache_dir)
        self.attrs_panel = AttrsPanel(paned)

        paned.add(self.left_panel.frame, width=220, minsize=180)
        paned.add(self.canvas.widget, width=840, stretch="always")
        paned.add(self.attrs_panel.frame, width=260, minsize=200)

        # ── данные ────────────────────────────────────────────────────────
        self.store = FeatureStore()
        self.undo_mgr = UndoManager()
        self.obj_mgr = ObjectManager(self.store, self.undo_mgr)
        self.snapping = SnappingManager(self.store)

        self._wire_object_manager()

        # ── оверлей-изображение ──────────────────────────────────────────
        self.overlay_mgr = ImageOverlayManager(
            self.canvas, status_cb=self.status.show,
            get_current_floor=lambda: self.obj_mgr.current_floor)
        # "overlay" не кнопка на тулбаре (см. tk_toolbar.py) — activate()
        # всё равно корректно снимает чекбоксы остальных инструментов и
        # доводит переключение до _activate_tool() через tool_changed.
        self.overlay_mgr.image_loaded.connect(lambda: self.toolbar.activate("overlay"))
        self.overlay_mgr.editing_finished.connect(lambda: self.toolbar.activate("pan"))
        self.overlay_mgr.overlay_added.connect(self._on_overlay_added)
        self.overlay_mgr.overlay_removed.connect(self._on_overlay_removed)
        self.overlay_mgr.overlay_updated.connect(self._on_overlay_updated)

        # ── инструменты ───────────────────────────────────────────────────
        self._build_tools()

        # ── тулбар -> переключение инструмента ───────────────────────────
        self.toolbar.tool_changed.connect(self._on_tool_changed)

        # ── левая панель <-> obj_mgr/canvas ──────────────────────────────
        self.left_panel.item_clicked.connect(self._on_left_panel_item_clicked)
        self.left_panel.floor_visibility.connect(self._on_floor_visibility)
        self.canvas.feature_double_clicked.connect(self._on_feature_double_clicked)

        # ── панель атрибутов -> obj_mgr / оверлей ─────────────────────────
        self.attrs_panel.attrs_saved.connect(self._on_attrs_saved)
        self.attrs_panel.delete_requested.connect(self._on_attrs_delete_requested)
        self.attrs_panel.multi_attrs_saved.connect(self._on_multi_attrs_saved)
        self.attrs_panel.multi_delete_requested.connect(self._on_multi_delete_requested)
        self.attrs_panel.merge_requested.connect(self._on_merge_requested)
        self._selected_geom_type = "Point"
        self._selection = []  # [(geom_type, obj_id), ...] — MultiSelectTool

        # ── проект ────────────────────────────────────────────────────────
        self.proj_mgr = ProjectManager(
            self.root, self.obj_mgr, self.left_panel, self.status,
            on_project_loaded=self._on_project_loaded)
        self.left_panel.file_open_requested.connect(self.proj_mgr.open_file_from_panel)
        self.left_panel.file_remove_requested.connect(self.proj_mgr.remove_file_from_panel)
        self.left_panel.file_delete_requested.connect(self.proj_mgr.delete_file_from_disk)

        self._build_menu()

        # bind_all — а не bind(root, ...) — чтобы срабатывало независимо
        # от того, какой виджет сейчас в фокусе (Entry в панели
        # атрибутов, Treeview в списке слева и т.п.), а не только когда
        # фокус на самом root/canvas.
        self.root.bind_all("<Control-z>", lambda e: self._undo())
        self.root.bind_all("<Command-z>", lambda e: self._undo())
        # На macOS/Aqua физическое ⌘Z для виджетов с нативной подложкой
        # (ttk.Entry/Spinbox/Treeview — как раз панель атрибутов и левая
        # панель) Cocoa перехватывает раньше, чем событие доходит до
        # <Command-z> — Tk/Aqua для этого сам транслирует ⌘Z в виртуальное
        # событие <<Undo>>, независимо от фокуса; ловим и его.
        self.root.bind_all("<<Undo>>", lambda e: self._undo())
        self.toolbar.activate("pan")

    # ─── инструменты ─────────────────────────────────────────────────────

    def _snap_fn(self, point):
        snapped = self.snapping.snap(point, self.canvas.meters_per_pixel,
                                      floor=self.obj_mgr.current_floor)
        return snapped if snapped is not None else point

    def _build_tools(self):
        tool_point = PointTool(self.canvas, snap_fn=self._snap_fn)
        tool_line = LineTool(self.canvas, snap_fn=self._snap_fn)
        tool_polygon = PolygonTool(self.canvas, snap_fn=self._snap_fn)
        tool_circle = CircleTool(self.canvas, snap_fn=self._snap_fn)
        tool_oval = OvalTool(self.canvas, snap_fn=self._snap_fn)
        tool_square = SquareTool(self.canvas, snap_fn=self._snap_fn)
        tool_relation = RelationTool(self.canvas, self.store)
        tool_select = SelectTool(self.canvas, self.store)
        tool_multiselect = MultiSelectTool(
            self.canvas, self.store, get_selection=lambda: self._selection)
        tool_delete = DeleteTool(self.canvas, self.store)
        tool_edit_geom = EditGeomTool(self.canvas, self.store, snap_fn=self._snap_fn)
        tool_move = MoveTool(self.canvas, self.store)
        tool_transform = TransformTool(self.canvas, self.store)

        tool_point.point_created.connect(
            lambda x, y: self.obj_mgr.create_point(x, y))
        tool_line.line_created.connect(
            lambda pts: self.obj_mgr.create_line(pts))
        tool_polygon.polygon_created.connect(
            lambda pts: self.obj_mgr.create_polygon(pts))
        tool_circle.polygon_created.connect(
            lambda pts: self.obj_mgr.create_polygon(pts))
        tool_oval.polygon_created.connect(
            lambda pts: self.obj_mgr.create_polygon(pts))
        tool_square.polygon_created.connect(
            lambda pts: self.obj_mgr.create_polygon(pts))
        tool_relation.relation_created.connect(
            lambda from_id, to_id: self.obj_mgr.create_relation(from_id, to_id))
        tool_delete.object_deleted.connect(
            lambda obj_id, gt: self.obj_mgr.delete(obj_id, gt))
        tool_select.object_selected.connect(self._on_object_selected)
        tool_multiselect.selection_changed.connect(self._on_selection_changed)
        tool_edit_geom.geom_changed.connect(
            lambda obj_id, gt, geom: (
                self._refresh_canvas(),
                self.status.show(f"Геометрия {obj_id} изменена")))
        tool_move.geom_changed.connect(
            lambda obj_id, gt, geom: (
                self._refresh_canvas(),
                self.status.show(f"{obj_id} перемещён")))
        tool_transform.geom_changed.connect(
            lambda obj_id, gt, geom: (
                self._refresh_canvas(),
                self.status.show(f"{obj_id} преобразован")))

        self.tools = {
            "pan": PanTool(self.canvas),
            "zoom_in": ZoomClickTool(self.canvas, zoom_in=True),
            "zoom_out": ZoomClickTool(self.canvas, zoom_in=False),
            "select": tool_select,
            "multiselect": tool_multiselect,
            "point": tool_point,
            "line": tool_line,
            "polygon": tool_polygon,
            "circle": tool_circle,
            "oval": tool_oval,
            "square": tool_square,
            "relation": tool_relation,
            "delete": tool_delete,
            "edit_geom": tool_edit_geom,
            "move": tool_move,
            "transform": tool_transform,
            "overlay": self.overlay_mgr.tool,
        }
        self._current_tool = None

    def _on_tool_changed(self, name: str):
        if name == "home":
            self.zoom_home()
            return
        self._activate_tool(name)

    def _activate_tool(self, name: str):
        if name not in self.tools:
            return
        if self._current_tool is not None:
            self._current_tool.deactivate()
        self._current_tool = self.tools[name]
        self._current_tool.activate()
        # Клик по кнопке на тулбаре сам забирает клавиатурный фокус на
        # кнопку — часть инструментов (PointTool, DeleteTool и т.п.) сама
        # фокус на канвас не берёт, полагаясь на автофокус по <Enter>
        # (tk_canvas.py) при наведении мыши. Если мышь уже была над картой
        # и заново не "заходила" туда, <Enter> не срабатывает — фокус
        # остаётся на кнопке тулбара, и Ctrl/Cmd+Z (bind_all) физически
        # некому доставить. Явно возвращаем фокус на канвас при каждом
        # переключении инструмента, а не только там, где отдельные тулы
        # сами об этом вспоминают.
        self.canvas.widget.focus_set()

    # ─── obj_mgr <-> UI ──────────────────────────────────────────────────

    def _wire_object_manager(self):
        self.obj_mgr.object_created.connect(self._on_object_created)
        self.obj_mgr.object_deleted.connect(self._on_object_deleted)
        self.obj_mgr.object_updated.connect(self._on_object_updated)
        self.obj_mgr.cleared.connect(self._on_cleared)

    def _refresh_canvas(self):
        self.canvas.set_features({
            "Point": self.store.get_all("Point"),
            "Line": self.store.get_all("Line"),
            "Polygon": self.store.get_all("Polygon"),
            "Relation": self.store.get_all("Relation"),
        })

    def _on_project_loaded(self):
        """После открытия проекта — не только перерисовать, но и
        показать сами данные: без этого вид остаётся там, где был
        (обычно на изначальном (0,0)), и загруженный проект выглядит как
        пустая карта, хотя объекты на самом деле есть."""
        self._refresh_canvas()
        self._fit_view_to_data()

    def _fit_view_to_data(self):
        xs, ys = [], []
        for feature in self.store.get_all("Point"):
            xs.append(feature["geometry"][0])
            ys.append(feature["geometry"][1])
        for geom_type in ("Line", "Polygon", "Relation"):
            for feature in self.store.get_all(geom_type):
                for x, y in feature["geometry"]:
                    xs.append(x)
                    ys.append(y)
        if not xs:
            return

        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        span_x = max(xs) - min(xs) or 100.0
        span_y = max(ys) - min(ys) or 100.0
        mupp = max(span_x / max(self.canvas.width, 1),
                   span_y / max(self.canvas.height, 1))
        mupp = max(mupp * 1.3, 1.0)  # запас по краям, чтобы не упиралось в рамку
        self.canvas.set_view(cx, cy, meters_per_pixel=mupp)

    def _on_object_created(self, obj_id, geom_type, floor):
        self.left_panel.add_item(obj_id, geom_type, floor)
        self._refresh_canvas()
        self.status.show(f"Создан {obj_id}", timeout_ms=3000)

    def _on_object_deleted(self, obj_id, geom_type):
        self.left_panel.remove_item(obj_id)
        self._refresh_canvas()
        self.status.show(f"Удалён {obj_id}. Ctrl+Z — отменить")

    def _on_object_updated(self, obj_id, geom_type, attrs):
        self.left_panel.move_item_floor(obj_id, attrs["floor"])
        self._refresh_canvas()
        self.status.show(f"Сохранено: {obj_id}")

    def _on_cleared(self):
        self.left_panel.clear()
        self._refresh_canvas()

    def _on_object_selected(self, obj_id, geom_type, attrs):
        self._selected_geom_type = geom_type
        self._selection = [(geom_type, obj_id)]
        self.canvas.set_selection(self._selection)
        self.attrs_panel.load_object(obj_id, geom_type, attrs)
        self.left_panel.select_item(obj_id)
        self.status.show(f"Выбран: {obj_id}", timeout_ms=3000)

    def _on_selection_changed(self, items):
        """MultiSelectTool: рамка/по типу/все — items = [(geom_type, obj_id), ...].
        Один объект — обычная одиночная логика (та же, что у SelectTool);
        несколько — панель атрибутов переключается в режим массового
        редактирования (см. AttrsPanel.load_multi)."""
        self._selection = list(items)
        self.canvas.set_selection(self._selection)
        if not items:
            self.attrs_panel.clear()
            return
        if len(items) == 1:
            geom_type, obj_id = items[0]
            feature = self.store.find(geom_type, obj_id)
            if feature is None:
                self.attrs_panel.clear()
                return
            self._on_object_selected(obj_id, geom_type, dict(feature["attrs"]))
            return
        loaded = []
        for geom_type, obj_id in items:
            feature = self.store.find(geom_type, obj_id)
            if feature is not None:
                loaded.append((obj_id, geom_type, dict(feature["attrs"])))
        self.attrs_panel.load_multi(loaded)
        self.status.show(f"Выделено объектов: {len(loaded)}", timeout_ms=3000)

    def _on_multi_attrs_saved(self, items, attrs):
        # obj_mgr.save_attrs эмитит object_updated на каждый объект — этого
        # достаточно, чтобы left_panel/канвас обновились сами (см.
        # _on_object_updated); тут только финальное сообщение поверх.
        for obj_id, geom_type in items:
            self.obj_mgr.save_attrs(obj_id, geom_type, attrs)
        self.status.show(f"Изменено объектов: {len(items)}")

    def _on_multi_delete_requested(self, items):
        for obj_id, geom_type in items:
            self.obj_mgr.delete(obj_id, geom_type)
        self._selection = []
        self.canvas.set_selection([])
        self.attrs_panel.clear()
        self.status.show(f"Удалено объектов: {len(items)}")

    def _on_merge_requested(self, items):
        # obj_mgr.merge() сам удаляет исходные и создаёт новый объект —
        # object_deleted/object_created на каждый шаг уже обновляют
        # left_panel/канвас (см. _on_object_deleted/_on_object_created).
        new_id = self.obj_mgr.merge(items)
        self._selection = []
        self.canvas.set_selection([])
        self.attrs_panel.clear()
        if new_id is None:
            self.status.show(
                "Не удалось объединить — нужно 2+ объектов одного типа "
                "(линия или полигон)")
        else:
            self.status.show(f"Объединено в {new_id}")

    def _on_left_panel_item_clicked(self, obj_id: str):
        if obj_id == self.overlay_mgr.OBJ_ID:
            self._select_overlay()
            return
        obj = next((o for o in self.obj_mgr.get_all() if o["id"] == obj_id), None)
        if obj is None:
            return
        feature = self.obj_mgr.select(obj_id, obj["geom_type"])
        if feature is None:
            return
        self._selected_geom_type = obj["geom_type"]
        self.attrs_panel.load_object(obj_id, obj["geom_type"], dict(feature["attrs"]))
        cx, cy = centroid(obj["geom_type"], (
            [feature["geometry"]] if obj["geom_type"] == "Point"
            else feature["geometry"]))
        self.canvas.set_view(cx, cy, meters_per_pixel=self.canvas.meters_per_pixel)

    def _on_feature_double_clicked(self, geom_type: str, obj_id: str):
        """Двойной клик по объекту на карте — открыть панель атрибутов вне
        зависимости от активного инструмента (не только когда включён
        "Выбор"). Объект уже виден на экране — в отличие от клика в левой
        панели, центрировать карту незачем."""
        feature = self.store.find(geom_type, obj_id)
        if feature is None:
            return
        self._on_object_selected(obj_id, geom_type, dict(feature["attrs"]))

    def _select_overlay(self):
        item = self.overlay_mgr.item
        if item is None:
            return
        self._selected_geom_type = "Image"
        self.attrs_panel.load_object(
            self.overlay_mgr.OBJ_ID, "Image",
            {"floor": item.floor, "name": item.name})
        self.left_panel.select_item(self.overlay_mgr.OBJ_ID)

        # Клик по картинке в списке — сразу режим редактирования, как при
        # первой вставке: разблокировать (снять "Сохранить") и включить
        # инструмент перетаскивания/масштаба/поворота. toolbar.activate(),
        # а не _activate_tool() напрямую — иначе чекбокс прежнего
        # инструмента (например, "Выбор") остался бы визуально нажатым.
        self.overlay_mgr.start_editing()
        if self._current_tool is self.tools["overlay"]:
            # Инструмент "оверлей" и так уже активен — это бывает, если
            # редактирование не завершали (не жали "Сохранить" и не
            # переключали инструмент на тулбаре), а просто кликнули на
            # другой объект в левой панели (это тулбар/инструмент не
            # трогает) и затем снова на картинку. toolbar.activate() в
            # этом случае вызвала бы деактивацию+активацию ТОГО ЖЕ
            # инструмента; deactivate() у оверлея через on_deactivate
            # снова блокирует его и прячет панель (см.
            # _on_tool_deactivated) — то есть свело бы на нет только что
            # сделанный start_editing(). Просто обновляем видимость
            # маркеров без цикла деактивации.
            item.set_handles_visible(True)
            self.canvas.redraw()
        else:
            self.toolbar.activate("overlay")

        self.status.show(f"Выбран оверлей: {item.name}", timeout_ms=3000)

    def _on_attrs_saved(self, obj_id: str, attrs: dict):
        if self._selected_geom_type == "Image":
            self.overlay_mgr.save_attrs(attrs)
            return
        new_id = attrs.get("id", obj_id)
        if new_id and new_id != obj_id:
            self.left_panel.rename_item(obj_id, new_id, self._selected_geom_type)
        self.obj_mgr.save_attrs(obj_id, self._selected_geom_type, attrs)

    def _on_attrs_delete_requested(self, obj_id: str):
        if self._selected_geom_type == "Image":
            self.overlay_mgr.remove()
        else:
            self.obj_mgr.delete(obj_id, self._selected_geom_type)
        self.attrs_panel.clear()

    def _on_overlay_added(self):
        item = self.overlay_mgr.item
        if item is None:
            return
        self.left_panel.add_item(
            self.overlay_mgr.OBJ_ID, "Image", item.floor, label=item.name)

    def _on_overlay_removed(self):
        self.left_panel.remove_item(self.overlay_mgr.OBJ_ID)
        if self._selected_geom_type == "Image":
            self.attrs_panel.clear()

    def _on_overlay_updated(self):
        item = self.overlay_mgr.item
        if item is None:
            return
        self.left_panel.update_item_text(self.overlay_mgr.OBJ_ID, "Image", item.name)
        self.left_panel.move_item_floor(self.overlay_mgr.OBJ_ID, item.floor)

    def _on_floor_visibility(self, floor: int, visible: bool):
        hidden = self.canvas.get_hidden_floors()
        if visible:
            hidden.discard(floor)
        else:
            hidden.add(floor)
        self.canvas.set_hidden_floors(hidden)

    def _undo(self):
        if not self.obj_mgr.undo():
            self.status.show("Нечего отменять", timeout_ms=2000)

    def zoom_home(self):
        """Тот же вид по умолчанию, что и в QGIS-версии (canvas_manager.py):
        прямоугольник (4150000, 7490000)-(4200000, 7530000) в EPSG:3857."""
        cx, cy = 4175000.0, 7510000.0
        width_m = 50000.0
        mupp = width_m / max(self.canvas.width, 1)
        self.canvas.set_view(cx, cy, meters_per_pixel=mupp)

    # ─── меню ────────────────────────────────────────────────────────────

    def _build_menu(self):
        menubar = tkinter.Menu(self.root)
        self.root.config(menu=menubar)
        file_menu = tkinter.Menu(menubar, tearoff=0)
        menubar.add_cascade(label="Файл", menu=file_menu)

        file_menu.add_command(label="Новый проект", accelerator="Ctrl+N",
                               command=self.proj_mgr.new_project)
        self.root.bind("<Control-n>", lambda e: self.proj_mgr.new_project())
        file_menu.add_command(label="Открыть папку проекта...", accelerator="Ctrl+O",
                               command=self.proj_mgr.open_dialog)
        self.root.bind("<Control-o>", lambda e: self.proj_mgr.open_dialog())
        file_menu.add_command(label="Открыть GeoJSON файл...",
                               command=self.proj_mgr.open_geojson_dialog)
        file_menu.add_command(label="Импорт плана (распознавание)...",
                               command=self.proj_mgr.import_plan_dialog)
        file_menu.add_command(label="Наложить изображение (геопривязка)...",
                               command=self.overlay_mgr.load_image_dialog)
        file_menu.add_separator()
        file_menu.add_command(label="Сохранить", accelerator="Ctrl+S",
                               command=self.proj_mgr.save)
        self.root.bind("<Control-s>", lambda e: self.proj_mgr.save())
        file_menu.add_command(label="Сохранить выбранное...",
                               command=self.proj_mgr.save_selected)
        file_menu.add_command(label="Сохранить как...",
                               command=self.proj_mgr.save_as)
        file_menu.add_separator()

        self.proj_mgr.build_recent_menu(file_menu)

    def auto_load_last(self):
        self.proj_mgr.auto_load_last()


def _default_tile_cache_dir() -> str:
    import os
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "cache", "tiles")


def main(tile_cache_dir: str = None):
    root = tkinter.Tk()
    app = MainWindow(
        root, tile_cache_dir=tile_cache_dir or _default_tile_cache_dir())
    app.auto_load_last()
    root.mainloop()


if __name__ == "__main__":
    main()
