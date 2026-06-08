import sys
import os
from qgis.core import (
    QgsApplication, QgsProject,
    QgsRasterLayer, QgsRectangle,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform, QgsPointXY
)

QgsApplication.setPrefixPath(r"C:\OSGeo4W\apps\qgis-ltr", True)
qgs = QgsApplication([], False)
qgs.initQgis()

from qgis.PyQt.QtWidgets import (
    QApplication, QMainWindow, QWidget,
    QVBoxLayout, QHBoxLayout, QToolBar, QAction,
    QStatusBar, QLabel, QListWidget, QListWidgetItem,
    QSplitter, QFrame, QMenuBar, QMenu, QFileDialog,
    QMessageBox
)
from qgis.PyQt.QtCore import Qt
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsMapToolZoom

from layers import (
    create_point_layer, add_point_to_layer, apply_color_to_feature,
    create_line_layer, add_line_to_layer,
    create_polygon_layer, add_polygon_to_layer
)
from tools import PointTool, SelectTool, LineTool, PolygonTool, DeleteTool
from attrs_panel import AttrsPanel
from storage import (
    save_layer_to_geojson, save_manifest,
    load_project, get_last_project, save_recent_project,
    get_recent_projects, open_project_dir, load_geojson_file,
    get_project_dir, get_floor_dir
)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Indoor Mapping Tool")
        self.setMinimumSize(1280, 800)

        self._point_counter = 0
        self._current_floor = 1
        self._objects = []
        self._current_project_dir = None

        # Центральный виджет
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        splitter = QSplitter(Qt.Horizontal)
        main_layout.addWidget(splitter)

        self._build_left_panel(splitter)

        self.canvas = QgsMapCanvas()
        self.canvas.setCanvasColor(Qt.white)
        self.canvas.enableAntiAliasing(True)
        splitter.addWidget(self.canvas)

        self.attrs_panel = AttrsPanel()
        self.attrs_panel.attrs_saved.connect(self._on_attrs_saved)
        splitter.addWidget(self.attrs_panel)

        splitter.setSizes([220, 840, 240])
        splitter.setHandleWidth(1)

        # Строка состояния
        self.status = QStatusBar()
        self.setStatusBar(self.status)
        self.coord_label = QLabel("Координаты: —")
        self.status.addWidget(self.coord_label)
        self.obj_count_label = QLabel("Объектов: 0")
        self.status.addWidget(self.obj_count_label)
        self.mode_label = QLabel("  Режим: Просмотр  ")
        self.mode_label.setStyleSheet(
            "background:#EAF3DE; color:#3B6D11;"
            "border-radius:3px; padding:2px 6px;")
        self.status.addPermanentWidget(self.mode_label)

        # Инструменты
        self.tool_pan = QgsMapToolPan(self.canvas)
        self.tool_zoom_in = QgsMapToolZoom(self.canvas, False)
        self.tool_zoom_out = QgsMapToolZoom(self.canvas, True)
        self.tool_point = PointTool(self.canvas)
        self.tool_point.point_created.connect(self._on_point_created)
        self.tool_select = SelectTool(self.canvas, lambda: self.point_layer)
        self.tool_select.object_selected.connect(self._on_object_selected)
        self.tool_line = LineTool(self.canvas)
        self.tool_line.line_created.connect(self._on_line_created)
        self.tool_polygon = PolygonTool(self.canvas)
        self.tool_polygon.polygon_created.connect(self._on_polygon_created)
        self.tool_delete = DeleteTool(
            self.canvas,
            lambda: {
                "point":   self.point_layer,
                "line":    self.line_layer,
                "polygon": self.polygon_layer
            }
        )
        self.tool_delete.object_deleted.connect(self._on_object_deleted)

        # История для Ctrl+Z
        self._undo_stack = []

        # Меню и тулбар
        self._build_menu()
        self._build_toolbar()

        # Подложка и слой точек
        self._load_basemap()
        self.point_layer = create_point_layer("points_floor_1")
        # Слои линий и полигонов
        self.line_layer = create_line_layer("lines_floor_1")
        QgsProject.instance().addMapLayer(self.line_layer)
        self.polygon_layer = create_polygon_layer("polygons_floor_1")
        QgsProject.instance().addMapLayer(self.polygon_layer)
        self._line_counter = 0
        self._poly_counter = 0
        QgsProject.instance().addMapLayer(self.point_layer)
        self._update_canvas_layers()

        self.canvas.xyCoordinates.connect(self._on_mouse_move)
        self.canvas.xyCoordinates.connect(self._on_snap_indicator)
        self.canvas.setMapTool(self.tool_pan)

        self._setup_snapping()
        # Ctrl+Z — отмена
        from qgis.PyQt.QtWidgets import QShortcut
        from qgis.PyQt.QtGui import QKeySequence
        undo_shortcut = QShortcut(QKeySequence("Ctrl+Z"), self)
        undo_shortcut.activated.connect(self._undo)

        # Загружаем последний проект
        self._auto_load_last_project()

    def _build_menu(self):
        menubar = self.menuBar()

        # Меню Файл
        file_menu = menubar.addMenu("Файл")

        act_new = QAction("Новый проект", self)
        act_new.setShortcut("Ctrl+N")
        act_new.triggered.connect(self._new_project)
        file_menu.addAction(act_new)

        act_open = QAction("Открыть папку проекта...", self)
        act_open.setShortcut("Ctrl+O")
        act_open.triggered.connect(self._open_project_dialog)
        file_menu.addAction(act_open)

        act_open_file = QAction("Открыть GeoJSON файл...", self)
        act_open_file.triggered.connect(self._open_geojson_dialog)
        file_menu.addAction(act_open_file)

        file_menu.addSeparator()

        act_save = QAction("Сохранить", self)
        act_save.setShortcut("Ctrl+S")
        act_save.triggered.connect(self._save_project)
        file_menu.addAction(act_save)

        file_menu.addSeparator()

        # Недавние проекты
        self.recent_menu = QMenu("Недавние проекты", self)
        file_menu.addMenu(self.recent_menu)
        self._update_recent_menu()

    def _update_recent_menu(self):
        """Обновляет список недавних проектов в меню."""
        self.recent_menu.clear()
        recent = get_recent_projects()
        if not recent:
            act = QAction("Нет недавних проектов", self)
            act.setEnabled(False)
            self.recent_menu.addAction(act)
            return
        for path in recent:
            name = os.path.basename(path)
            act = QAction(f"{name}  ({path})", self)
            act.triggered.connect(
                lambda checked, p=path: self._load_project_from_dir(p))
            self.recent_menu.addAction(act)

    def _build_left_panel(self, parent):
        panel = QFrame()
        panel.setFrameShape(QFrame.StyledPanel)
        panel.setMinimumWidth(180)
        panel.setMaximumWidth(300)
        panel.setStyleSheet("background:#faf9f6;")

        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QLabel("  Объекты")
        header.setFixedHeight(34)
        header.setStyleSheet(
            "background:#f0efeb; font-weight:bold; font-size:13px;"
            "border-bottom:1px solid #ddd;")
        layout.addWidget(header)

        self.obj_list = QListWidget()
        self.obj_list.setStyleSheet("""
            QListWidget { border:none; font-size:12px; }
            QListWidget::item { padding:5px 8px; border-bottom:1px solid #eee; }
            QListWidget::item:selected { background:#E6F1FB; color:#0C447C; }
            QListWidget::item:hover { background:#f0efeb; }
        """)
        self.obj_list.itemClicked.connect(self._on_list_item_clicked)
        layout.addWidget(self.obj_list)

        self.panel_count = QLabel("  0 объектов")
        self.panel_count.setFixedHeight(24)
        self.panel_count.setStyleSheet(
            "background:#f0efeb; font-size:11px; color:#888;"
            "border-top:1px solid #ddd;")
        layout.addWidget(self.panel_count)

        parent.addWidget(panel)

    def _build_toolbar(self):
        toolbar = QToolBar("Инструменты")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)

        self.act_pan = QAction("✋ Перемещение", self)
        self.act_pan.setCheckable(True)
        self.act_pan.setChecked(True)
        self.act_pan.setShortcut("P")
        self.act_pan.triggered.connect(
            lambda: self._set_tool(self.tool_pan, self.act_pan))

        self.act_zoom_in = QAction("🔍+ Приблизить", self)
        self.act_zoom_in.setCheckable(True)
        self.act_zoom_in.setShortcut("+")
        self.act_zoom_in.triggered.connect(
            lambda: self._set_tool(self.tool_zoom_in, self.act_zoom_in))

        self.act_zoom_out = QAction("🔍− Отдалить", self)
        self.act_zoom_out.setCheckable(True)
        self.act_zoom_out.setShortcut("-")
        self.act_zoom_out.triggered.connect(
            lambda: self._set_tool(self.tool_zoom_out, self.act_zoom_out))

        act_home = QAction("🏠 По умолчанию", self)
        act_home.setShortcut("Home")
        act_home.triggered.connect(self._zoom_home)

        self.act_select = QAction("↖ Выбор", self)
        self.act_select.setCheckable(True)
        self.act_select.setShortcut("S")
        self.act_select.triggered.connect(
            lambda: self._set_tool(self.tool_select, self.act_select))

        self.act_point = QAction("📍 Точка", self)
        self.act_point.setCheckable(True)
        self.act_point.setShortcut("T")
        self.act_point.triggered.connect(
            lambda: self._set_tool(self.tool_point, self.act_point))
        
        self.act_line = QAction("〰 Линия", self)
        self.act_line.setCheckable(True)
        self.act_line.setShortcut("L")
        self.act_line.triggered.connect(
            lambda: self._set_tool(self.tool_line, self.act_line))

        self.act_polygon = QAction("⬡ Полигон", self)
        self.act_polygon.setCheckable(True)
        self.act_polygon.setShortcut("G")
        self.act_polygon.triggered.connect(
            lambda: self._set_tool(self.tool_polygon, self.act_polygon))

        for act in [self.act_pan, self.act_zoom_in, self.act_zoom_out,
                    act_home, None, self.act_select, self.act_point,
                    self.act_line, self.act_polygon]:
            if act is None:
                toolbar.addSeparator()
            else:
                toolbar.addAction(act)

        self.act_delete = QAction("🗑 Удалить", self)
        self.act_delete.setCheckable(True)
        self.act_delete.setShortcut("D")
        self.act_delete.triggered.connect(
            lambda: self._set_tool(self.tool_delete, self.act_delete))

        for act in [self.act_pan, self.act_zoom_in, self.act_zoom_out,
                    act_home, None, self.act_select, self.act_point,
                    self.act_line, self.act_polygon, self.act_delete]:
            if act is None:
                toolbar.addSeparator()
            else:
                toolbar.addAction(act)

        self.toolbar_actions = [
            self.act_pan, self.act_zoom_in, self.act_zoom_out,
            self.act_select, self.act_point,
            self.act_line, self.act_polygon, self.act_delete
        ]

    def _set_tool(self, tool, action):
        for act in self.toolbar_actions:
            act.setChecked(False)
        action.setChecked(True)
        self.canvas.setMapTool(tool)

    def _zoom_home(self):
        extent = QgsRectangle(4150000, 7490000, 4200000, 7530000)
        self.canvas.setExtent(extent)
        self.canvas.refresh()

    def _load_basemap(self):
        import tempfile

        # Папка кэша тайлов
        cache_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "cache", "tiles"
        )
        os.makedirs(cache_dir, exist_ok=True)

        # OSM с увеличенным разрешением
        uri = (
            "type=xyz"
            "&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png"
            "&zmax=19"
            "&zmin=0"
            "&crs=EPSG:3857"
            "&tilePixelRatio=2"
            f"&cache={cache_dir}"
        )

        self.basemap_layer = QgsRasterLayer(uri, "OpenStreetMap", "wms")
        if not self.basemap_layer.isValid():
            print("Ошибка загрузки подложки")
            return
        QgsProject.instance().addMapLayer(self.basemap_layer)
        crs = QgsCoordinateReferenceSystem("EPSG:3857")
        QgsProject.instance().setCrs(crs)
        self.canvas.setDestinationCrs(crs)
        extent = QgsRectangle(4150000, 7490000, 4200000, 7530000)
        self.canvas.setExtent(extent)
        print("Подложка загружена OK")

    def _update_canvas_layers(self):
        self.canvas.setLayers([
            self.point_layer,
            self.line_layer,
            self.polygon_layer,
            self.basemap_layer
        ])
        self.canvas.refresh()
        self._refresh_snapping()

    def _auto_load_last_project(self):
        """Автоматически загружает последний проект."""
        last = get_last_project()
        if last and os.path.exists(last):
            self._load_project_from_dir(last)
        else:
            # Пробуем дефолтную папку data/
            default = get_project_dir()
            if os.path.exists(os.path.join(default, "project.json")):
                self._load_project_from_dir(default)

    def _load_project_from_dir(self, project_dir: str):
        """Загружает проект из указанной папки."""
        manifest = open_project_dir(project_dir)
        if not manifest:
            self.status.showMessage(
                f"Не найден project.json в {project_dir}", 4000)
            return

        self._clear_objects()
        self._current_project_dir = project_dir

        for layer_info in manifest.get("layers", []):
            filepath = os.path.join(project_dir, layer_info["file"])
            data = load_geojson_file(filepath)
            if not data:
                continue
            layer_type = layer_info.get("type", "points")
            floor = layer_info.get("floor", 1)
            self._load_features_from_geojson(data, floor, layer_type)

        save_recent_project(project_dir)
        self._update_recent_menu()

        name = manifest.get("name", os.path.basename(project_dir))
        self.setWindowTitle(f"Indoor Mapping Tool — {name}")
        self.status.showMessage(f"Проект загружен: {name}", 4000)

    def _load_features_from_geojson(self, data: dict, floor: int):
        """Добавляет объекты из GeoJSON данных в слой."""
        crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
        crs_3857 = QgsCoordinateReferenceSystem("EPSG:3857")
        transform = QgsCoordinateTransform(
            crs_4326, crs_3857, QgsProject.instance())

        for feature in data.get("features", []):
            props = feature.get("properties", {})
            coords = feature.get("geometry", {}).get("coordinates", [])
            if not coords:
                continue

            pt = transform.transform(QgsPointXY(coords[0], coords[1]))
            obj_id = props.get("id", f"P-{self._point_counter + 1:03d}")

            add_point_to_layer(
                self.point_layer, pt.x(), pt.y(),
                obj_id=obj_id, floor=floor)

            # Восстанавливаем атрибуты
            self.point_layer.startEditing()
            
    def _load_features_from_geojson(self, data: dict,
                                     floor: int, layer_type: str = "points"):
        """Добавляет объекты из GeoJSON в нужный слой."""
        crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
        crs_3857 = QgsCoordinateReferenceSystem("EPSG:3857")
        transform = QgsCoordinateTransform(
            crs_4326, crs_3857, QgsProject.instance())

        for feature in data.get("features", []):
            props = feature.get("properties", {})
            geom = feature.get("geometry", {})
            geom_type = geom.get("type", "")
            coords = geom.get("coordinates", [])
            if not coords:
                continue

            obj_id = props.get("id", "")

            if geom_type == "Point":
                pt = transform.transform(
                    QgsPointXY(coords[0], coords[1]))
                add_point_to_layer(
                    self.point_layer, pt.x(), pt.y(),
                    obj_id=obj_id, floor=floor)
                self._restore_attrs(
                    self.point_layer, obj_id, props,
                    ["name", "type", "color"])
                self._point_counter += 1
                self._objects.append({
                    "id": obj_id, "x": pt.x(), "y": pt.y(),
                    "floor": floor, "geom_type": "Point"
                })
                item = QListWidgetItem(
                    f"📍 {obj_id}  (эт. {floor})")

            elif geom_type == "LineString":
                points = [
                    transform.transform(QgsPointXY(c[0], c[1]))
                    for c in coords
                ]
                add_line_to_layer(
                    self.line_layer, points,
                    obj_id=obj_id, floor=floor)
                self._restore_attrs(
                    self.line_layer, obj_id, props,
                    ["name", "type", "width", "color", "stroke_width"])
                self._line_counter += 1
                self._objects.append({
                    "id": obj_id, "floor": floor,
                    "geom_type": "Line"
                })
                item = QListWidgetItem(
                    f"〰 {obj_id}  (эт. {floor})")

            elif geom_type == "Polygon":
                rings = coords[0]
                points = [
                    transform.transform(QgsPointXY(c[0], c[1]))
                    for c in rings
                ]
                add_polygon_to_layer(
                    self.polygon_layer, points,
                    obj_id=obj_id, floor=floor)
                self._restore_attrs(
                    self.polygon_layer, obj_id, props,
                    ["name", "type", "area", "color", "stroke_width"])
                self._poly_counter += 1
                self._objects.append({
                    "id": obj_id, "floor": floor,
                    "geom_type": "Polygon"
                })
                item = QListWidgetItem(
                    f"⬡ {obj_id}  (эт. {floor})")
            else:
                continue

            item.setData(Qt.UserRole, obj_id)
            self.obj_list.addItem(item)

        count = len(self._objects)
        self.obj_count_label.setText(f"Объектов: {count}")
        self.panel_count.setText(f"  {count} объектов")

        # Обновляем стили после загрузки
        from layers import apply_color_to_feature
        apply_color_to_feature(self.line_layer, "", 1.5)
        apply_color_to_feature(self.polygon_layer, "", 1.5)
        self.point_layer.triggerRepaint()

    def _restore_attrs(self, layer, obj_id: str,
                        props: dict, fields: list):
        """Восстанавливает атрибуты объекта из словаря props."""
        layer.startEditing()
        for feature in layer.getFeatures():
            if feature["id"] == obj_id:
                for field in fields:
                    idx = layer.fields().indexOf(field)
                    if idx >= 0 and field in props:
                        layer.changeAttributeValue(
                            feature.id(), idx, props[field])
                break
        layer.commitChanges()

    def _clear_objects(self):
        """Очищает все объекты."""
        self._objects = []
        self._point_counter = 0
        self.obj_list.clear()
        self.obj_count_label.setText("Объектов: 0")
        self.panel_count.setText("  0 объектов")

        # Очищаем слой
        self.point_layer.startEditing()
        self.point_layer.selectAll()
        self.point_layer.deleteSelectedFeatures()
        self.point_layer.commitChanges()
        self.point_layer.triggerRepaint()
        self.attrs_panel._show_placeholder()

    def _new_project(self):
        """Создаёт новый пустой проект."""
        reply = QMessageBox.question(
            self, "Новый проект",
            "Создать новый проект? Несохранённые изменения будут потеряны.",
            QMessageBox.Yes | QMessageBox.No)
        if reply == QMessageBox.Yes:
            self._clear_objects()
            self._current_project_dir = None
            self.setWindowTitle("Indoor Mapping Tool — Новый проект")
            self.status.showMessage("Новый проект создан", 3000)

    def _open_project_dialog(self):
        """Диалог выбора папки проекта."""
        folder = QFileDialog.getExistingDirectory(
            self, "Выберите папку проекта",
            os.path.expanduser("~"))
        if folder:
            self._load_project_from_dir(folder)

    def _open_geojson_dialog(self):
        """Диалог выбора конкретного GeoJSON файла."""
        filepath, _ = QFileDialog.getOpenFileName(
            self, "Открыть GeoJSON файл",
            os.path.expanduser("~"),
            "GeoJSON файлы (*.geojson);;Все файлы (*)")
        if filepath:
            data = load_geojson_file(filepath)
            if data:
                self._load_features_from_geojson(
                    data, floor=self._current_floor)
                self.status.showMessage(
                    f"Загружен файл: {os.path.basename(filepath)}", 4000)
            else:
                self.status.showMessage("Ошибка загрузки файла", 3000)

    def _save_project(self):
        """Сохраняет все слои проекта."""
        project_dir = self._current_project_dir or get_project_dir()
        os.makedirs(project_dir, exist_ok=True)

        layers_info = []
        saved_ok = True

        # Сохраняем все три слоя
        for layer, layer_name in [
            (self.point_layer,   "points"),
            (self.line_layer,    "lines"),
            (self.polygon_layer, "polygons"),
        ]:
            path = save_layer_to_geojson(
                layer, floor=self._current_floor,
                layer_name=layer_name)
            if path:
                layers_info.append({
                    "name": layer_name,
                    "floor": self._current_floor,
                    "file": f"floor_{self._current_floor}/{layer_name}.geojson",
                    "type": layer_name
                })
            else:
                saved_ok = False

        if saved_ok:
            save_manifest("Мой проект", layers_info)
            save_recent_project(project_dir)
            self._update_recent_menu()
            self.status.showMessage(
                f"Проект сохранён → {project_dir}", 5000)
        else:
            self.status.showMessage("Ошибка сохранения!", 3000)

    def _on_point_created(self, x: float, y: float):
        self._point_counter += 1
        obj_id = f"P-{self._point_counter:03d}"

        add_point_to_layer(
            self.point_layer, x, y,
            obj_id=obj_id, floor=self._current_floor)

        self._objects.append({
            "id": obj_id, "x": x, "y": y,
            "floor": self._current_floor, "geom_type": "Point"
        })

        # Сохраняем для Ctrl+Z
        self._undo_stack.append({
            "action": "create",
            "obj_id": obj_id,
            "geom_type": "Point"
        })

        item = QListWidgetItem(
            f"📍 {obj_id}  (эт. {self._current_floor})")
        item.setData(Qt.UserRole, obj_id)
        self.obj_list.addItem(item)

        count = len(self._objects)
        self.obj_count_label.setText(f"Объектов: {count}")
        self.panel_count.setText(f"  {count} объектов")
        self.status.showMessage(f"Создана точка {obj_id}", 3000)

        item = QListWidgetItem(
            f"📍 {obj_id}  (эт. {self._current_floor})")
        item.setData(Qt.UserRole, obj_id)
        self.obj_list.addItem(item)

        count = len(self._objects)
        self.obj_count_label.setText(f"Объектов: {count}")
        self.panel_count.setText(f"  {count} объектов")
        self.status.showMessage(f"Создана точка {obj_id}", 3000)
        self._refresh_snapping()

    def _on_list_item_clicked(self, item):
        obj_id = item.data(Qt.UserRole)
        obj = next((o for o in self._objects if o["id"] == obj_id), None)
        if obj:
            current_extent = self.canvas.extent()
            half_w = current_extent.width() / 2
            half_h = current_extent.height() / 2

            # Для точек — центрируем по координатам
            if "x" in obj and "y" in obj:
                new_extent = QgsRectangle(
                    obj["x"] - half_w, obj["y"] - half_h,
                    obj["x"] + half_w, obj["y"] + half_h)
                self.canvas.setExtent(new_extent)
                self.canvas.refresh()

            # Открываем атрибуты
            geom_type = obj.get("geom_type", "Point")
            layer = self._get_layer_by_type(geom_type)
            if layer:
                for feature in layer.getFeatures():
                    if feature["id"] == obj_id:
                        attrs = {
                            field.name(): feature[field.name()]
                            for field in layer.fields()
                        }
                        self.attrs_panel.load_object(
                            obj_id, geom_type, attrs)
                        break

            self.status.showMessage(f"Выбран объект: {obj_id}", 3000)

    def _get_layer_by_type(self, geom_type: str):
        if geom_type == "Point":
            return self.point_layer
        elif geom_type == "Line":
            return self.line_layer
        elif geom_type == "Polygon":
            return self.polygon_layer
        return None       

    def _on_object_selected(self, obj_id: str, attrs: dict):
        self.attrs_panel.load_object(obj_id, "Point", attrs)
        for i in range(self.obj_list.count()):
            item = self.obj_list.item(i)
            if item.data(Qt.UserRole) == obj_id:
                self.obj_list.setCurrentItem(item)
                break
        self.status.showMessage(f"Выбран: {obj_id}", 3000)

    def _on_attrs_saved(self, obj_id: str, attrs: dict):
        obj = next((o for o in self._objects if o["id"] == obj_id), None)
        if not obj:
            return
        geom_type = obj.get("geom_type", "Point")
        layer = self._get_layer_by_type(geom_type)
        if not layer:
            return

        try:
            layer.startEditing()
            for feature in layer.getFeatures():
                if feature["id"] == obj_id:
                    for field, value in attrs.items():
                        idx = layer.fields().indexOf(field)
                        if idx >= 0:
                            field_type = layer.fields().field(idx).type()
                            from qgis.PyQt.QtCore import QVariant
                            if field_type == QVariant.Int:
                                try:
                                    value = int(value)
                                except (ValueError, TypeError):
                                    value = 0
                            elif field_type == QVariant.Double:
                                try:
                                    value = float(value)
                                except (ValueError, TypeError):
                                    value = 0.0
                            layer.changeAttributeValue(
                                feature.id(), idx, value)
                    break
            layer.commitChanges()
        except Exception as e:
            print(f"Ошибка сохранения атрибутов: {e}")
            layer.rollBack()

        try:
            stroke_width = float(attrs.get("stroke_width", 1.5) or 1.5)
        except (TypeError, ValueError):
            stroke_width = 1.5
        apply_color_to_feature(layer, attrs.get("color", ""), stroke_width)
        self.canvas.clearCache()
        self.canvas.refresh()

        new_id = attrs.get("id", obj_id)
        for o in self._objects:
            if o["id"] == obj_id:
                o.update(attrs)
                o["id"] = new_id
                break

        for i in range(self.obj_list.count()):
            item = self.obj_list.item(i)
            if item.data(Qt.UserRole) == obj_id:
                floor = attrs.get("floor", 1)
                icon = "📍" if geom_type == "Point" else \
                       "〰" if geom_type == "Line" else "⬡"
                item.setText(f"{icon} {new_id}  (эт. {floor})")
                item.setData(Qt.UserRole, new_id)
                break

        self.attrs_panel.header.setText(f"  Атрибуты  —  {new_id}")
        self.attrs_panel._obj_id = new_id
        self.status.showMessage(
            f"Атрибуты объекта {new_id} сохранены", 3000)

    def _on_mouse_move(self, point):
        crs_3857 = QgsCoordinateReferenceSystem("EPSG:3857")
        crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
        transform = QgsCoordinateTransform(
            crs_3857, crs_4326, QgsProject.instance())
        pt = transform.transform(point)
        self.coord_label.setText(
            f"Lon: {pt.x():.5f}  Lat: {pt.y():.5f}")
        

    def _on_line_created(self, points: list):
        self._line_counter += 1
        obj_id = f"L-{self._line_counter:03d}"
        add_line_to_layer(
            self.line_layer, points,
            obj_id=obj_id, floor=self._current_floor)
        self._objects.append({
            "id": obj_id, "floor": self._current_floor,
            "geom_type": "Line"
        })

        # Сохраняем для Ctrl+Z
        self._undo_stack.append({
            "action": "create",
            "obj_id": obj_id,
            "geom_type": "Line"
        })

        item = QListWidgetItem(
            f"〰 {obj_id}  (эт. {self._current_floor})")
        item.setData(Qt.UserRole, obj_id)
        self.obj_list.addItem(item)
        count = len(self._objects)
        self.obj_count_label.setText(f"Объектов: {count}")
        self.panel_count.setText(f"  {count} объектов")
        self.status.showMessage(f"Создана линия {obj_id}", 3000)
        self._refresh_snapping()

    def _on_polygon_created(self, points: list):
        self._poly_counter += 1
        obj_id = f"O-{self._poly_counter:03d}"
        add_polygon_to_layer(
            self.polygon_layer, points,
            obj_id=obj_id, floor=self._current_floor)
        self._objects.append({
            "id": obj_id, "floor": self._current_floor,
            "geom_type": "Polygon"
        })

        # Сохраняем для Ctrl+Z
        self._undo_stack.append({
            "action": "create",
            "obj_id": obj_id,
            "geom_type": "Polygon"
        })

        item = QListWidgetItem(
            f"⬡ {obj_id}  (эт. {self._current_floor})")
        item.setData(Qt.UserRole, obj_id)
        self.obj_list.addItem(item)
        count = len(self._objects)
        self.obj_count_label.setText(f"Объектов: {count}")
        self.panel_count.setText(f"  {count} объектов")
        self.status.showMessage(f"Создан полигон {obj_id}", 3000)
        self._refresh_snapping()


    def _on_object_deleted(self, obj_id: str, geom_type: str):
        """Удаляет объект из слоя и списка."""
        layer = self._get_layer_by_type(geom_type)
        if not layer:
            return

        # Сохраняем для отмены
        snapshot = None
        layer.startEditing()
        for feature in layer.getFeatures():
            if feature["id"] == obj_id:
                snapshot = {
                    "obj_id": obj_id,
                    "geom_type": geom_type,
                    "geom_wkt": feature.geometry().asWkt(),
                    "attrs": {
                        field.name(): feature[field.name()]
                        for field in layer.fields()
                    }
                }
                layer.deleteFeature(feature.id())
                break
        layer.commitChanges()
        layer.triggerRepaint()

        if snapshot:
            snapshot["action"] = "delete"
            self._undo_stack.append(snapshot)

        # Убираем из списка
        for i in range(self.obj_list.count()):
            item = self.obj_list.item(i)
            if item.data(Qt.UserRole) == obj_id:
                self.obj_list.takeItem(i)
                break

        self._objects = [
            o for o in self._objects if o["id"] != obj_id]

        count = len(self._objects)
        self.obj_count_label.setText(f"Объектов: {count}")
        self.panel_count.setText(f"  {count} объектов")
        self.attrs_panel._show_placeholder()
        self.status.showMessage(
            f"Удалён объект {obj_id}. Ctrl+Z — отменить", 4000)

    def _undo(self):
        """Отменяет последнее действие (создание или удаление)."""
        if not self._undo_stack:
            self.status.showMessage("Нечего отменять", 2000)
            return

        snapshot = self._undo_stack.pop()
        action = snapshot.get("action", "delete")
        obj_id = snapshot["obj_id"]
        geom_type = snapshot["geom_type"]
        layer = self._get_layer_by_type(geom_type)
        if not layer:
            return

        if action == "create":
            # Отменяем создание — удаляем объект
            layer.startEditing()
            for feature in layer.getFeatures():
                if feature["id"] == obj_id:
                    layer.deleteFeature(feature.id())
                    break
            layer.commitChanges()
            layer.triggerRepaint()

            for i in range(self.obj_list.count()):
                item = self.obj_list.item(i)
                if item.data(Qt.UserRole) == obj_id:
                    self.obj_list.takeItem(i)
                    break

            self._objects = [
                o for o in self._objects if o["id"] != obj_id]
            self.status.showMessage(
                f"Отменено создание {obj_id}", 3000)

        elif action == "delete":
            # Отменяем удаление — восстанавливаем объект
            from qgis.core import QgsGeometry, QgsFeature
            attrs = snapshot["attrs"]
            feature = QgsFeature(layer.fields())
            feature.setGeometry(
                QgsGeometry.fromWkt(snapshot["geom_wkt"]))
            for field, value in attrs.items():
                idx = layer.fields().indexOf(field)
                if idx >= 0:
                    feature.setAttribute(field, value)

            layer.dataProvider().addFeatures([feature])
            layer.updateExtents()
            layer.triggerRepaint()

            floor = attrs.get("floor", 1)
            icon = "📍" if geom_type == "Point" else \
                   "〰" if geom_type == "Line" else "⬡"
            item = QListWidgetItem(
                f"{icon} {obj_id}  (эт. {floor})")
            item.setData(Qt.UserRole, obj_id)
            self.obj_list.addItem(item)

            self._objects.append({
                "id": obj_id, "floor": floor,
                "geom_type": geom_type
            })
            self.status.showMessage(
                f"Восстановлен объект {obj_id}", 3000)

        count = len(self._objects)
        self.obj_count_label.setText(f"Объектов: {count}")
        self.panel_count.setText(f"  {count} объектов")

    def _setup_snapping(self):
        """Настраивает прилипание к вершинам объектов."""
        from qgis.core import (
            QgsSnappingConfig, QgsSnappingUtils,
            QgsTolerance
        )

        snapping_utils = self.canvas.snappingUtils()

        config = QgsSnappingConfig()
        config.setEnabled(True)
        config.setMode(QgsSnappingConfig.AllLayers)
        config.setType(QgsSnappingConfig.VertexAndSegment)
        config.setTolerance(12)
        config.setUnits(QgsTolerance.Pixels)
        config.setIntersectionSnapping(True)

        snapping_utils.setConfig(config)
        QgsProject.instance().setSnappingConfig(config)

        print("Прилипание настроено OK")

        # Визуальный маркер прилипания
        from qgis.gui import QgsSnapIndicator
        self._snap_indicator = QgsSnapIndicator(self.canvas)

    def _on_snap_indicator(self, point):
        """Обновляет визуальный маркер прилипания."""
        from qgis.core import QgsPointXY
        from qgis.PyQt.QtCore import QPoint
        # Конвертируем координаты карты в пиксели
        pixel = self.canvas.getCoordinateTransform().transform(point)
        qpoint = QPoint(int(pixel.x()), int(pixel.y()))
        snapped = self.canvas.snappingUtils().snapToMap(qpoint)
        self._snap_indicator.setMatch(snapped)

    def _refresh_snapping(self):
        from qgis.core import QgsSnappingConfig, QgsTolerance

        config = QgsSnappingConfig()
        config.setEnabled(True)
        config.setMode(QgsSnappingConfig.AllLayers)
        config.setType(QgsSnappingConfig.VertexAndSegment)
        config.setTolerance(12)
        config.setUnits(QgsTolerance.Pixels)
        config.setIntersectionSnapping(True)

        QgsProject.instance().setSnappingConfig(config)

        snapping_utils = self.canvas.snappingUtils()
        snapping_utils.setConfig(config)
        snapping_utils.setMapSettings(self.canvas.mapSettings())
        snapping_utils.clearAllLocators()

def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()