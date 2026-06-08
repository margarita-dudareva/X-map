"""История отмены действий (Ctrl+Z)."""

from qgis.core import QgsGeometry, QgsFeature


class UndoManager:
    """Стек отмены: хранит создания и удаления объектов."""

    def __init__(self, max_size: int = 50):
        self._stack = []
        self._max_size = max_size

    def push_create(self, obj_id: str, geom_type: str):
        """Записывает создание объекта."""
        self._stack.append({
            "action": "create",
            "obj_id": obj_id,
            "geom_type": geom_type
        })
        if len(self._stack) > self._max_size:
            self._stack.pop(0)

    def push_delete(self, obj_id: str, geom_type: str,
                    geom_wkt: str, attrs: dict):
        """Записывает удаление объекта."""
        self._stack.append({
            "action": "delete",
            "obj_id": obj_id,
            "geom_type": geom_type,
            "geom_wkt": geom_wkt,
            "attrs": attrs
        })
        if len(self._stack) > self._max_size:
            self._stack.pop(0)

    def pop(self) -> dict | None:
        """Возвращает последнее действие и удаляет его из стека."""
        return self._stack.pop() if self._stack else None

    def is_empty(self) -> bool:
        return len(self._stack) == 0

    def restore_to_layer(self, snapshot: dict, layer) -> QgsFeature:
        """Восстанавливает объект из snapshot в слой."""
        feature = QgsFeature(layer.fields())
        feature.setGeometry(QgsGeometry.fromWkt(snapshot["geom_wkt"]))
        for field, value in snapshot["attrs"].items():
            idx = layer.fields().indexOf(field)
            if idx >= 0:
                feature.setAttribute(field, value)
        layer.dataProvider().addFeatures([feature])
        layer.updateExtents()
        layer.triggerRepaint()
        return feature