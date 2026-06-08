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
        if event.button() == Qt.LeftButton:
            point = self.toMapCoordinates(event.pos())
            self.point_created.emit(point.x(), point.y())


class SelectTool(QgsMapTool):
    """Инструмент выбора объекта двойным кликом."""
    object_selected = pyqtSignal(str, dict)

    def __init__(self, canvas, point_layer_getter):
        super().__init__(canvas)
        self.canvas = canvas
        self.get_layer = point_layer_getter

    def canvasDoubleClickEvent(self, event):
        point = self.toMapCoordinates(event.pos())
        layer = self.get_layer()
        if not layer:
            return

        radius = self.canvas.mapUnitsPerPixel() * 15
        search_rect = QgsRectangle(
            point.x() - radius, point.y() - radius,
            point.x() + radius, point.y() + radius)

        for feature in layer.getFeatures():
            geom = feature.geometry()
            if geom and search_rect.contains(geom.asPoint()):
                attrs = {
                    field.name(): feature[field.name()]
                    for field in layer.fields()
                }
                self.object_selected.emit(feature["id"], attrs)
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
        self._rubber_preview.setLineStyle(Qt.DashLine)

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
        if event.button() == Qt.LeftButton:
            self._points.append(point)
            self._rubber.addPoint(point)
        elif event.button() == Qt.RightButton:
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
        if event.key() == Qt.Key_Escape:
            self._reset()
        elif event.key() == Qt.Key_Return:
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
        self._rubber_preview.setLineStyle(Qt.DashLine)

        # Замыкающая линия — от курсора до первой точки
        self._rubber_close = QgsRubberBand(
            canvas, QgsWkbTypes.LineGeometry)
        self._rubber_close.setColor(QColor("#185FA5"))
        self._rubber_close.setWidth(1)
        self._rubber_close.setLineStyle(Qt.DotLine)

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
        if event.button() == Qt.LeftButton:
            self._points.append(point)
            self._rubber.addPoint(point)
        elif event.button() == Qt.RightButton:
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
        if event.key() == Qt.Key_Escape:
            self._reset()
        elif event.key() == Qt.Key_Return:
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
        if event.button() != Qt.LeftButton:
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