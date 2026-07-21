"""Плоская геометрия: точка/линия/полигон как списки (x, y).

Замена операциям QgsGeometry, которые реально используются в приложении:
bbox/попадание в прямоугольник (выбор и удаление кликом), центроид
(центрирование вида на объекте), работа с вершинами (редактирование
геометрии), проекция точки на отрезок (снаппинг). Полигон — без дыр, как
и раньше (`QgsGeometry.fromPolygonXY([points])` хранил только внешнее
кольцо).
"""
import math


def bbox_of_points(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def bbox_intersects(a, b):
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    return ax0 <= bx1 and ax1 >= bx0 and ay0 <= by1 and ay1 >= by0


def point_in_rect(pt, rect):
    x, y = pt
    x0, y0, x1, y1 = rect
    return x0 <= x <= x1 and y0 <= y <= y1


def point_in_radius(pt, center, radius):
    return math.hypot(pt[0] - center[0], pt[1] - center[1]) <= radius


def _segments(points):
    n = len(points)
    for i in range(n - 1):
        yield points[i], points[i + 1]


def _cross(o, a, b):
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _segment_intersects_segment(p1, p2, p3, p4):
    d1 = _cross(p3, p4, p1)
    d2 = _cross(p3, p4, p2)
    d3 = _cross(p1, p2, p3)
    d4 = _cross(p1, p2, p4)
    return (((d1 > 0) != (d2 > 0)) and d1 != 0 and d2 != 0 and
            ((d3 > 0) != (d4 > 0)) and d3 != 0 and d4 != 0)


def _segment_intersects_rect(p1, p2, rect):
    if point_in_rect(p1, rect) or point_in_rect(p2, rect):
        return True
    x0, y0, x1, y1 = rect
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    for i in range(4):
        if _segment_intersects_segment(p1, p2, corners[i], corners[(i + 1) % 4]):
            return True
    return False


def point_in_polygon(pt, points):
    """Точка внутри полигона (алгоритм трассировки луча)."""
    x, y = pt
    inside = False
    n = len(points)
    j = n - 1
    for i in range(n):
        xi, yi = points[i]
        xj, yj = points[j]
        if (yi > y) != (yj > y):
            x_intersect = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < x_intersect:
                inside = not inside
        j = i
    return inside


def line_intersects_rect(points, rect) -> bool:
    return any(_segment_intersects_rect(a, b, rect) for a, b in _segments(points))


def polygon_intersects_rect(points, rect) -> bool:
    """Как QgsGeometry.intersects(rect) для полигона: пересечение границы
    ИЛИ прямоугольник целиком внутри полигона (клик в заливку)."""
    closed = points + [points[0]]
    if line_intersects_rect(closed, rect):
        return True
    x0, y0, x1, y1 = rect
    return point_in_polygon(((x0 + x1) / 2, (y0 + y1) / 2), points)


def centroid(geom_type: str, points):
    if geom_type == "Point":
        return points[0]
    if geom_type == "Line":
        n = len(points)
        return (sum(p[0] for p in points) / n,
                sum(p[1] for p in points) / n)
    if geom_type == "Polygon":
        return _polygon_centroid(points)
    raise ValueError(f"неизвестный тип геометрии: {geom_type}")


def _polygon_centroid(points):
    """Центроид многоугольника через площадь со знаком (формула шнурков).
    На вырожденных (нулевая площадь) кольцах — среднее вершин."""
    n = len(points)
    area = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n):
        x0, y0 = points[i]
        x1, y1 = points[(i + 1) % n]
        cross = x0 * y1 - x1 * y0
        area += cross
        cx += (x0 + x1) * cross
        cy += (y0 + y1) * cross
    area *= 0.5
    if abs(area) < 1e-9:
        return (sum(p[0] for p in points) / n, sum(p[1] for p in points) / n)
    return (cx / (6 * area), cy / (6 * area))


def move_vertex(points, index: int, new_point):
    result = list(points)
    result[index] = new_point
    return result


def nearest_vertex_index(points, pt, tolerance: float):
    """Индекс ближайшей вершины в пределах tolerance, иначе None."""
    best_i, best_d = None, tolerance
    for i, v in enumerate(points):
        d = math.hypot(v[0] - pt[0], v[1] - pt[1])
        if d <= best_d:
            best_i, best_d = i, d
    return best_i


def closest_point_on_segment(pt, a, b):
    """Проекция точки pt на отрезок a-b, ограниченная его концами."""
    ax, ay = a
    bx, by = b
    px, py = pt
    dx, dy = bx - ax, by - ay
    length_sq = dx * dx + dy * dy
    if length_sq < 1e-12:
        return a
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length_sq))
    return (ax + t * dx, ay + t * dy)
