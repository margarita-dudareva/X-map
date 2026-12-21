"""Топологическая чистка линий/полигонов плана: убрать зазоры.

Чистые функции без Tk и без FeatureStore (на списках вершин) — удобно
тестировать. Две операции, как «Snap/Vertex tools» в QGIS:

- weld_vertices — вершины ближе tolerance друг к другу сводятся в одну
  точку (среднее кластера): стыки стен/комнат перестают «не доходить»
  друг до друга на пару пикселей;
- snap_to_edges — вершина, лежащая около ЧУЖОГО ребра (Т-стык), прижимается
  к нему, а в само ребро вставляется такая же вершина — после этого у двух
  объектов общая точка, а не просто «рядом».

close_gaps = weld -> snap_to_edges -> weld; close_gaps_in_store применяет
это к Line/Polygon фичам FeatureStore и возвращает снимок для отката.
Point и Relation не трогаются: у точки (лестница/лифт) нет «стыка», а
Relation — снимок координат двух точек.
"""
from __future__ import annotations

import math

from .geometry import closest_point_on_segment

EPS = 1e-9


def _dist(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _dedupe(points, closed: bool):
    """Убирает подряд идущие одинаковые вершины (и замыкающую копию
    первой у полигона) — после склейки такие дубли неизбежны."""
    out = []
    for p in points:
        if not out or _dist(out[-1], p) > EPS:
            out.append(p)
    if closed and len(out) > 1 and _dist(out[0], out[-1]) <= EPS:
        out.pop()
    return out


def _min_vertices(closed: bool) -> int:
    return 3 if closed else 2


def weld_vertices(geoms, closed_flags, tolerance: float):
    """geoms — список вершин-списков, closed_flags[i] — полигон ли geoms[i].
    Возвращает (новые_geoms, число_сдвинутых_вершин).

    Кластеризация жадная по «зерну» (первая вершина кластера), а не
    цепочкой: иначе длинная цепочка вершин с шагом чуть меньше допуска
    стянулась бы в одну точку. Центр кластера — среднее его вершин.
    Геометрия, которая после склейки выродилась бы (полигон < 3 вершин,
    линия < 2), остаётся как была — слишком большой допуск не должен
    молча стирать объекты."""
    if tolerance <= 0:
        return [list(g) for g in geoms], 0

    cell = tolerance
    grid = {}       # (cx, cy) -> [индексы кластеров]
    seeds = []      # зерно кластера
    members = []    # вершины кластера (для среднего)
    assignment = []  # [(геом, вершина)] -> кластер

    def cell_of(p):
        return (math.floor(p[0] / cell), math.floor(p[1] / cell))

    for gi, g in enumerate(geoms):
        row = []
        for p in g:
            cx, cy = cell_of(p)
            found = None
            best = tolerance
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for ci in grid.get((cx + dx, cy + dy), ()):
                        d = _dist(seeds[ci], p)
                        if d <= best:
                            best, found = d, ci
            if found is None:
                found = len(seeds)
                seeds.append(p)
                members.append([])
                grid.setdefault((cx, cy), []).append(found)
            members[found].append(p)
            row.append(found)
        assignment.append(row)

    centers = [(sum(p[0] for p in m) / len(m), sum(p[1] for p in m) / len(m))
               for m in members]

    result = []
    moved = 0
    for gi, g in enumerate(geoms):
        closed = closed_flags[gi]
        new = _dedupe([centers[ci] for ci in assignment[gi]], closed)
        if len(new) < _min_vertices(closed):
            result.append(list(g))
            continue
        moved += sum(1 for old, ci in zip(g, assignment[gi])
                     if _dist(old, centers[ci]) > EPS)
        result.append(new)
    return result, moved


def _edges(points, closed: bool):
    n = len(points)
    count = n if closed else n - 1
    for e in range(max(count, 0)):
        yield e, points[e], points[(e + 1) % n]


def snap_to_edges(geoms, closed_flags, tolerance: float):
    """Прижимает вершины к чужим рёбрам (Т-стыки), вставляя в ребро общую
    вершину. Возвращает (новые_geoms, число_прижатых_вершин)."""
    if tolerance <= 0:
        return [list(g) for g in geoms], 0

    moves = {}       # (gi, vi) -> новая точка
    inserts = {}     # (gj, edge) -> [(t, точка)]

    for gi, g in enumerate(geoms):
        n = len(g)
        for vi, p in enumerate(g):
            best = None  # (dist, gj, edge, t, q)
            for gj, h in enumerate(geoms):
                for e, a, b in _edges(h, closed_flags[gj]):
                    if gi == gj and (e == vi or (e + 1) % len(h) == vi):
                        continue  # собственные смежные рёбра вершины
                    q = closest_point_on_segment(p, a, b)
                    d = _dist(p, q)
                    if d > tolerance or (best is not None and d >= best[0]):
                        continue
                    seg = _dist(a, b)
                    t = _dist(a, q) / seg if seg > EPS else 0.0
                    best = (d, gj, e, t, q)
            if best is None:
                continue
            d, gj, e, t, q = best
            a, b = geoms[gj][e], geoms[gj][(e + 1) % len(geoms[gj])]
            if _dist(q, a) <= EPS:
                q, insert = a, False
            elif _dist(q, b) <= EPS:
                q, insert = b, False
            else:
                insert = True
            if _dist(p, q) <= EPS and not insert:
                continue  # уже в этой точке
            moves[(gi, vi)] = q
            if insert:
                inserts.setdefault((gj, e), []).append((t, q))

    result = [list(g) for g in geoms]
    for (gi, vi), q in moves.items():
        result[gi][vi] = q

    for gj in range(len(result)):
        by_edge = {e: items for (g, e), items in inserts.items() if g == gj}
        if not by_edge:
            continue
        rebuilt = []
        n = len(result[gj])
        for e in range(n):
            rebuilt.append(result[gj][e])
            for _, q in sorted(by_edge.get(e, ())):
                rebuilt.append(q)
        result[gj] = rebuilt

    for gi in range(len(result)):
        closed = closed_flags[gi]
        cleaned = _dedupe(result[gi], closed)
        if len(cleaned) >= _min_vertices(closed):
            result[gi] = cleaned
        else:
            result[gi] = list(geoms[gi])
    return result, len(moves)


def close_gaps(geoms, closed_flags, tolerance: float):
    """weld -> snap_to_edges -> weld. Возвращает (geoms, статистика)."""
    stage1, welded = weld_vertices(geoms, closed_flags, tolerance)
    stage2, snapped = snap_to_edges(stage1, closed_flags, tolerance)
    stage3, welded2 = weld_vertices(stage2, closed_flags, tolerance)
    return stage3, {"welded": welded + welded2, "snapped": snapped}


def close_gaps_in_store(store, tolerance: float, floor=None):
    """Применяет close_gaps ко всем Line/Polygon фичам store (floor — только
    этого этажа). Меняет geometry фич на месте.

    Возвращает (статистика, снимок), где снимок —
    {(geom_type, obj_id): старая_геометрия} для отката через restore_geometries.
    В статистику добавлен ключ "changed" — сколько объектов реально изменилось."""
    targets = []
    for geom_type in ("Line", "Polygon"):
        for feature in store.get_all(geom_type):
            if floor is not None and feature["attrs"].get("floor") != floor:
                continue
            targets.append((geom_type, feature))

    geoms = [list(f["geometry"]) for _, f in targets]
    flags = [gt == "Polygon" for gt, _ in targets]
    new_geoms, stats = close_gaps(geoms, flags, tolerance)

    snapshot = {}
    for (geom_type, feature), old, new in zip(targets, geoms, new_geoms):
        if new != old:
            snapshot[(geom_type, feature["attrs"]["id"])] = old
            feature["geometry"] = new
    stats["changed"] = len(snapshot)
    return stats, snapshot


def restore_geometries(store, snapshot: dict) -> int:
    """Откат close_gaps_in_store: возвращает старые геометрии."""
    restored = 0
    for (geom_type, obj_id), geometry in snapshot.items():
        if store.set_geometry(geom_type, obj_id, geometry) is not None:
            restored += 1
    return restored
