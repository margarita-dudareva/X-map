"""Управление объектами: создание, удаление, выбор, атрибуты."""

from qgis.core import (
    QgsProject, QgsRectangle,
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY
)
from qgis.PyQt.QtCore import QVariant

from layers import (
    add_point_to_layer, add_line_to_layer, add_polygon_to_layer,
    apply_color_to_feature
)


class ObjectManager:
    """Хранит список объектов и управляет их жизненным циклом."""

    ICONS = {"Point": "📍", "Line": "〰", "Polygon": "⬡"}

    def __init__(self, point_layer, line_layer, polygon_layer,
                 left_panel, attrs_panel, undo_mgr,
                 snapping_mgr, canvas, status):
        self.point_layer   = point_layer
        self.line_layer    = line_layer
        self.polygon_layer = polygon_layer
        self.left_panel    = left_panel
        self.attrs_panel   = attrs_panel
        self.undo_mgr      = undo_mgr
        self.snapping_mgr  = snapping_mgr
        self.canvas        = canvas
        self.status        = status

        self._objects        = []
        self._point_counter  = 0
        self._line_counter   = 0
        self._poly_counter   = 0
        self.current_floor   = 1

    # ─── СЧЁТЧИК ─────────────────────────────────────────────────────────────

    def count(self) -> int:
        return len(self._objects)

    def get_all(self) -> list:
        return self._objects

    def get_by_id(self, obj_id: str) -> dict | None:
        return next((o for o in self._objects if o["id"] == obj_id), None)

    def get_layer(self, geom_type: str):
        return {
            "Point":   self.point_layer,
            "Line":    self.line_layer,
            "Polygon": self.polygon_layer,
        }.get(geom_type)

    # ─── СОЗДАНИЕ ────────────────────────────────────────────────────────────

    def create_point(self, x: float, y: float):
        self._point_counter += 1
        obj_id = f"P-{self._point_counter:03d}"
        add_point_to_layer(
            self.point_layer, x, y,
            obj_id=obj_id, floor=self.current_floor)
        self._register(obj_id, "Point", x=x, y=y)
        self.status.showMessage(f"Создана точка {obj_id}", 3000)

    def create_line(self, points: list):
        self._line_counter += 1
        obj_id = f"L-{self._line_counter:03d}"
        add_line_to_layer(
            self.line_layer, points,
            obj_id=obj_id, floor=self.current_floor)
        self._register(obj_id, "Line")
        self.status.showMessage(f"Создана линия {obj_id}", 3000)

    def create_polygon(self, points: list):
        self._poly_counter += 1
        obj_id = f"O-{self._poly_counter:03d}"
        add_polygon_to_layer(
            self.polygon_layer, points,
            obj_id=obj_id, floor=self.current_floor)
        self._register(obj_id, "Polygon")
        self.status.showMessage(f"Создан полигон {obj_id}", 3000)

    def _register(self, obj_id: str, geom_type: str, **extra):
        entry = {"id": obj_id, "floor": self.current_floor,
                 "geom_type": geom_type, **extra}
        self._objects.append(entry)
        self.undo_mgr.push_create(obj_id, geom_type)
        self.left_panel.add_item(obj_id, geom_type, self.current_floor)
        self.snapping_mgr.refresh()

    # ─── УДАЛЕНИЕ ────────────────────────────────────────────────────────────

    def delete(self, obj_id: str, geom_type: str):
        layer = self.get_layer(geom_type)
        if not layer:
            return
        layer.startEditing()
        for feature in layer.getFeatures():
            if feature["id"] == obj_id:
                self.undo_mgr.push_delete(
                    obj_id, geom_type,
                    feature.geometry().asWkt(),
                    {f.name(): feature[f.name()] for f in layer.fields()}
                )
                layer.deleteFeature(feature.id())
                break
        layer.commitChanges()
        layer.triggerRepaint()
        self.left_panel.remove_item(obj_id)
        self._objects = [o for o in self._objects if o["id"] != obj_id]
        self.attrs_panel._show_placeholder()
        self.status.showMessage(
            f"Удалён {obj_id}. Ctrl+Z — отменить", 4000)

    # ─── ОТМЕНА ──────────────────────────────────────────────────────────────

    def undo(self):
        if self.undo_mgr.is_empty():
            self.status.showMessage("Нечего отменять", 2000)
            return
        snapshot = self.undo_mgr.pop()
        action    = snapshot["action"]
        obj_id    = snapshot["obj_id"]
        geom_type = snapshot["geom_type"]
        layer     = self.get_layer(geom_type)
        if not layer:
            return

        if action == "create":
            layer.startEditing()
            for feature in layer.getFeatures():
                if feature["id"] == obj_id:
                    layer.deleteFeature(feature.id())
                    break
            layer.commitChanges()
            layer.triggerRepaint()
            self.left_panel.remove_item(obj_id)
            self._objects = [o for o in self._objects if o["id"] != obj_id]
            self.status.showMessage(f"Отменено создание {obj_id}", 3000)

        elif action == "delete":
            self.undo_mgr.restore_to_layer(snapshot, layer)
            floor = snapshot["attrs"].get("floor", 1)
            self.left_panel.add_item(obj_id, geom_type, floor)
            self._objects.append({
                "id": obj_id, "floor": floor, "geom_type": geom_type})
            self.status.showMessage(f"Восстановлен {obj_id}", 3000)

    # ─── ВЫБОР И АТРИБУТЫ ────────────────────────────────────────────────────

    def select(self, obj_id: str):
        obj = self.get_by_id(obj_id)
        if not obj:
            return

        layer = self.get_layer(obj.get("geom_type", "Point"))
        if layer:
            for feature in layer.getFeatures():
                if feature["id"] == obj_id:
                    geom = feature.geometry()
                    if geom:
                        # Центрируем на объекте сохраняя текущий зум
                        centroid = geom.centroid().asPoint()
                        e = self.canvas.extent()
                        hw, hh = e.width() / 2, e.height() / 2
                        from qgis.core import QgsRectangle
                        self.canvas.setExtent(QgsRectangle(
                            centroid.x() - hw, centroid.y() - hh,
                            centroid.x() + hw, centroid.y() + hh))
                        self.canvas.refresh()
                    break

        self.show_attrs(obj_id, obj.get("geom_type", "Point"))
        self.status.showMessage(f"Выбран: {obj_id}", 3000)

    def show_attrs(self, obj_id: str, geom_type: str):
        layer = self.get_layer(geom_type)
        if not layer:
            return
        for feature in layer.getFeatures():
            if feature["id"] == obj_id:
                attrs = {f.name(): feature[f.name()]
                         for f in layer.fields()}
                self.attrs_panel.load_object(obj_id, geom_type, attrs)
                break

    def save_attrs(self, obj_id: str, attrs: dict):
        obj = self.get_by_id(obj_id)
        if not obj:
            return
        geom_type = obj.get("geom_type", "Point")
        layer = self.get_layer(geom_type)
        if not layer:
            return

        try:
            layer.startEditing()
            for feature in layer.getFeatures():
                if feature["id"] == obj_id:
                    for field, value in attrs.items():
                        idx = layer.fields().indexOf(field)
                        if idx >= 0:
                            ft = layer.fields().field(idx).type()
                            if ft == QVariant.Int:
                                value = int(value) if value else 0
                            elif ft == QVariant.Double:
                                value = float(value) if value else 0.0
                            layer.changeAttributeValue(
                                feature.id(), idx, value)
                    break
            layer.commitChanges()
        except Exception as e:
            print(f"Ошибка сохранения: {e}")
            layer.rollBack()

        stroke_width = float(attrs.get("stroke_width", 1.5) or 1.5)
        apply_color_to_feature(layer, attrs.get("color", ""), stroke_width)
        self.canvas.clearCache()
        self.canvas.refresh()

        new_id    = attrs.get("id", obj_id)
        new_floor = attrs.get("floor", self.current_floor)
        try:
            new_floor = int(float(new_floor)) if new_floor else self.current_floor
        except (ValueError, TypeError):
            new_floor = self.current_floor

        # Обновляем запись в _objects
        for o in self._objects:
            if o["id"] == obj_id:
                o.update(attrs)
                o["id"]    = new_id
                o["floor"] = new_floor
                break

        # Всегда пересоздаём позицию в панели
        self.left_panel.remove_item(obj_id)
        self.left_panel.add_item(new_id, geom_type, new_floor)

        self.attrs_panel.header.setText(f"  Атрибуты  —  {new_id}")
        self.attrs_panel._obj_id = new_id
        self.status.showMessage(f"Сохранено: {new_id}", 3000)
        

    # ─── ЗАГРУЗКА ─────────────────────────────────────────────────────────────

    def load_from_geojson(self, data: dict, floor: int):
        """Загружает объекты из GeoJSON в слои."""
        crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")
        crs_3857 = QgsCoordinateReferenceSystem("EPSG:3857")
        transform = QgsCoordinateTransform(
            crs_4326, crs_3857, QgsProject.instance())

        for feat in data.get("features", []):
            props  = feat.get("properties", {})
            geom   = feat.get("geometry", {})
            gtype  = geom.get("type", "")
            coords = geom.get("coordinates", [])
            if not coords:
                continue
            obj_id = props.get("id", "")

            if gtype == "Point":
                pt = transform.transform(QgsPointXY(coords[0], coords[1]))
                add_point_to_layer(
                    self.point_layer, pt.x(), pt.y(),
                    obj_id=obj_id, floor=floor)
                self._restore_attrs(
                    self.point_layer, obj_id, props,
                    ["name", "type", "color", "floor"])
                # Берём floor из файла, не из параметра функции
                actual_floor = props.get("floor", floor)
                if isinstance(actual_floor, float):
                    actual_floor = int(actual_floor)
                self._point_counter += 1
                self._objects.append({
                    "id": obj_id, "x": pt.x(), "y": pt.y(),
                    "floor": actual_floor, "geom_type": "Point"})
                self.left_panel.add_item(obj_id, "Point", actual_floor)

            elif gtype == "LineString":
                pts = [transform.transform(QgsPointXY(c[0], c[1]))
                       for c in coords]
                add_line_to_layer(
                    self.line_layer, pts, obj_id=obj_id, floor=floor)
                self._restore_attrs(
                    self.line_layer, obj_id, props,
                    ["name", "type", "width", "color", "stroke_width", "floor"])
                actual_floor = props.get("floor", floor)
                if isinstance(actual_floor, float):
                    actual_floor = int(actual_floor)
                self._line_counter += 1
                self._objects.append({
                    "id": obj_id, "floor": actual_floor,
                    "geom_type": "Line"})
                self.left_panel.add_item(obj_id, "Line", actual_floor)

            elif gtype == "Polygon":
                pts = [transform.transform(QgsPointXY(c[0], c[1]))
                       for c in coords[0]]
                add_polygon_to_layer(
                    self.polygon_layer, pts, obj_id=obj_id, floor=floor)
                self._restore_attrs(
                    self.polygon_layer, obj_id, props,
                    ["name", "type", "area", "color", "stroke_width", "floor"])
                actual_floor = props.get("floor", floor)
                if isinstance(actual_floor, float):
                    actual_floor = int(actual_floor)
                self._poly_counter += 1
                self._objects.append({
                    "id": obj_id, "floor": actual_floor,
                    "geom_type": "Polygon"})
                self.left_panel.add_item(obj_id, "Polygon", actual_floor)

        apply_color_to_feature(self.line_layer, "", 1.5)
        apply_color_to_feature(self.polygon_layer, "", 1.5)
        self.point_layer.triggerRepaint()

    def _restore_attrs(self, layer, obj_id: str,
                        props: dict, fields: list):
        layer.startEditing()
        for feature in layer.getFeatures():
            if feature["id"] == obj_id:
                for field in fields:
                    idx = layer.fields().indexOf(field)
                    if idx >= 0 and field in props:
                        layer.changeAttributeValue(
                            feature.id(), idx, props[field])
                break
        layer.commitChanges()

    # ─── ОЧИСТКА ─────────────────────────────────────────────────────────────

    def clear(self):
        self._objects       = []
        self._point_counter = 0
        self._line_counter  = 0
        self._poly_counter  = 0
        self.left_panel.clear()

        for layer in [self.point_layer, self.line_layer, self.polygon_layer]:
            layer.startEditing()
            layer.selectAll()
            layer.deleteSelectedFeatures()
            layer.commitChanges()
            layer.triggerRepaint()

        self.attrs_panel._show_placeholder()

    def set_floor_visibility(self, floor: int, visible: bool):
        """Показывает или скрывает объекты определённого этажа."""
        # Храним скрытые этажи
        if not hasattr(self, '_hidden_floors'):
            self._hidden_floors = set()

        if not visible:
            self._hidden_floors.add(floor)
        else:
            self._hidden_floors.discard(floor)

        # Пересобираем фильтр из всех скрытых этажей
        for layer in [self.point_layer, self.line_layer, self.polygon_layer]:
            if not self._hidden_floors:
                layer.setSubsetString("")
            else:
                conditions = " AND ".join(
                    f'"floor" != {f}' for f in self._hidden_floors)
                layer.setSubsetString(conditions)
            layer.triggerRepaint()