import glob
import os
import sys

from qgis.core import QgsApplication, QgsProject


def _setup_qgis():
    """Настраивает пути QGIS для текущей платформы.
    Prefix можно переопределить переменной окружения QGIS_PREFIX_PATH."""
    env_prefix = os.environ.get("QGIS_PREFIX_PATH")
    if env_prefix:
        QgsApplication.setPrefixPath(env_prefix, True)
    elif sys.platform == "win32":
        QgsApplication.setPrefixPath(r"C:\OSGeo4W\apps\qgis-ltr", True)
    elif sys.platform == "darwin":
        apps = sorted(glob.glob("/Applications/QGIS*.app"))
        if not apps:
            sys.exit("QGIS не найден в /Applications. "
                     "Установите: brew install --cask qgis")
        app = apps[0]
        QgsApplication.setPrefixPath(app + "/Contents/MacOS", True)

        # Провайдеры данных (ogr, wms и т.д.) лежат в PlugIns/qgis
        plugins = app + "/Contents/PlugIns/qgis"
        if os.path.isdir(plugins):
            QgsApplication.setPluginPath(plugins)

        # proj.db и данные GDAL: раскладка отличается в QGIS 3.x и 4.x
        for proj in (app + "/Contents/Resources/qgis/proj",
                     app + "/Contents/Resources/proj"):
            if os.path.isdir(proj):
                os.environ.setdefault("PROJ_LIB", proj)
                os.environ.setdefault("PROJ_DATA", proj)
                break
        for gdal in (app + "/Contents/Resources/qgis/gdal",
                     app + "/Contents/Resources/gdal"):
            if os.path.isdir(gdal):
                os.environ.setdefault("GDAL_DATA", gdal)
                break
    else:
        QgsApplication.setPrefixPath("/usr", True)  # linux


_setup_qgis()
qgs = QgsApplication([], True)  # True — GUI-режим, экземпляр один на всё приложение
qgs.initQgis()

from qgis.PyQt.QtWidgets import (
    QApplication, QMainWindow, QWidget,
    QHBoxLayout, QSplitter, QStatusBar, QLabel,
    QAction, QMenu, QShortcut
)
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QKeySequence
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsMapToolZoom

