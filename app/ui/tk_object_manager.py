"""Управление объектами карты поверх feature_store — замена
object_manager.py для нового (без qgis) стека.

В отличие от старого ObjectManager, не держит ссылок на конкретные
виджеты (left_panel/attrs_panel/canvas) — сообщает об изменениях через
events.Signal, а виджеты (когда появятся в tk_app.py) сами подписываются.
Геометрию при редактировании вершин обновляет сам EditGeomTool напрямую в
store — сюда прилетает только create/delete/attrs/undo/выбор/загрузка.
"""
from core.events import Signal
from core.geometry import convex_hull, translate_points

# Смещение дубликата при вставке (Ctrl/Cmd+V) — по X и по Y, в единицах
# карты (метры, EPSG:3857). Небольшое, но заметное на типичном масштабе
# поэтажного плана — копия не ложится точно поверх оригинала.
DUPLICATE_OFFSET = 2.0


class ObjectManager:
    def __init__(self, store, undo_mgr):
        self.store = store
        self.undo_mgr = undo_mgr
        self.current_floor = 1

        self._point_counter = 0
        self._line_counter = 0
        self._poly_counter = 0
        self._relation_counter = 0
        self._clipboard = []  # [{"geom_type", "geometry", "attrs"}, ...]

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

    def create_relation(self, from_id: str, to_id: str) -> str | None:
        """Связь (3.2.5): направленная линия между двумя точками — from_id
        и to_id должны быть id уже существующих Point. geometry снимается
        с их текущих координат один раз, при создании (как у Line)."""
        from_feature = self.store.find("Point", from_id)
        to_feature = self.store.find("Point", to_id)
        if from_feature is None or to_feature is None:
            return None
        self._relation_counter += 1
        obj_id = f"R-{self._relation_counter:03d}"
        self.store.add(
            "Relation", [from_feature["geometry"], to_feature["geometry"]],
            obj_id=obj_id, floor=self.current_floor,
            **{"from": from_id, "to": to_id})
        self._after_create(obj_id, "Relation")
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

    # ─── объединение (мультивыбор) ─────────────────────────────────────────

    def merge(self, items: list) -> str | None:
        """items: [(obj_id, geom_type), ...] — 2+ объектов ОДНОГО типа,
        Line или Polygon (Point/Relation не поддерживаются: у точки нет
        формы, чтобы её с чем-то объединять, а Relation — снимок координат
        двух точек, см. create_relation). Удаляет исходные объекты и
        создаёт один новый на их месте:
        - Line — конкатенация точек в порядке items;
        - Polygon — выпуклая оболочка всех вершин (core.geometry.
          convex_hull) — настоящего union произвольных полигонов (с учётом
          вогнутостей/дыр) в проекте нет, hull — простое и всегда
          корректное (без самопересечений) приближение.

        Возвращает id нового объекта, либо None, если объединить нельзя —
        тогда store не трогается вообще (ничего не удаляется)."""
        if len(items) < 2:
            return None
        geom_types = {gt for _, gt in items}
        if geom_types not in ({"Line"}, {"Polygon"}):
            return None
        geom_type = next(iter(geom_types))

        features = []
        for obj_id, gt in items:
            feature = self.store.find(gt, obj_id)
            if feature is None:
                return None
            features.append(feature)

        all_points = [p for f in features for p in f["geometry"]]
        if geom_type == "Polygon":
            new_geometry = convex_hull(all_points)
            if len(new_geometry) < 3:
                return None
        else:
            new_geometry = all_points

        floor = features[0]["attrs"].get("floor", self.current_floor)
        for obj_id, gt in items:
            self.delete(obj_id, gt)

        prev_floor = self.current_floor
        self.current_floor = floor
        try:
            return (self.create_line(new_geometry) if geom_type == "Line"
                    else self.create_polygon(new_geometry))
        finally:
            self.current_floor = prev_floor

    # ─── дублирование (Ctrl/Cmd+C, Ctrl/Cmd+V) ─────────────────────────────

    COPYABLE_TYPES = ("Point", "Line", "Polygon")
    # Relation не копируется — её geometry жёстко привязана к двум
    # существующим точкам (from_id/to_id, см. create_relation), а не к
    # собственной форме; копия со смещением потеряла бы эту связь и
    # указывала бы на исходные точки с оторванной от них геометрией — тот
    # же довод, что уже исключает Relation из MoveTool/TransformTool.

    def copy_to_clipboard(self, items: list) -> int:
        """items: [(obj_id, geom_type), ...] — снимок геометрии и
        атрибутов (без id) для последующей вставки через
        paste_clipboard(). Возвращает число реально скопированных
        объектов (Relation и отсутствующие id молча пропускаются)."""
        self._clipboard = []
        for obj_id, geom_type in items:
            if geom_type not in self.COPYABLE_TYPES:
                continue
            feature = self.store.find(geom_type, obj_id)
            if feature is None:
                continue
            attrs = dict(feature["attrs"])
            attrs.pop("id", None)
            geometry = (feature["geometry"] if geom_type == "Point"
                        else list(feature["geometry"]))
            self._clipboard.append(
                {"geom_type": geom_type, "geometry": geometry, "attrs": attrs})
        return len(self._clipboard)

    def paste_clipboard(self) -> list:
        """Создаёт по копии каждого элемента буфера — новый id, атрибуты
        как у оригинала, geometry сдвинута на DUPLICATE_OFFSET по X/Y, на
        текущем этаже (self.current_floor — не обязательно том же, что у
        оригинала: скопировать на одном этаже и вставить на другом —
        рабочий сценарий). Каждый повторный Ctrl+V сдвигает ещё на
        DUPLICATE_OFFSET от ПРЕДЫДУЩЕЙ вставки, а не от оригинала — копии
        раскладываются "лесенкой", а не ложатся друг на друга. Возвращает
        [(geom_type, obj_id), ...] новых объектов (пусто, если буфер пуст)."""
        created = []
        for entry in self._clipboard:
            geom_type = entry["geom_type"]
            if geom_type == "Point":
                x, y = entry["geometry"]
                new_geometry = (x + DUPLICATE_OFFSET, y - DUPLICATE_OFFSET)
            else:
                new_geometry = translate_points(
                    entry["geometry"], DUPLICATE_OFFSET, -DUPLICATE_OFFSET)
            entry["geometry"] = new_geometry  # лесенка для следующей вставки

            obj_id = self._next_id(geom_type)
            self._bump_counter(geom_type)
            attrs = dict(entry["attrs"])
            attrs["id"] = obj_id
            attrs["floor"] = self.current_floor
            self.store.add_raw(geom_type, {"geometry": new_geometry, "attrs": attrs})
            self._after_create(obj_id, geom_type)
            created.append((geom_type, obj_id))
        return created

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
        prefix = {"Point": "P", "Line": "L", "Polygon": "O", "Relation": "R"}[geom_type]
        counter = {"Point": self._point_counter, "Line": self._line_counter,
                   "Polygon": self._poly_counter,
                   "Relation": self._relation_counter}[geom_type] + 1
        return f"{prefix}-{counter:03d}"

    def _bump_counter(self, geom_type: str):
        if geom_type == "Point":
            self._point_counter += 1
        elif geom_type == "Line":
            self._line_counter += 1
        elif geom_type == "Polygon":
            self._poly_counter += 1
        elif geom_type == "Relation":
            self._relation_counter += 1

    def sync_counters(self):
        """Выставляет счётчики id по максимальному номеру среди уже
        загруженных объектов. load_features считает объекты, а не номера:
        после удалений (L-001, L-003) следующий id совпал бы с L-003."""
        prefixes = {"Point": "P", "Line": "L", "Polygon": "O", "Relation": "R"}
        maxima = {}
        for geom_type, prefix in prefixes.items():
            top = 0
            for feature in self.store.all_features(geom_type):
                head, _, tail = str(feature["attrs"].get("id", "")).rpartition("-")
                if head == prefix and tail.isdigit():
                    top = max(top, int(tail))
            maxima[geom_type] = top
        self._point_counter = max(self._point_counter, maxima["Point"])
        self._line_counter = max(self._line_counter, maxima["Line"])
        self._poly_counter = max(self._poly_counter, maxima["Polygon"])
        self._relation_counter = max(self._relation_counter, maxima["Relation"])

    def clear(self):
        self.store.clear()
        self._point_counter = self._line_counter = self._poly_counter = 0
        self._relation_counter = 0
        self.cleared.emit()

    def count(self) -> int:
        return self.store.count()

    def get_all(self) -> list:
        return [
            {"id": feature["attrs"]["id"],
             "floor": feature["attrs"].get("floor", 1),
             "geom_type": geom_type}
            for geom_type in ("Point", "Line", "Polygon", "Relation")
            for feature in self.store.get_all(geom_type)
        ]
