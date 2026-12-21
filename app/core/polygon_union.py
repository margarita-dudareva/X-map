"""Объединение соседних полигонов в один по общему контуру.

Чистая геометрия без зависимостей (в проекте нет shapely). Подход — как в
топологических редакторах: общие границы соседних фигур «сокращаются»,
остаётся внешний контур.

1. Вершины и Т-стыки сводятся (core.topology.close_gaps) с допуском
   tolerance — тем же, что у «Склеить зазоры»: соседние комнаты, между
   которыми остался зазор в пару пикселей (или толщина стены, если допуск
   побольше), получают общие рёбра.
2. Все полигоны ориентируются против часовой; ребро a->b, у которого есть
   встречное b->a (его даёт сосед), убирается — это общая граница.
3. Из оставшихся рёбер собирается контур.

Рваные контуры распознавания (разное число вершин у соседей, неровные края)
точным способом сходятся не всегда. Тогда включается запасной — растровый:
фигуры закрашиваются на маске, зазоры меньше допуска закрываются
морфологическим «закрытием», контур извлекается обратно (cv2.findContours +
approxPolyDP). Он устойчив к неровностям, но точен лишь до ~1 пикселя —
результат помечается approximate=True, чтобы интерфейс мог об этом сказать.

Если фигуры не соприкасаются в пределах допуска, допуск слишком велик для их
размеров или форма получается неоднозначной (контур касается сам себя в
точке), возвращается ring=None — лучше отказать, чем молча выдать неверную
геометрию.
"""
from __future__ import annotations

import math
from typing import NamedTuple, Optional

import cv2
import numpy as np

from .topology import close_gaps

EPS = 1e-9
COLLINEAR_EPS = 1e-7
RASTER_SIMPLIFY_PX = 1.0     # допуск approxPolyDP при растровом объединении
RASTER_MAX_SIDE = 8000       # больше — масштабируем маску вниз
NECK_PX = 5                  # соединение уже этого (в px плана) — не считается


class UnionResult(NamedTuple):
    ring: Optional[list]   # кольцо [(x, y), ...] либо None — объединить нельзя
    holes: int             # сколько дыр отброшено
    approximate: bool      # получено растровым запасным способом (точность ~1 px)


_FAILED = UnionResult(None, 0, False)


def _area2(ring) -> float:
    """Удвоенная знаковая площадь (>0 — против часовой)."""
    return sum(ring[i][0] * ring[(i + 1) % len(ring)][1]
               - ring[(i + 1) % len(ring)][0] * ring[i][1]
               for i in range(len(ring)))


def _drop_collinear(ring):
    """Убирает вершины, лежащие ровно на прямой между соседями — их
    оставляет вставка Т-стыков; реальные (пусть и почти прямые) вершины
    распознанного контура не трогаем: порог ничтожный."""
    changed = True
    while changed and len(ring) > 3:
        changed = False
        for i in range(len(ring)):
            a, b, c = ring[i - 1], ring[i], ring[(i + 1) % len(ring)]
            cross = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
            scale = max(abs(c[0] - a[0]) + abs(c[1] - a[1]), 1.0)
            if abs(cross) <= COLLINEAR_EPS * scale * scale:
                del ring[i]
                changed = True
                break
    return ring


def union_polygons(polygons, tolerance: float) -> UnionResult:
    """polygons — список колец [(x, y), ...] (без замыкающей копии).
    Сначала точное объединение по общим рёбрам, при неудаче — растровое."""
    rings = [[tuple(map(float, p)) for p in poly] for poly in polygons if len(poly) >= 3]
    if len(rings) < 2:
        return _FAILED

    # Допуск больше половины меньшей стороны любой фигуры схлопывает её
    # вершины при склейке — результат выглядит правдоподобно, но неверен.
    smallest_side = min(
        min(max(p[0] for p in r) - min(p[0] for p in r),
            max(p[1] for p in r) - min(p[1] for p in r)) for r in rings)
    if tolerance * 2 > smallest_side:
        return _FAILED

    ring, holes = _exact_union(rings, tolerance)
    if ring is not None:
        return UnionResult(ring, holes, False)
    ring, holes = _raster_union(rings, tolerance)
    if ring is not None:
        return UnionResult(ring, holes, True)
    return _FAILED


