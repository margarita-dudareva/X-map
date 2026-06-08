from qgis.gui import QgsMapTool
from qgis.core import QgsRectangle
from qgis.PyQt.QtCore import pyqtSignal, Qt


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