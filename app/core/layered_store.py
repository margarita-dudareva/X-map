"""FeatureStore со слоями — для редактора плана.

Слой — просто имя в attrs["layer"] плюс два флага (visible/locked) в
self.layers. Главная идея: инструменты (tk_tools) обращаются к
store.get_all() — поэтому здесь get_all отдаёт только РЕДАКТИРУЕМЫЕ фичи
(слой видим и не заблокирован), и скрытый/заблокированный слой не
выделяется, не двигается и не удаляется мышкой, а инструменты не надо
переписывать. Для остального есть явные методы:

- visible_features — что рисовать и к чему прилипать (видимые, в т.ч.
  заблокированные: за стены, лежащие под замком, рисовать по-прежнему удобно);
- all_features — вообще всё (сохранение в файл, счётчики id, вписывание вида).
"""
from __future__ import annotations

from .feature_store import FeatureStore

DEFAULT_LAYER = "Основной"


def _copy_geometry(geometry):
    """Point — (x, y); Line/Polygon — список (x, y). Точки приводятся к
    кортежам, чтобы снимки сравнивались независимо от того, list это или tuple."""
    if len(geometry) == 2 and not hasattr(geometry[0], "__len__"):
        return tuple(geometry)
    return [tuple(p) for p in geometry]


