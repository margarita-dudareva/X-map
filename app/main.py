import sys
from qgis.core import (
    QgsApplication, QgsProject,
    QgsRasterLayer, QgsRectangle,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform
)
from storage import save_layer_to_geojson, save_manifest

QgsApplication.setPrefixPath(r"C:\OSGeo4W\apps\qgis-ltr", True)
qgs = QgsApplication([], False)
qgs.initQgis()

from qgis.PyQt.QtWidgets import (
    QApplication, QMainWindow, QWidget,
    QVBoxLayout, QHBoxLayout, QToolBar, QAction,
    QStatusBar, QLabel, QListWidget, QListWidgetItem,
    QSplitter, QFrame
)
from qgis.PyQt.QtCore import Qt
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsMapToolZoom

from layers import create_point_layer, add_point_to_layer
from tools import PointTool, SelectTool
from attrs_panel import AttrsPanel


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Indoor Mapping Tool")
        self.setMinimumSize(1280, 800)

        self._point_counter = 0
        self._current_floor = 1
        self._objects = []

        # Центральный виджет
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        splitter = QSplitter(Qt.Horizontal)
        main_layout.addWidget(splitter)

        # Левая панель
        self._build_left_panel(splitter)

        # Канвас карты
        self.canvas = QgsMapCanvas()
        self.canvas.setCanvasColor(Qt.white)
        self.canvas.enableAntiAliasing(True)
        splitter.addWidget(self.canvas)

        # Правая панель атрибутов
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

        # Инструменты навигации
        self.tool_pan = QgsMapToolPan(self.canvas)
        self.tool_zoom_in = QgsMapToolZoom(self.canvas, False)
        self.tool_zoom_out = QgsMapToolZoom(self.canvas, True)

        # Инструмент создания точек
        self.tool_point = PointTool(self.canvas)
        self.tool_point.point_created.connect(self._on_point_created)

        # Инструмент выбора
        self.tool_select = SelectTool(
            self.canvas, lambda: self.point_layer)
        self.tool_select.object_selected.connect(self._on_object_selected)

        # Панель инструментов
        self._build_toolbar()

        # Подложка
        self._load_basemap()

        # Слой точек
        self.point_layer = create_point_layer("points_floor_1")
        QgsProject.instance().addMapLayer(self.point_layer)
        self._update_canvas_layers()

        # Сигналы
        self.canvas.xyCoordinates.connect(self._on_mouse_move)
        self.canvas.setMapTool(self.tool_pan)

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
        

        act_save = QAction("💾 Сохранить", self)
        act_save.setShortcut("Ctrl+S")
        act_save.triggered.connect(self._save_project)
        toolbar.addAction(act_save)

        for act in [self.act_pan, self.act_zoom_in, self.act_zoom_out,
                    act_home, None, self.act_select, self.act_point]:
            if act is None:
                toolbar.addSeparator()
            else:
                toolbar.addAction(act)

        self.toolbar_actions = [
            self.act_pan, self.act_zoom_in, self.act_zoom_out,
            self.act_select, self.act_point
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
        uri = (
            "type=xyz"
            "&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png"
            "&zmax=19&zmin=0&crs=EPSG:3857"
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
        self.canvas.setLayers([self.point_layer, self.basemap_layer])
        self.canvas.refresh()

    def _on_point_created(self, x: float, y: float):
        self._point_counter += 1
        obj_id = f"P-{self._point_counter:03d}"

        add_point_to_layer(
            self.point_layer, x, y,
            obj_id=obj_id, floor=self._current_floor)

        self._objects.append({
            "id": obj_id, "x": x, "y": y,
            "floor": self._current_floor
        })

        item = QListWidgetItem(f"📍 {obj_id}  (эт. {self._current_floor})")
        item.setData(Qt.UserRole, obj_id)
        self.obj_list.addItem(item)

        count = self._point_counter
        self.obj_count_label.setText(f"Объектов: {count}")
        self.panel_count.setText(f"  {count} объектов")
        self.status.showMessage(f"Создана точка {obj_id}", 3000)

    def _on_list_item_clicked(self, item):
        obj_id = item.data(Qt.UserRole)
        obj = next((o for o in self._objects if o["id"] == obj_id), None)
        if obj:
            current_extent = self.canvas.extent()
            half_w = current_extent.width() / 2
            half_h = current_extent.height() / 2
            new_extent = QgsRectangle(
                obj["x"] - half_w, obj["y"] - half_h,
                obj["x"] + half_w, obj["y"] + half_h)
            self.canvas.setExtent(new_extent)
            self.canvas.refresh()

            # Открываем атрибуты в правой панели
            for feature in self.point_layer.getFeatures():
                if feature["id"] == obj_id:
                    attrs = {
                        field.name(): feature[field.name()]
                        for field in self.point_layer.fields()
                    }
                    self.attrs_panel.load_object(obj_id, "Point", attrs)
                    break

            self.status.showMessage(f"Выбран объект: {obj_id}", 3000)

    def _on_object_selected(self, obj_id: str, attrs: dict):
        """Двойной клик по точке на карте — открыть атрибуты."""
        self.attrs_panel.load_object(obj_id, "Point", attrs)

        # Выделяем в левом списке
        for i in range(self.obj_list.count()):
            item = self.obj_list.item(i)
            if item.data(Qt.UserRole) == obj_id:
                self.obj_list.setCurrentItem(item)
                break

        self.status.showMessage(f"Выбран: {obj_id}", 3000)

    def _on_attrs_saved(self, obj_id: str, attrs: dict):
        layer = self.point_layer
        layer.startEditing()
        for feature in layer.getFeatures():
            if feature["id"] == obj_id:
                for field, value in attrs.items():
                    idx = layer.fields().indexOf(field)
                    if idx >= 0:
                        layer.changeAttributeValue(
                            feature.id(), idx, value)
                break
        layer.commitChanges()

        # Применяем цвет если изменился
        from layers import apply_color_to_feature
        apply_color_to_feature(self.point_layer, obj_id,
                               attrs.get("color", ""))
        layer.triggerRepaint()

        new_id = attrs.get("id", obj_id)
        for obj in self._objects:
            if obj["id"] == obj_id:
                obj.update(attrs)
                break

        # Обновляем подпись в левом списке
        for i in range(self.obj_list.count()):
            item = self.obj_list.item(i)
            if item.data(Qt.UserRole) == obj_id:
                floor = attrs.get("floor", 1)
                item.setText(f"📍 {new_id}  (эт. {floor})")
                item.setData(Qt.UserRole, new_id)
                break

        # Обновляем заголовок правой панели
        self.attrs_panel.header.setText(f"  Атрибуты  —  {new_id}")
        self.attrs_panel._obj_id = new_id

        self.status.showMessage(
            f"Атрибуты объекта {obj_id} сохранены", 3000)

    def _on_mouse_move(self, point):
        crs_3857 = QgsCoordinateReferenceSystem("EPSG:3857")
        crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
        transform = QgsCoordinateTransform(
            crs_3857, crs_4326, QgsProject.instance())
        pt = transform.transform(point)
        self.coord_label.setText(
            f"Lon: {pt.x():.5f}  Lat: {pt.y():.5f}")
        
    def _save_project(self):
        """Сохраняет все объекты в GeoJSON."""
        path = save_layer_to_geojson(
            self.point_layer,
            floor=self._current_floor,
            layer_name="points"
        )
        if path:
            save_manifest("Мой проект", [
                {
                    "name": "points",
                    "floor": self._current_floor,
                    "file": f"floor_{self._current_floor}/points.geojson",
                    "type": "Point"
                }
            ])
            self.status.showMessage(
                f"Проект сохранён → {path}", 5000)
        else:
            self.status.showMessage("Ошибка сохранения!", 3000)


def main():
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()