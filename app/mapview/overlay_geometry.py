"""Геометрия для оверлея изображения: повороты, хит-тесты по маркерам,
масштаб. Чистые функции без зависимостей от qgis/PyQt — тестируются без
окружения QGIS.

Все координаты — экранные (канвас), с началом отсчёта в центре изображения:
dx, dy = позиция_курсора - позиция_центра. Ось Y направлена вниз (как в Qt),
rotation_deg — угол поворота изображения по часовой стрелке, в градусах
(соответствует QPainter.rotate()).
"""
import math

HANDLE_RADIUS = 5           # px, радиус маркера масштаба
HANDLE_MARGIN = 10          # px, допуск попадания в маркер масштаба
ROTATE_HANDLE_OFFSET = 24   # px, вынос маркера поворота над верхней гранью
ROTATE_HANDLE_MARGIN = 10   # px, допуск попадания в маркер поворота


def rotate_point(x, y, angle_deg):
    """Поворачивает вектор (x, y) на angle_deg (по часовой стрелке в
    экранных координатах Qt — как QPainter.rotate())."""
    rad = math.radians(angle_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    return x * cos_a - y * sin_a, x * sin_a + y * cos_a


def rotate_points(points, pivot, angle_deg):
    """Поворачивает список точек вокруг pivot на angle_deg — та же
    экранная конвенция, что и rotate_point. Используется не только
    оверлеем, но и TransformTool (tk_tools.py) для поворота полигона/линии
    целиком через маркеры: расчёт всегда в экранных координатах, чтобы
    направление поворота совпадало с тем, что пользователь тащит мышью
    (ось Y карты направлена вверх, экрана — вниз; если бы считали в
    координатах карты, поворот на глаз шёл бы в обратную сторону)."""
    px, py = pivot
    result = []
    for x, y in points:
        dx, dy = rotate_point(x - px, y - py, angle_deg)
        result.append((px + dx, py + dy))
    return result


def scale_points(points, pivot, factor):
    """Масштабирует список точек вокруг pivot в factor раз."""
    px, py = pivot
    return [(px + (x - px) * factor, py + (y - py) * factor) for x, y in points]


def to_local_unrotated(dx, dy, rotation_deg):
    """Переводит экранное смещение от центра в собственную (неповёрнутую)
    систему координат изображения."""
    return rotate_point(dx, dy, -rotation_deg)


def hit_test(dx, dy, half_w, half_h, rotation_deg):
    """Определяет, за какой маркер схватили изображение по клику.

    dx, dy — смещение точки клика от центра изображения в экранных
    координатах. half_w/half_h — половина размеров изображения в пикселях.
    Возвращает "rotate", "scale", "move" или None (мимо изображения).
    """
    lx, ly = to_local_unrotated(dx, dy, rotation_deg)

    rx, ry = 0.0, -half_h - ROTATE_HANDLE_OFFSET
    if math.hypot(lx - rx, ly - ry) <= ROTATE_HANDLE_MARGIN:
        return "rotate"

    sx, sy = half_w, half_h
    if math.hypot(lx - sx, ly - sy) <= HANDLE_MARGIN:
        return "scale"

    if abs(lx) <= half_w and abs(ly) <= half_h:
        return "move"

    return None


def scale_factor(press_dx, press_dy, cur_dx, cur_dy, min_factor=0.05):
    """Во сколько раз должен измениться размер при перетаскивании углового
    маркера — отношение текущего расстояния до центра к начальному."""
    press_dist = math.hypot(press_dx, press_dy)
    cur_dist = math.hypot(cur_dx, cur_dy)
    if press_dist < 1e-6:
        return 1.0
    return max(cur_dist / press_dist, min_factor)


def angle_delta(press_dx, press_dy, cur_dx, cur_dy):
    """Изменение угла (градусы, по часовой стрелке), между вектором
    центр→точка_нажатия и центр→текущая_точка."""
    a1 = math.degrees(math.atan2(press_dy, press_dx))
    a2 = math.degrees(math.atan2(cur_dy, cur_dx))
    return a2 - a1