class LayeredStore(FeatureStore):
    def __init__(self):
        super().__init__()
        self.layers = {DEFAULT_LAYER: {"visible": True, "locked": False}}
        self.active_layer = DEFAULT_LAYER

    # ─── слои ────────────────────────────────────────────────────────────

    def has_layer(self, name: str) -> bool:
        return name in self.layers

    def add_layer(self, name: str, visible: bool = True, locked: bool = False) -> bool:
        name = name.strip()
        if not name or name in self.layers:
            return False
        self.layers[name] = {"visible": bool(visible), "locked": bool(locked)}
        return True

    def set_flags(self, name: str, visible: bool = None, locked: bool = None):
        layer = self.layers.get(name)
        if layer is None:
            return
        if visible is not None:
            layer["visible"] = bool(visible)
        if locked is not None:
            layer["locked"] = bool(locked)

    def rename_layer(self, old: str, new: str) -> bool:
        new = new.strip()
        if old not in self.layers or not new or new in self.layers:
            return False
        # порядок слоёв сохраняем — он задаёт порядок в панели
        self.layers = {(new if n == old else n): flags
                       for n, flags in self.layers.items()}
        for feature in self._iter_all():
            if self.layer_of(feature) == old:
                feature["attrs"]["layer"] = new
        if self.active_layer == old:
            self.active_layer = new
        return True

    def clear_layer(self, name: str) -> int:
        """Удаляет объекты слоя, сам слой остаётся. Возвращает их число."""
        removed = 0
        for geom_type in self._features:
            keep = [f for f in self._features[geom_type] if self.layer_of(f) != name]
            removed += len(self._features[geom_type]) - len(keep)
            self._features[geom_type] = keep
        return removed

    def delete_layer(self, name: str) -> int:
        """Удаляет слой вместе с объектами. Последний слой не удаляется
        (объектам нужен хоть какой-то слой) — возвращает -1."""
        if name not in self.layers or len(self.layers) == 1:
            return -1
        removed = self.clear_layer(name)
        del self.layers[name]
        if self.active_layer == name:
            self.active_layer = next(iter(self.layers))
        return removed

    def reset_layers(self, layers: list | None = None):
        """Заменяет набор слоёв (layers — [{"name","visible","locked"}, ...]).
        Объекты не трогает: вызывать перед загрузкой нового содержимого."""
        self.layers = {}
        for item in layers or []:
            self.add_layer(item["name"], item.get("visible", True),
                           item.get("locked", False))
        if not self.layers:
            self.layers = {DEFAULT_LAYER: {"visible": True, "locked": False}}
        self.active_layer = next(
            (n for n, f in self.layers.items() if f["visible"] and not f["locked"]),
            next(iter(self.layers)))

    def layers_as_list(self) -> list:
        return [{"name": n, "visible": f["visible"], "locked": f["locked"]}
                for n, f in self.layers.items()]

    def layer_counts(self) -> dict:
        counts = {name: 0 for name in self.layers}
        for feature in self._iter_all():
            name = self.layer_of(feature)
            counts[name] = counts.get(name, 0) + 1
        return counts

    def ensure_layers_from_features(self):
        """Заводит слои, которые появились только в attrs["layer"] (объект
        перенесли в новый слой правкой атрибута, загрузили чужой файл);
        объектам без слоя назначает DEFAULT_LAYER."""
        for feature in self._iter_all():
            if not feature["attrs"].get("layer"):
                feature["attrs"]["layer"] = self.active_layer
            name = feature["attrs"]["layer"]
            if name not in self.layers:
                self.layers[name] = {"visible": True, "locked": False}

    # ─── состояние фичи ──────────────────────────────────────────────────

    @staticmethod
    def layer_of(feature) -> str:
        return feature["attrs"].get("layer") or DEFAULT_LAYER

    def is_visible(self, feature) -> bool:
        return self.layers.get(self.layer_of(feature), {"visible": True})["visible"]

    def is_editable(self, feature) -> bool:
        flags = self.layers.get(self.layer_of(feature))
        return flags is None or (flags["visible"] and not flags["locked"])

    def layer_editable(self, name: str) -> bool:
        flags = self.layers.get(name)
        return flags is not None and flags["visible"] and not flags["locked"]

    def _iter_all(self):
        for features in self._features.values():
            yield from features

    # ─── доступ к фичам ──────────────────────────────────────────────────

    def get_all(self, geom_type: str) -> list:
        return [f for f in self._features[geom_type] if self.is_editable(f)]

    def visible_features(self, geom_type: str) -> list:
        return [f for f in self._features[geom_type] if self.is_visible(f)]

    # ─── снимки (для истории Ctrl+Z) ─────────────────────────────────────

    def snapshot(self) -> dict:
        """Независимая копия всего содержимого: объекты ВСЕХ слоёв, слои
        с флагами, активный слой. Сравнивается через == (см. StateHistory)."""
        return {
            "features": {gt: [{"geometry": _copy_geometry(f["geometry"]),
                               "attrs": dict(f["attrs"])} for f in feats]
                         for gt, feats in self._features.items()},
            "layers": {n: dict(flags) for n, flags in self.layers.items()},
            "active": self.active_layer,
        }

    def restore(self, snapshot: dict):
        """Возвращает содержимое к снимку (сам снимок не изменяется, его
        можно восстанавливать повторно — для redo)."""
        for geom_type in self._features:
            self._features[geom_type] = [
                {"geometry": _copy_geometry(f["geometry"]), "attrs": dict(f["attrs"])}
                for f in snapshot["features"].get(geom_type, [])]
        self.layers = {n: dict(flags) for n, flags in snapshot["layers"].items()}
        self.active_layer = snapshot["active"]

    # ─── создание: слой по умолчанию — активный ──────────────────────────

    def add(self, geom_type: str, geometry, obj_id: str, floor: int = 1,
            **extra_attrs) -> dict:
        extra_attrs.setdefault("layer", self.active_layer)
        if extra_attrs["layer"] not in self.layers:
            self.add_layer(extra_attrs["layer"])
        return super().add(geom_type, geometry, obj_id, floor, **extra_attrs)

    def add_raw(self, geom_type: str, feature: dict) -> dict:
        attrs = feature["attrs"]
        if not attrs.get("layer"):
            attrs["layer"] = self.active_layer
        if attrs["layer"] not in self.layers:
            self.add_layer(attrs["layer"])
        return super().add_raw(geom_type, feature)


class VisibleView:
    """Вид на LayeredStore для SnappingManager: get_all — все ВИДИМЫЕ фичи
    (включая заблокированные слои), чтобы прилипать к тому, что видно."""

    def __init__(self, store: LayeredStore):
        self._store = store

    def get_all(self, geom_type: str) -> list:
        return self._store.visible_features(geom_type)

