"""Хранилище объектов карты: замена QgsVectorLayer/QgsFeature.

Слой — просто список фич в памяти, фича — {"geometry": ..., "attrs": {...}}.
Геометрия: Point -> (x, y); Line/Polygon -> список (x, y) (полигон без
дыр, как и раньше). Схема полей — как в старых layers.py/qgis-слоях, чтобы
сохранить формат GeoJSON и attrs-панель без изменений.
"""
from __future__ import annotations

SCHEMAS = {
    "Point":    ["id", "floor", "name", "type", "color"],
    "Line":     ["id", "floor", "name", "type", "width", "color", "stroke_width"],
    "Polygon":  ["id", "floor", "name", "type", "area", "color", "stroke_width"],
    # Связь (3.2.5): направленная линия между двумя точками. geometry —
    # [(x, y), (x, y)] координаты from/to, снятые в момент создания (как у
    # Line) — при перемещении исходной точки стрелка сама не переезжает.
    # bidirectional — можно ли пройти в обе стороны или только from -> to.
    # По умолчанию True (двунаправленный путь) — большинство связей между
    # помещениями проходимы в обе стороны, однонаправленные — исключение,
    # которое включают вручную.
    "Relation": ["id", "floor", "from", "to", "bidirectional",
                 "name", "type", "color", "stroke_width"],
}

_DEFAULTS = {
    "id": "", "floor": 1, "name": "", "type": "", "color": "",
    "width": 0.0, "stroke_width": 1.5, "area": 0.0,
    "from": "", "to": "", "bidirectional": True,
}


class FeatureStore:
    """Хранит фичи трёх типов геометрии, сгруппированные отдельно."""

    def __init__(self):
        self._features = {geom_type: [] for geom_type in SCHEMAS}

    def fields(self, geom_type: str) -> list:
        return list(SCHEMAS[geom_type])

    def add(self, geom_type: str, geometry, obj_id: str,
            floor: int = 1, **extra_attrs) -> dict:
        attrs = {f: _DEFAULTS.get(f, "") for f in SCHEMAS[geom_type]}
        attrs["id"] = obj_id
        attrs["floor"] = floor
        attrs.update(extra_attrs)
        feature = {"geometry": geometry, "attrs": attrs}
        self._features[geom_type].append(feature)
        return feature

    def add_raw(self, geom_type: str, feature: dict) -> dict:
        """Добавляет уже готовую фичу (например, восстановление после undo
        или загрузка из GeoJSON) без применения дефолтов схемы."""
        self._features[geom_type].append(feature)
        return feature

    def get_all(self, geom_type: str) -> list:
        return self._features[geom_type]

    def all_features(self, geom_type: str) -> list:
        """Все фичи типа без какой-либо фильтрации. У обычного store то же,
        что get_all; подклассы (LayeredStore) в get_all фильтруют, а
        сохранению/счётчикам id нужны ВСЕ объекты."""
        return self._features[geom_type]

    def find(self, geom_type: str, obj_id: str) -> dict | None:
        return next((f for f in self._features[geom_type]
                     if f["attrs"]["id"] == obj_id), None)

    def delete(self, geom_type: str, obj_id: str) -> dict | None:
        feats = self._features[geom_type]
        for i, f in enumerate(feats):
            if f["attrs"]["id"] == obj_id:
                return feats.pop(i)
        return None

    def set_geometry(self, geom_type: str, obj_id: str, geometry) -> dict | None:
        f = self.find(geom_type, obj_id)
        if f is not None:
            f["geometry"] = geometry
        return f

    def set_attrs(self, geom_type: str, obj_id: str, attrs: dict) -> dict | None:
        f = self.find(geom_type, obj_id)
        if f is not None:
            f["attrs"].update(attrs)
        return f

    def clear(self, geom_type: str = None):
        if geom_type is not None:
            self._features[geom_type] = []
        else:
            for gt in self._features:
                self._features[gt] = []

    def count(self, geom_type: str = None) -> int:
        if geom_type is not None:
            return len(self._features[geom_type])
        return sum(len(f) for f in self._features.values())

    def search(self, query: str) -> list:
        """Ищет фичи всех типов по id, name или любому другому атрибуту
        (регистронезависимая подстрока). Возвращает [(geom_type, obj_id),
        ...] — сначала совпадения по id, потом по name, потом по остальным
        атрибутам; внутри группы — в порядке добавления. Каждый объект
        попадает в результат не больше одного раза, даже если совпал
        сразу по нескольким полям."""
        needle = query.strip().lower()
        if not needle:
            return []
        by_id, by_name, by_other = [], [], []
        for geom_type in self._features:
            for feature in self._features[geom_type]:
                attrs = feature["attrs"]
                key = (geom_type, attrs.get("id", ""))
                if needle in str(attrs.get("id", "")).lower():
                    by_id.append(key)
                elif needle in str(attrs.get("name", "") or "").lower():
                    by_name.append(key)
                elif any(needle in str(value).lower()
                         for field, value in attrs.items()
                         if field not in ("id", "name")):
                    by_other.append(key)
        return by_id + by_name + by_other
