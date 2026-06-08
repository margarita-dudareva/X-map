"""Управление прилипанием (snapping)."""

from qgis.core import QgsSnappingConfig, QgsTolerance, QgsProject
from qgis.gui import QgsMapCanvas


class SnappingManager:
    """Настраивает и обновляет прилипание к объектам."""

    def __init__(self, canvas: QgsMapCanvas):
        self.canvas = canvas

    def setup(self):
        """Первоначальная настройка прилипания."""
        self._apply_config()
        print("Прилипание настроено OK")

    def refresh(self):
        """Обновляет индекс прилипания после изменения слоёв."""
        self._apply_config()
        snapping_utils = self.canvas.snappingUtils()
        snapping_utils.setMapSettings(self.canvas.mapSettings())
        snapping_utils.clearAllLocators()

    def _apply_config(self):
        config = QgsSnappingConfig()
        config.setEnabled(True)
        config.setMode(QgsSnappingConfig.AllLayers)
        config.setType(QgsSnappingConfig.VertexAndSegment)
        config.setTolerance(12)
        config.setUnits(QgsTolerance.Pixels)
        config.setIntersectionSnapping(True)

        QgsProject.instance().setSnappingConfig(config)
        self.canvas.snappingUtils().setConfig(config)