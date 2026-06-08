from qgis.gui import QgsMapTool
from qgis.core import QgsPointXY
from qgis.PyQt.QtCore import pyqtSignal


class PointTool(QgsMapTool):
    """Инструмент создания точек по клику на карте."""

    # Сигнал: отправляет координаты клика
    point_created = pyqtSignal(float, float)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas

    def canvasReleaseEvent(self, event):
        # Получаем координаты клика в системе карты (EPSG:3857)
        point = self.toMapCoordinates(event.pos())
        self.point_created.emit(point.x(), point.y())