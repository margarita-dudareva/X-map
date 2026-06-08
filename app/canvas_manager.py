"""Управление картой: подложка, навигация, координаты."""
import os

from qgis.core import (
    QgsProject, QgsRasterLayer, QgsRectangle,
    QgsCoordinateReferenceSystem, QgsCoordinateTransform
)
from qgis.PyQt.QtCore import QPoint
from qgis.gui import QgsMapCanvas, QgsMapToolPan, QgsMapToolZoom, QgsSnapIndicator


class CanvasManager:
    """Отвечает за подложку, навигацию и координаты на карте."""

    def __init__(self, canvas: QgsMapCanvas, coord_label):
        self.canvas = canvas
        self.coord_label = coord_label
        self.basemap_layer = None
        self._snap_indicator = QgsSnapIndicator(canvas)

        canvas.xyCoordinates.connect(self._on_mouse_move)
        canvas.xyCoordinates.connect(self._on_snap_indicator)

    def load_basemap(self):
        cache_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "cache", "tiles"
        )
        os.makedirs(cache_dir, exist_ok=True)

        uri = (
            "type=xyz"
            "&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png"
            "&zmax=19&zmin=0&crs=EPSG:3857"
            "&tilePixelRatio=2"
            f"&cache={cache_dir}"
        )
        self.basemap_layer = QgsRasterLayer(uri, "OpenStreetMap", "wms")
        if not self.basemap_layer.isValid():
            print("Ошибка загрузки подложки")
            return False

        QgsProject.instance().addMapLayer(self.basemap_layer)
        crs = QgsCoordinateReferenceSystem("EPSG:3857")
        QgsProject.instance().setCrs(crs)
        self.canvas.setDestinationCrs(crs)
        self.zoom_home()
        print("Подложка загружена OK")
        return True

    def zoom_home(self):
        extent = QgsRectangle(4150000, 7490000, 4200000, 7530000)
        self.canvas.setExtent(extent)
        self.canvas.refresh()

    def update_layers(self, layers: list):
        """Обновляет список слоёв на канвасе."""
        self.canvas.setLayers(layers + [self.basemap_layer])
        self.canvas.refresh()

    def _on_mouse_move(self, point):
        crs_3857 = QgsCoordinateReferenceSystem("EPSG:3857")
        crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
        transform = QgsCoordinateTransform(
            crs_3857, crs_4326, QgsProject.instance())
        pt = transform.transform(point)
        self.coord_label.setText(
            f"Lon: {pt.x():.5f}  Lat: {pt.y():.5f}")

    def _on_snap_indicator(self, point):
        pixel = self.canvas.getCoordinateTransform().transform(point)
        qpoint = QPoint(int(pixel.x()), int(pixel.y()))
        snapped = self.canvas.snappingUtils().snapToMap(qpoint)
        self._snap_indicator.setMatch(snapped)