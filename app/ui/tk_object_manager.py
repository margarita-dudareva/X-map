"""Управление объектами карты поверх feature_store — замена
object_manager.py для нового (без qgis) стека.

В отличие от старого ObjectManager, не держит ссылок на конкретные
виджеты (left_panel/attrs_panel/canvas) — сообщает об изменениях через
events.Signal, а виджеты (когда появятся в tk_app.py) сами подписываются.
Геометрию при редактировании вершин обновляет сам EditGeomTool напрямую в
store — сюда прилетает только create/delete/attrs/undo/выбор/загрузка.
"""
from core.events import Signal


class ObjectManager:
    def __init__(self, store, undo_mgr):
        self.store = store
        self.undo_mgr = undo_mgr
        self.current_floor = 1

        self._point_counter = 0
        self._line_counter = 0
        self._poly_counter = 0

        self.object_created = Signal()   # obj_id, geom_type, floor
        self.object_deleted = Signal()   # obj_id, geom_type
        self.object_updated = Signal()   # obj_id, geom_type, attrs
        self.selection_changed = Signal()  # obj_id, geom_type, attrs, geometry
        self.cleared = Signal()

    # ─── создание ────────────────────────────────────────────────────────

    def create_point(self, x: float, y: float) -> str:
        self._point_counter += 1
        obj_id = f"P-{self._point_counter:03d}"
        self.store.add("Point", (x, y), obj_id=obj_id, floor=self.current_floor)
        self._after_create(obj_id, "Point")
        return obj_id

    def create_line(self, points: list) -> str:
        self._line_counter += 1
        obj_id = f"L-{self._line_counter:03d}"
        self.store.add("Line", list(points), obj_id=obj_id, floor=self.current_floor)
        self._after_create(obj_id, "Line")
        return obj_id

    def create_polygon(self, points: list) -> str:
        self._poly_counter += 1
        obj_id = f"O-{self._poly_counter:03d}"
        self.store.add("Polygon", list(points), obj_id=obj_id, floor=self.current_floor)
        self._after_create(obj_id, "Polygon")
        return obj_id

    def _after_create(self, obj_id: str, geom_type: str):
        self.undo_mgr.push_create(obj_id, geom_type)
        self.object_created.emit(obj_id, geom_type, self.current_floor)

    # ─── удаление ────────────────────────────────────────────────────────

    def delete(self, obj_id: str, geom_type: str):
        feature = self.store.find(geom_type, obj_id)
        if feature is None:
            return
        self.undo_mgr.push_delete(
            obj_id, geom_type, feature["geometry"], feature["attrs"])
        self.store.delete(geom_type, obj_id)
        self.object_deleted.emit(obj_id, geom_type)

    # ─── отмена ──────────────────────────────────────────────────────────

    def undo(self) -> bool:
        snapshot = self.undo_mgr.pop()
        if snapshot is None:
            return False

        if snapshot["action"] == "create":
            self.store.delete(snapshot["geom_type"], snapshot["obj_id"])
            self.object_deleted.emit(snapshot["obj_id"], snapshot["geom_type"])
        elif snapshot["action"] == "delete":
            self.undo_mgr.restore_to_store(snapshot, self.store)
            floor = snapshot["attrs"].get("floor", 1)
            self.object_created.emit(snapshot["obj_id"], snapshot["geom_type"], floor)
        return True

    # ─── выбор/атрибуты ──────────────────────────────────────────────────

    def select(self, obj_id: str, geom_type: str):
        feature = self.store.find(geom_type, obj_id)
        if feature is None:
            return None
        self.selection_changed.emit(
            obj_id, geom_type, dict(feature["attrs"]), feature["geometry"])
        return feature

    def save_attrs(self, obj_id: str, geom_type: str, attrs: dict):
        feature = self.store.set_attrs(geom_type, obj_id, attrs)
        if feature is None:
            return
        self.object_updated.emit(
            feature["attrs"]["id"], geom_type, dict(feature["attrs"]))

    # ─── загрузка/очистка ────────────────────────────────────────────────

    def load_features(self, parsed_features: list, floor: int):
        """parsed_features — результат geojson_io.parse_features():
        [(geom_type, geometry, properties), ...]."""
        for geom_type, geometry, props in parsed_features:
            obj_id = props.get("id") or self._next_id(geom_type)
            actual_floor = props.get("floor", floor)
            attrs = dict(props)
            attrs["id"] = obj_id
            attrs["floor"] = actual_floor
            self.store.add_raw(geom_type, {"geometry": geometry, "attrs": attrs})
            self._bump_counter(geom_type)
            self.object_created.emit(obj_id, geom_type, actual_floor)

    def _next_id(self, geom_type: str) -> str:
        prefix = {"Point": "P", "Line": "L", "Polygon": "O"}[geom_type]
        counter = {"Point": self._point_counter, "Line": self._line_counter,
                   "Polygon": self._poly_counter}[geom_type] + 1
        return f"{prefix}-{counter:03d}"

    def _bump_counter(self, geom_type: str):
        if geom_type == "Point":
            self._point_counter += 1
        elif geom_type == "Line":
            self._line_counter += 1
        elif geom_type == "Polygon":
            self._poly_counter += 1

    def clear(self):
        self.store.clear()
        self._point_counter = self._line_counter = self._poly_counter = 0
        self.cleared.emit()

    def count(self) -> int:
        return self.store.count()

    def get_all(self) -> list:
        return [
            {"id": feature["attrs"]["id"],
             "floor": feature["attrs"].get("floor", 1),
             "geom_type": geom_type}
            for geom_type in ("Point", "Line", "Polygon")
            for feature in self.store.get_all(geom_type)
        ]
