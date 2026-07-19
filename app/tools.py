from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.core import (
    QgsRectangle, QgsPointXY, QgsGeometry,
    QgsWkbTypes, QgsProject
)
from qgis.PyQt.QtCore import pyqtSignal, Qt
from qgis.PyQt.QtGui import QColor

class PointTool(QgsMapTool):
    """Инструмент создания точек по клику на карте."""
    point_created = pyqtSignal(float, float)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            point = self.toMapCoordinates(event.pos())
            self.point_created.emit(point.x(), point.y())


class SelectTool(QgsMapTool):
    """Инструмент выбора объекта кликом по карте."""
    object_selected = pyqtSignal(str, str, dict)  # obj_id, geom_type, attrs

    def __init__(self, canvas, layers_getter):
        super().__init__(canvas)
        self.canvas = canvas
        self.get_layers = layers_getter

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = self.toMapCoordinates(event.pos())
        radius = self.canvas.mapUnitsPerPixel() * 15
        search_rect = QgsRectangle(
            point.x() - radius, point.y() - radius,
            point.x() + radius, point.y() + radius)

        layers = self.get_layers()
        type_map = {
            "point":   "Point",
            "line":    "Line",
            "polygon": "Polygon"
        }

        for layer_name, layer in layers.items():
            for feature in layer.getFeatures():
                geom = feature.geometry()
                if not geom:
                    continue
                # Для точек — проверяем попадание в радиус
                if geom.type() == 0:
                    if search_rect.contains(geom.asPoint()):
                        attrs = {
                            f.name(): feature[f.name()]
                            for f in layer.fields()
                        }
                        self.object_selected.emit(
                            feature["id"],
                            type_map[layer_name],
                            attrs)
                        return
                # Для линий и полигонов — проверяем пересечение
                else:
                    if geom.intersects(
                            QgsGeometry.fromRect(search_rect)):
                        attrs = {
                            f.name(): feature[f.name()]
                            for f in layer.fields()
                        }
                        self.object_selected.emit(
                            feature["id"],
                            type_map[layer_name],
                            attrs)
                        return

