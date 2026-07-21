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

from feature_store import FeatureStore
from tk_undo import UndoManager
from tk_object_manager import ObjectManager
from tk_snapping import SnappingManager
from tk_canvas import MapCanvas
from tk_tools import (
    PanTool, ZoomClickTool, PointTool, LineTool, PolygonTool,
    SelectTool, DeleteTool, EditGeomTool,
)
from tk_image_overlay import ImageOverlayManager
from tk_left_panel import LeftPanel
from tk_attrs_panel import AttrsPanel
from tk_toolbar import Toolbar
from tk_project_manager import ProjectManager
from geometry import centroid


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
        self.overlay_mgr = ImageOverlayManager(self.canvas, status_cb=self.status.show)
        self.overlay_mgr.image_loaded.connect(lambda: self.toolbar.activate("overlay"))

        # ── инструменты ───────────────────────────────────────────────────
        self._build_tools()

        # ── тулбар -> переключение инструмента ───────────────────────────
        self.toolbar.tool_changed.connect(self._on_tool_changed)

        # ── левая панель <-> obj_mgr/canvas ──────────────────────────────
        self.left_panel.item_clicked.connect(self._on_left_panel_item_clicked)
        self.left_panel.floor_visibility.connect(self._on_floor_visibility)

        # ── панель атрибутов -> obj_mgr ───────────────────────────────────
        self.attrs_panel.attrs_saved.connect(
            lambda obj_id, attrs: self.obj_mgr.save_attrs(
                obj_id, self._selected_geom_type, attrs))
        self._selected_geom_type = "Point"

        # ── проект ────────────────────────────────────────────────────────
        self.proj_mgr = ProjectManager(
            self.root, self.obj_mgr, self.left_panel, self.status,
            on_project_loaded=self._refresh_canvas)
        self.left_panel.file_open_requested.connect(self.proj_mgr.open_file_from_panel)
        self.left_panel.file_remove_requested.connect(self.proj_mgr.remove_file_from_panel)
        self.left_panel.file_delete_requested.connect(self.proj_mgr.delete_file_from_disk)

        self._build_menu()

        self.root.bind("<Control-z>", lambda e: self._undo())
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
        tool_select = SelectTool(self.canvas, self.store)
        tool_delete = DeleteTool(self.canvas, self.store)
        tool_edit_geom = EditGeomTool(self.canvas, self.store, snap_fn=self._snap_fn)

        tool_point.point_created.connect(
            lambda x, y: self.obj_mgr.create_point(x, y))
        tool_line.line_created.connect(
            lambda pts: self.obj_mgr.create_line(pts))
        tool_polygon.polygon_created.connect(
            lambda pts: self.obj_mgr.create_polygon(pts))
        tool_delete.object_deleted.connect(
            lambda obj_id, gt: self.obj_mgr.delete(obj_id, gt))
        tool_select.object_selected.connect(self._on_object_selected)
        tool_edit_geom.geom_changed.connect(
            lambda obj_id, gt, geom: (
                self._refresh_canvas(),
                self.status.show(f"Геометрия {obj_id} изменена")))

        self.tools = {
            "pan": PanTool(self.canvas),
            "zoom_in": ZoomClickTool(self.canvas, zoom_in=True),
            "zoom_out": ZoomClickTool(self.canvas, zoom_in=False),
            "select": tool_select,
            "point": tool_point,
            "line": tool_line,
            "polygon": tool_polygon,
            "delete": tool_delete,
            "edit_geom": tool_edit_geom,
            "overlay": self.overlay_mgr.tool,
        }
        self._current_tool = None

    def _on_tool_changed(self, name: str):
        if name == "home":
            self.zoom_home()
            return
        if name not in self.tools:
            return
        if self._current_tool is not None:
            self._current_tool.deactivate()
        self._current_tool = self.tools[name]
        self._current_tool.activate()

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
        })

    def _on_object_created(self, obj_id, geom_type, floor):
        self.left_panel.add_item(obj_id, geom_type, floor)
        self._refresh_canvas()
        self.status.show(f"Создан {obj_id}", timeout_ms=3000)

    def _on_object_deleted(self, obj_id, geom_type):
        self.left_panel.remove_item(obj_id)
        self._refresh_canvas()
        self.status.show(f"Удалён {obj_id}. Ctrl+Z — отменить")

    def _on_object_updated(self, obj_id, geom_type, attrs):
        self._refresh_canvas()
        self.status.show(f"Сохранено: {obj_id}")

    def _on_cleared(self):
        self.left_panel.clear()
        self._refresh_canvas()

    def _on_object_selected(self, obj_id, geom_type, attrs):
        self._selected_geom_type = geom_type
        self.attrs_panel.load_object(obj_id, geom_type, attrs)
        self.left_panel.select_item(obj_id)
        self.status.show(f"Выбран: {obj_id}", timeout_ms=3000)

    def _on_left_panel_item_clicked(self, obj_id: str):
        obj = next((o for o in self.obj_mgr.get_all() if o["id"] == obj_id), None)
        if obj is None:
            return
        feature = self.obj_mgr.select(obj_id, obj["geom_type"])
        if feature is None:
            return
        cx, cy = centroid(obj["geom_type"], (
            [feature["geometry"]] if obj["geom_type"] == "Point"
            else feature["geometry"]))
        self.canvas.set_view(cx, cy, meters_per_pixel=self.canvas.meters_per_pixel)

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
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "cache", "tiles")


def main(tile_cache_dir: str = None):
    root = tkinter.Tk()
    app = MainWindow(
        root, tile_cache_dir=tile_cache_dir or _default_tile_cache_dir())
    app.auto_load_last()
    root.mainloop()


if __name__ == "__main__":
    main()
