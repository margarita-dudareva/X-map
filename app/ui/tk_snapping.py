"""Прилипание (snapping) к вершинам/сегментам фич feature_store.

Замена QgsSnappingConfig/snappingUtils: линейный перебор всех фич в
пределах пиксельного допуска — для объёмов данных этого проекта (десятки/
сотни объектов на этаж) R-tree не нужен, как и было решено в плане.
"""
import math

from core.geometry import closest_point_on_segment

DEFAULT_TOLERANCE_PX = 12


class SnappingManager:
    def __init__(self, store, tolerance_px: float = DEFAULT_TOLERANCE_PX):
        self.store = store
        self.tolerance_px = tolerance_px

    def snap(self, point, meters_per_pixel: float, floor=None, exclude=None):
        """Ближайшая точка прилипания (вершина или проекция на сегмент) в
        пределах допуска, либо None. floor — если задан, снаппинг только
        по фичам этого этажа (как было в старом floor-фильтре видимости).

        exclude = (geom_type, obj_id, индекс_вершины) — вершина, которую
        сейчас тащат: она сама и два её ребра не считаются целями. Иначе
        вершина «прилипает» к собственному старому месту, и сдвинуть её на
        расстояние меньше радиуса прилипания было бы невозможно."""
        tolerance = self.tolerance_px * meters_per_pixel
        best_point = None
        best_dist = tolerance

        for geom_type in ("Point", "Line", "Polygon"):
            for feature in self.store.get_all(geom_type):
                if floor is not None and feature["attrs"].get("floor") != floor:
                    continue
                vertices = ([feature["geometry"]] if geom_type == "Point"
                            else feature["geometry"])
                skip = None  # индекс вершины этой фичи, которую тащат
                if (exclude is not None and exclude[0] == geom_type
                        and exclude[1] == feature["attrs"].get("id")):
                    skip = exclude[2]

                for i, v in enumerate(vertices):
                    if i == skip:
                        continue
                    d = _dist(v, point)
                    if d < best_dist:
                        best_dist, best_point = d, v

                if geom_type == "Point":
                    continue
                ring = (vertices + [vertices[0]]
                        if geom_type == "Polygon" else vertices)
                for e, (a, b) in enumerate(zip(ring, ring[1:])):
                    if skip is not None and (e == skip or e + 1 == skip
                                             or (e + 1) % len(vertices) == skip):
                        continue  # рёбра, смежные с тащимой вершиной
                    proj = closest_point_on_segment(point, a, b)
                    d = _dist(proj, point)
                    if d < best_dist:
                        best_dist, best_point = d, proj

        return best_point


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])
