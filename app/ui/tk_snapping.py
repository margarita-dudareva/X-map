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

    def snap(self, point, meters_per_pixel: float, floor=None):
        """Ближайшая точка прилипания (вершина или проекция на сегмент) в
        пределах допуска, либо None. floor — если задан, снаппинг только
        по фичам этого этажа (как было в старом floor-фильтре видимости)."""
        tolerance = self.tolerance_px * meters_per_pixel
        best_point = None
        best_dist = tolerance

        for geom_type in ("Point", "Line", "Polygon"):
            for feature in self.store.get_all(geom_type):
                if floor is not None and feature["attrs"].get("floor") != floor:
                    continue
                vertices = ([feature["geometry"]] if geom_type == "Point"
                            else feature["geometry"])

                for v in vertices:
                    d = _dist(v, point)
                    if d < best_dist:
                        best_dist, best_point = d, v

                if geom_type == "Point":
                    continue
                ring = (vertices + [vertices[0]]
                        if geom_type == "Polygon" else vertices)
                for a, b in zip(ring, ring[1:]):
                    proj = closest_point_on_segment(point, a, b)
                    d = _dist(proj, point)
                    if d < best_dist:
                        best_dist, best_point = d, proj

        return best_point


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])
