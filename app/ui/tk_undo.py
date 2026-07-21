"""История отмены действий (Ctrl+Z) для нового стека на feature_store.

Замена app/undo.py для Tkinter-приложения: геометрия в снапшоте — обычные
координаты (без WKT/QgsGeometry), восстановление — через
feature_store.FeatureStore.add_raw. Старый app/undo.py трогать нельзя —
им пользуется живое QGIS-приложение (см. object_manager.py).
"""


class UndoManager:
    """Стек отмены: хранит создания и удаления объектов."""

    def __init__(self, max_size: int = 50):
        self._stack = []
        self._max_size = max_size

    def push_create(self, obj_id: str, geom_type: str):
        self._push({"action": "create", "obj_id": obj_id, "geom_type": geom_type})

    def push_delete(self, obj_id: str, geom_type: str, geometry, attrs: dict):
        self._push({
            "action": "delete", "obj_id": obj_id, "geom_type": geom_type,
            "geometry": geometry, "attrs": dict(attrs),
        })

    def _push(self, entry: dict):
        self._stack.append(entry)
        if len(self._stack) > self._max_size:
            self._stack.pop(0)

    def pop(self):
        return self._stack.pop() if self._stack else None

    def is_empty(self) -> bool:
        return len(self._stack) == 0

    def restore_to_store(self, snapshot: dict, store) -> dict:
        """Восстанавливает удалённую фичу в FeatureStore."""
        feature = {"geometry": snapshot["geometry"],
                   "attrs": dict(snapshot["attrs"])}
        store.add_raw(snapshot["geom_type"], feature)
        return feature