def _exact_union(rings, tolerance: float):
    """(кольцо | None, дыр) — точное объединение по общим рёбрам."""
    welded, _ = close_gaps(rings, [True] * len(rings), tolerance)

    directed = {}
    for ring in welded:
        if len(ring) < 3 or abs(_area2(ring)) <= EPS:
            return None, 0  # склейка схлопнула фигуру: допуск слишком велик
        if _area2(ring) < 0:
            ring = ring[::-1]
        for i in range(len(ring)):
            a, b = ring[i], ring[(i + 1) % len(ring)]
            if a == b:
                continue
            directed[(a, b)] = directed.get((a, b), 0) + 1

    boundary = []
    for (a, b), count in directed.items():
        # ребро a->b и встречное b->a взаимно уничтожаются (общая граница)
        remaining = count - directed.get((b, a), 0)
        boundary.extend([(a, b)] * max(remaining, 0))
    if not boundary:
        return None, 0

    outgoing = {}
    for a, b in boundary:
        outgoing.setdefault(a, []).append(b)
    if any(len(targets) > 1 for targets in outgoing.values()):
        return None, 0  # контур касается сам себя в точке — неоднозначно

    loops, visited = [], set()
    for start in list(outgoing):
        if start in visited:
            continue
        loop, current = [], start
        while current not in visited:
            visited.add(current)
            loop.append(current)
            nxt = outgoing.get(current)
            if not nxt:
                return None, 0  # разрыв контура (общая граница не сошлась)
            current = nxt[0]
        if current != start:
            return None, 0
        loops.append(loop)

    outers = [lp for lp in loops if _area2(lp) > 0]
    holes = [lp for lp in loops if _area2(lp) < 0]
    if len(outers) != 1:
        return None, 0  # фигуры не образуют одну связную область
    return _drop_collinear(outers[0]), len(holes)


def _raster_union(rings, tolerance: float):
    """(кольцо | None, дыр) — растровый запасной способ (см. докстринг модуля)."""
    xs = [p[0] for r in rings for p in r]
    ys = [p[1] for r in rings for p in r]
    margin = math.ceil(tolerance) + 3
    x0, y0 = min(xs) - margin, min(ys) - margin
    width, height = max(xs) + margin - x0, max(ys) + margin - y0
    scale = min(1.0, RASTER_MAX_SIDE / max(width, height, 1.0))
    w, h = int(math.ceil(width * scale)) + 1, int(math.ceil(height * scale)) + 1

    mask = np.zeros((h, w), np.uint8)
    for r in rings:
        # shift=4 — субпиксельная точность заливки (координаты * 16)
        pts = np.array([[(x - x0) * scale * 16, (y - y0) * scale * 16] for x, y in r],
                       dtype=np.float64)
        cv2.fillPoly(mask, [np.rint(pts).astype(np.int32)], 255, shift=4)

    # закрытие ядром диаметром ~tolerance закрывает зазоры уже tolerance
    diameter = max(1, int(round(tolerance * scale)) | 1)
    if diameter > 1:
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (diameter, diameter))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)

    if _has_thin_neck(rings, mask, x0, y0, scale):
        return None, 0

    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None, 0
    outer = [i for i, hv in enumerate(hierarchy[0]) if hv[3] == -1]
    if len(outer) != 1:
        return None, 0  # несколько отдельных областей — фигуры не соприкасаются
    holes = sum(1 for hv in hierarchy[0] if hv[3] != -1)

    approx = cv2.approxPolyDP(contours[outer[0]], RASTER_SIMPLIFY_PX * scale, True)
    ring = [(float(px) / scale + x0, float(py) / scale + y0) for px, py in approx[:, 0, :]]
    if len(ring) < 3 or len({(round(x, 6), round(y, 6)) for x, y in ring}) != len(ring):
        return None, 0  # вырожденный контур или касание самого с собой в точке
    if _area2(ring) < 0:
        ring.reverse()
    return ring, holes


def _components_after_erosion(mask, kernel) -> int:
    count, _ = cv2.connectedComponents(cv2.erode(mask, kernel))
    return count - 1


def _has_thin_neck(rings, union_mask, x0, y0, scale) -> bool:
    """True — фигуры соединены только узкой «шейкой» (скажем, соприкасаются
    углом): после эрозии объединение распадается на большее число частей,
    чем могли бы дать сами фигуры при честном стыке по длинной границе.
    Растр такое склеил бы, но слиться по-настоящему эти фигуры не могут."""
    size = max(3, int(round(NECK_PX * scale)) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (size, size))
    parts = 0
    for r in rings:
        single = np.zeros_like(union_mask)
        pts = np.array([[(x - x0) * scale * 16, (y - y0) * scale * 16] for x, y in r],
                       dtype=np.float64)
        cv2.fillPoly(single, [np.rint(pts).astype(np.int32)], 255, shift=4)
        n = _components_after_erosion(single, kernel)
        if n == 0:
            return False  # фигура тоньше ядра — проверка бессмысленна
        parts += n
    return _components_after_erosion(union_mask, kernel) > parts - (len(rings) - 1)