from layers import (
    create_point_layer, create_line_layer, create_polygon_layer
)
from tools import PointTool, SelectTool, LineTool, PolygonTool, DeleteTool, EditGeomTool
from attrs_panel import AttrsPanel
from canvas_manager import CanvasManager
from snapping import SnappingManager
from undo import UndoManager
from left_panel import LeftPanel
from toolbar import AppToolbar
from object_manager import ObjectManager
from project_manager import ProjectManager


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Indoor Mapping Tool")
        self.setMinimumSize(1280, 800)

        # ── Центральный виджет ────────────────────────────────────────────────
        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter)

        self.left_panel  = LeftPanel()
        self.canvas      = QgsMapCanvas()
        self.attrs_panel = AttrsPanel()

        self.canvas.setCanvasColor(Qt.GlobalColor.white)
        self.canvas.enableAntiAliasing(True)

        splitter.addWidget(self.left_panel)
        splitter.addWidget(self.canvas)
        splitter.addWidget(self.attrs_panel)
        splitter.setSizes([220, 840, 240])
        splitter.setHandleWidth(1)

        # ── Строка состояния ──────────────────────────────────────────────────
        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.coord_label = QLabel("Координаты: —")
        self.obj_count_label = QLabel("Объектов: 0")
        self.mode_label = QLabel("  Режим: Просмотр  ")
        self.mode_label.setStyleSheet(
            "background:#EAF3DE; color:#3B6D11;"
            "border-radius:3px; padding:2px 6px;")
        self.status.addWidget(self.coord_label)
        self.status.addWidget(self.obj_count_label)
        self.status.addPermanentWidget(self.mode_label)

        # ── Менеджеры ─────────────────────────────────────────────────────────
        self.canvas_mgr  = CanvasManager(self.canvas, self.coord_label)
        self.snapping_mgr = SnappingManager(self.canvas)
        self.undo_mgr    = UndoManager()

        # ── Слои ──────────────────────────────────────────────────────────────
        self.point_layer   = create_point_layer("points_floor_1")
        self.line_layer    = create_line_layer("lines_floor_1")
        self.polygon_layer = create_polygon_layer("polygons_floor_1")
        for layer in [self.point_layer, self.line_layer, self.polygon_layer]:
            QgsProject.instance().addMapLayer(layer)

        # ── Менеджер объектов ─────────────────────────────────────────────────
        self.obj_mgr = ObjectManager(
            self.point_layer, self.line_layer, self.polygon_layer,
            self.left_panel, self.attrs_panel,
            self.undo_mgr, self.snapping_mgr,
            self.canvas, self.status
        )
        self.left_panel.item_clicked.connect(self.obj_mgr.select)
        self.attrs_panel.attrs_saved.connect(self.obj_mgr.save_attrs)
        self.left_panel.floor_visibility.connect(self.obj_mgr.set_floor_visibility)

        # ── Инструменты ───────────────────────────────────────────────────────
        tool_point   = PointTool(self.canvas)
        tool_select = SelectTool(
            self.canvas,
            lambda: {
                "point":   self.point_layer,
                "line":    self.line_layer,
                "polygon": self.polygon_layer
            }
        )
        tool_line    = LineTool(self.canvas)
        tool_polygon = PolygonTool(self.canvas)
        tool_delete  = DeleteTool(
            self.canvas,
            lambda: {"point": self.point_layer,
                     "line":  self.line_layer,
                     "polygon": self.polygon_layer}
        )
        tool_edit_geom = EditGeomTool(
            self.canvas,
            lambda: {"point":   self.point_layer,
                     "line":    self.line_layer,
                     "polygon": self.polygon_layer}
        )
        tool_edit_geom.geom_changed.connect(
            lambda obj_id, gt, geom:
                self.status.showMessage(
                    f"Геометрия {obj_id} изменена", 3000))

        tool_point.point_created.connect(self.obj_mgr.create_point)
        tool_line.line_created.connect(self.obj_mgr.create_line)
        tool_polygon.polygon_created.connect(self.obj_mgr.create_polygon)
        tool_delete.object_deleted.connect(self.obj_mgr.delete)
        tool_select.object_selected.connect(
            lambda obj_id, geom_type, attrs: (
                self.attrs_panel.load_object(obj_id, geom_type, attrs),
                self.left_panel.select_item(obj_id),
                self.status.showMessage(f"Выбран: {obj_id}", 3000)
            ))

        tool_map = {
            "pan":      QgsMapToolPan(self.canvas),
            "zoom_in":  QgsMapToolZoom(self.canvas, False),
            "zoom_out": QgsMapToolZoom(self.canvas, True),
            "select":   tool_select,
            "point":    tool_point,
            "line":     tool_line,
            "polygon":  tool_polygon,
            "delete":   tool_delete,
            "edit_geom": tool_edit_geom,
        }

        # ── Тулбар и меню ─────────────────────────────────────────────────────
        app_toolbar = AppToolbar(self)

        def on_tool(name):
            if name == "home":
                self.canvas_mgr.zoom_home()
            elif name in tool_map:
                self.canvas.setMapTool(tool_map[name])

        app_toolbar.tool_changed.connect(on_tool)

        # ── Менеджер проектов ─────────────────────────────────────────────────
        self.proj_mgr = ProjectManager(self, self.obj_mgr, self.status)
        self._build_menu()

        # ── Подложка, прилипание, Ctrl+Z ──────────────────────────────────────
        self.canvas_mgr.load_basemap()
        self.canvas_mgr.update_layers([
            self.point_layer, self.line_layer, self.polygon_layer])
        self.canvas.setMapTool(tool_map["pan"])
        self.snapping_mgr.setup()

        QShortcut(QKeySequence("Ctrl+Z"), self).activated.connect(
            self.obj_mgr.undo)

        # Обновление счётчика объектов
        self.obj_mgr.count  # через сигнал в ObjectManager не нужен —
        # left_panel уже показывает счётчик; дублируем в статусбар:
        original_register = self.obj_mgr._register

        def register_and_count(*a, **kw):
            original_register(*a, **kw)
            self.obj_count_label.setText(
                f"Объектов: {self.obj_mgr.count()}")

        self.obj_mgr._register = register_and_count

        self.proj_mgr.auto_load_last()

    def _build_menu(self):
        menubar = self.menuBar()
        file_menu = menubar.addMenu("Файл")

        for label, shortcut, slot in [
            ("Новый проект",            "Ctrl+N", self.proj_mgr.new_project),
            ("Открыть папку проекта...","Ctrl+O", self.proj_mgr.open_dialog),
            ("Открыть GeoJSON файл...", None,     self.proj_mgr.open_geojson_dialog),
            ("Импорт плана (распознавание)...", None,
                                                  self.proj_mgr.import_plan_dialog),
            (None, None, None),
            ("Сохранить",               "Ctrl+S", self.proj_mgr.save),
            (None, None, None),
        ]:
            if label is None:
                file_menu.addSeparator()
            else:
                act = QAction(label, self)
                if shortcut:
                    act.setShortcut(shortcut)
                act.triggered.connect(slot)
                file_menu.addAction(act)

        self.proj_mgr.build_recent_menu(file_menu)


def main():
    # qgs (QgsApplication) уже создан на уровне модуля — второй
    # QApplication приводит к падению при выходе
    window = MainWindow()
    window.show()
    exit_code = qgs.exec()
    qgs.exitQgis()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()