class LineTool(QgsMapTool):
    """Инструмент создания линий с предпросмотром."""
    line_created = pyqtSignal(list)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self._points = []

        # Зафиксированные отрезки
        self._rubber = QgsRubberBand(
            canvas, QgsWkbTypes.LineGeometry)
        self._rubber.setColor(QColor("#185FA5"))
        self._rubber.setWidth(2)

        # Предпросмотр — линия от последней точки до курсора
        self._rubber_preview = QgsRubberBand(
            canvas, QgsWkbTypes.LineGeometry)
        self._rubber_preview.setColor(QColor("#185FA5"))
        self._rubber_preview.setWidth(1)
        self._rubber_preview.setLineStyle(Qt.PenStyle.DashLine)

    def canvasMoveEvent(self, event):
        if not self._points:
            return
        point = self._snap_point(event)
        self._rubber_preview.reset(QgsWkbTypes.LineGeometry)
        self._rubber_preview.addPoint(self._points[-1])
        self._rubber_preview.addPoint(point)

    def canvasReleaseEvent(self, event):
        # Получаем точку с учётом прилипания
        point = self._snap_point(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._points.append(point)
            self._rubber.addPoint(point)
        elif event.button() == Qt.MouseButton.RightButton:
            if len(self._points) >= 2:
                self.line_created.emit(list(self._points))
            self._reset()

    def _snap_point(self, event) -> QgsPointXY:
        """Возвращает точку с учётом прилипания."""
        snapped = self.canvas.snappingUtils().snapToMap(event.pos())
        if snapped.isValid():
            return snapped.point()
        return self.toMapCoordinates(event.pos())

    def canvasDoubleClickEvent(self, event):
        if len(self._points) >= 2:
            self.line_created.emit(list(self._points))
        self._reset()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._reset()
        elif event.key() == Qt.Key.Key_Return:
            if len(self._points) >= 2:
                self.line_created.emit(list(self._points))
            self._reset()

    def _reset(self):
        self._points = []
        self._rubber.reset(QgsWkbTypes.LineGeometry)
        self._rubber_preview.reset(QgsWkbTypes.LineGeometry)

    def deactivate(self):
        self._reset()
        super().deactivate()


class PolygonTool(QgsMapTool):
    """Инструмент создания полигонов с предпросмотром."""
    polygon_created = pyqtSignal(list)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self._points = []

        # Зафиксированный контур
        self._rubber = QgsRubberBand(
            canvas, QgsWkbTypes.PolygonGeometry)
        self._rubber.setColor(QColor("#185FA5"))
        self._rubber.setFillColor(QColor(24, 95, 165, 40))
        self._rubber.setWidth(2)

        # Предпросмотр — линия от последней точки до курсора
        self._rubber_preview = QgsRubberBand(
            canvas, QgsWkbTypes.LineGeometry)
        self._rubber_preview.setColor(QColor("#185FA5"))
        self._rubber_preview.setWidth(1)
        self._rubber_preview.setLineStyle(Qt.PenStyle.DashLine)

        # Замыкающая линия — от курсора до первой точки
        self._rubber_close = QgsRubberBand(
            canvas, QgsWkbTypes.LineGeometry)
        self._rubber_close.setColor(QColor("#185FA5"))
        self._rubber_close.setWidth(1)
        self._rubber_close.setLineStyle(Qt.PenStyle.DotLine)

    def canvasMoveEvent(self, event):
        if not self._points:
            return
        point = self._snap_point(event)
        self._rubber_preview.reset(QgsWkbTypes.LineGeometry)
        self._rubber_preview.addPoint(self._points[-1])
        self._rubber_preview.addPoint(point)
        if len(self._points) >= 2:
            self._rubber_close.reset(QgsWkbTypes.LineGeometry)
            self._rubber_close.addPoint(point)
            self._rubber_close.addPoint(self._points[0])

    def canvasReleaseEvent(self, event):
        point = self._snap_point(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._points.append(point)
            self._rubber.addPoint(point)
        elif event.button() == Qt.MouseButton.RightButton:
            if len(self._points) >= 3:
                self.polygon_created.emit(list(self._points))
            self._reset()

    def _snap_point(self, event) -> QgsPointXY:
        snapped = self.canvas.snappingUtils().snapToMap(event.pos())
        if snapped.isValid():
            return snapped.point()
        return self.toMapCoordinates(event.pos())

    def canvasDoubleClickEvent(self, event):
        if len(self._points) >= 3:
            self.polygon_created.emit(list(self._points))
        self._reset()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._reset()
        elif event.key() == Qt.Key.Key_Return:
            if len(self._points) >= 3:
                self.polygon_created.emit(list(self._points))
            self._reset()

    def _reset(self):
        self._points = []
        self._rubber.reset(QgsWkbTypes.PolygonGeometry)
        self._rubber_preview.reset(QgsWkbTypes.LineGeometry)
        self._rubber_close.reset(QgsWkbTypes.LineGeometry)

    def deactivate(self):
        self._reset()
        super().deactivate()


class DeleteTool(QgsMapTool):
    """Инструмент удаления объекта по клику."""
    object_deleted = pyqtSignal(str, str)  # obj_id, geom_type

    def __init__(self, canvas, layers_getter):
        super().__init__(canvas)
        self.canvas = canvas
        self.get_layers = layers_getter

    def canvasReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = self.toMapCoordinates(event.pos())
        radius = self.canvas.mapUnitsPerPixel() * 15
        search_rect = QgsRectangle(
            point.x() - radius, point.y() - radius,
            point.x() + radius, point.y() + radius)

        layers = self.get_layers()
        type_map = {
            "point":   "Point",
            "line":    "Line",
            "polygon": "Polygon"
        }
        for layer_name, layer in layers.items():
            for feature in layer.getFeatures():
                geom = feature.geometry()
                if not geom:
                    continue
                # Проверяем попадание в объект
                if (geom.type() == 0 and  # Point
                        search_rect.contains(geom.asPoint())):
                    self.object_deleted.emit(
                        feature["id"], type_map[layer_name])
                    return
                elif geom.type() in (1, 2):  # Line or Polygon
                    if geom.boundingBox().intersects(search_rect):
                        self.object_deleted.emit(
                            feature["id"], type_map[layer_name])
                        return
                    
class EditGeomTool(QgsMapTool):
    """Инструмент редактирования геометрии — перетаскивание вершин."""

    geom_changed = pyqtSignal(str, str, object)  # obj_id, geom_type, новая геометрия

    def __init__(self, canvas, layers_getter):
        super().__init__(canvas)
        self.canvas = canvas
        self.get_layers = layers_getter

        self._selected_feature = None
        self._selected_layer   = None
        self._selected_geom_type = None
        self._vertex_index     = -1
        self._dragging         = False

        # Маркер выбранной вершины
        self._rubber = QgsRubberBand(canvas, QgsWkbTypes.PointGeometry)
        self._rubber.setColor(QColor("#E24B4A"))
        self._rubber.setWidth(8)

        # Предпросмотр изменённой геометрии
        self._preview = QgsRubberBand(canvas, QgsWkbTypes.LineGeometry)
        self._preview.setColor(QColor("#E24B4A"))
        self._preview.setWidth(2)
        self._preview.setLineStyle(Qt.PenStyle.DashLine)

    def canvasPressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        point = self.toMapCoordinates(event.pos())
        radius = self.canvas.mapUnitsPerPixel() * 15

        # Ищем вершину в радиусе клика
        layers = self.get_layers()
        for geom_type, layer in layers.items():
            for feature in layer.getFeatures():
                geom = feature.geometry()
                if not geom:
                    continue
                vertices = list(geom.vertices())
                for i, vertex in enumerate(vertices):
                    if abs(vertex.x() - point.x()) < radius and \
                       abs(vertex.y() - point.y()) < radius:
                        self._selected_feature  = feature
                        self._selected_layer    = layer
                        self._selected_geom_type = geom_type
                        self._vertex_index      = i
                        self._dragging          = True
                        self._preview.reset(QgsWkbTypes.LineGeometry)
                        self._rubber.reset(QgsWkbTypes.PointGeometry)
                        self._rubber.addPoint(
                            QgsPointXY(vertex.x(), vertex.y()))
                        return

    def canvasMoveEvent(self, event):
        if not self._dragging:
            return
        point = self.toMapCoordinates(event.pos())
        snapped = self.canvas.snappingUtils().snapToMap(event.pos())
        if snapped.isValid():
            point = snapped.point()

        # Обновляем маркер вершины
        self._rubber.reset(QgsWkbTypes.PointGeometry)
        self._rubber.addPoint(point)

        # Показываем предпросмотр изменённой геометрии
        if not self._preview:
            return
        geom = self._selected_feature.geometry()
        geom_copy = QgsGeometry(geom)
        geom_copy.moveVertex(point.x(), point.y(), self._vertex_index)
        self._preview.setToGeometry(geom_copy)

    def canvasReleaseEvent(self, event):
        if not self._dragging or event.button() != Qt.MouseButton.LeftButton:
            return
        self._dragging = False
        self._rubber.reset(QgsWkbTypes.PointGeometry)
        self._preview.reset(QgsWkbTypes.LineGeometry)

        point = self.toMapCoordinates(event.pos())
        snapped = self.canvas.snappingUtils().snapToMap(event.pos())
        if snapped.isValid():
            point = snapped.point()

        # Обновляем геометрию
        layer   = self._selected_layer
        feature = self._selected_feature
        geom    = feature.geometry()

        geom.moveVertex(point.x(), point.y(), self._vertex_index)

        layer.startEditing()
        layer.changeGeometry(feature.id(), geom)
        layer.commitChanges()
        layer.triggerRepaint()

        obj_id = feature["id"]
        gt_map = {"point": "Point", "line": "Line", "polygon": "Polygon"}
        geom_type = gt_map.get(self._selected_geom_type, "Point")
        self.geom_changed.emit(obj_id, geom_type, geom)

    def deactivate(self):
        self._rubber.reset(QgsWkbTypes.PointGeometry)
        self._preview.reset(QgsWkbTypes.LineGeometry)
        self._dragging = False
        super().deactivate()