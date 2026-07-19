#!/usr/bin/env python3
"""floor_linker — межэтажное связывание лифтов и лестниц.

Вход (JSON):
    { "floors": { "1": {"elevators": [{"id","x","y"}, ...],
                        "stairs":    [...]},
                  "2": {...} } }

Для каждой пары соседних этажей (соседние = идущие подряд в порядке
возрастания номера) точки одного типа сопоставляются по евклидову
расстоянию < tolerance (по умолчанию 1.5 м). Однозначность назначения
обеспечивает венгерский алгоритм (scipy.optimize.linear_sum_assignment).

Точка, у которой были кандидаты в пределах tolerance, но которая
осталась без пары (кандидатов перехватили соседи), попадает в conflicts
со списком кандидатов.

Выход (JSON):
    { "links":     [{"from_id", "to_id", "type"}, ...],
      "conflicts": [{"floor_from", "floor_to", "type", "id",
                     "candidates": [...]}, ...] }

API:  link_floors(data, tolerance=1.5) -> dict
CLI:  floor_linker.py --input floors.json --output links.json
                      [--tolerance 1.5]

Чистый Python 3.12 + numpy + scipy. Без qgis/PyQt.
"""

import argparse
import json
import sys

import numpy as np
from scipy.optimize import linear_sum_assignment

POINT_TYPES = ("elevators", "stairs")

# Тип связи в выходе — в единственном числе
_TYPE_NAME = {"elevators": "elevator", "stairs": "stair"}


def _floor_points(floor_data: dict, ptype: str) -> list:
    """Достаёт и проверяет точки одного типа с этажа."""
    points = floor_data.get(ptype, [])
    if not isinstance(points, list):
        raise ValueError(f"{ptype}: ожидается список точек")
    for p in points:
        if not isinstance(p, dict) or "id" not in p \
                or "x" not in p or "y" not in p:
            raise ValueError(
                f"{ptype}: точка должна иметь поля id, x, y (получено {p!r})")
    return points


def _match_pair(pts_a: list, pts_b: list, tolerance: float):
    """Сопоставляет два набора точек. Возвращает (links, оставшиеся-с-кандидатами)."""
    if not pts_a or not pts_b:
        return [], []

    xy_a = np.array([[p["x"], p["y"]] for p in pts_a], dtype=float)
    xy_b = np.array([[p["x"], p["y"]] for p in pts_b], dtype=float)
    dist = np.linalg.norm(xy_a[:, None, :] - xy_b[None, :, :], axis=2)

    within = dist < tolerance
    # Недопустимые пары получают большой, но конечный штраф — так
    # венгерский алгоритм предпочитает любые допустимые назначения
    big = tolerance * (len(pts_a) + len(pts_b) + 1)
    cost = np.where(within, dist, big)

    rows, cols = linear_sum_assignment(cost)
    matched_a, matched_b = set(), set()
    links = []
    for i, j in zip(rows, cols):
        if within[i, j]:
            links.append((i, j))
            matched_a.add(i)
            matched_b.add(j)

    # Неоднозначные остатки: были кандидаты в допуске, но пара не сложилась
    leftovers = []
    for i in range(len(pts_a)):
        if i not in matched_a and within[i].any():
            cand = [pts_b[j]["id"] for j in np.flatnonzero(within[i])]
            leftovers.append(("from", i, cand))
    for j in range(len(pts_b)):
        if j not in matched_b and within[:, j].any():
            cand = [pts_a[i]["id"] for i in np.flatnonzero(within[:, j])]
            leftovers.append(("to", j, cand))
    return links, leftovers


def link_floors(data: dict, tolerance: float = 1.5) -> dict:
    """Связывает лифты и лестницы соседних этажей."""
    if tolerance <= 0:
        raise ValueError("tolerance должен быть положительным")
    floors = data.get("floors")
    if not isinstance(floors, dict):
        raise ValueError("ожидается объект floors: { '<этаж>': {...} }")

    try:
        order = sorted(floors, key=lambda k: float(k))
    except (TypeError, ValueError):
        raise ValueError(
            f"номера этажей должны быть числами, получено: {list(floors)}")

    # Валидируем все этажи сразу — в том числе когда этаж один
    # и попарного обхода не будет
    validated = {
        fl: {ptype: _floor_points(floors[fl], ptype)
             for ptype in POINT_TYPES}
        for fl in order
    }

    links = []
    conflicts = []
    for lo, hi in zip(order, order[1:]):
        for ptype in POINT_TYPES:
            pts_a = validated[lo][ptype]
            pts_b = validated[hi][ptype]
            pair_links, leftovers = _match_pair(pts_a, pts_b, tolerance)

            for i, j in pair_links:
                links.append({
                    "from_id": pts_a[i]["id"],
                    "to_id": pts_b[j]["id"],
                    "type": _TYPE_NAME[ptype],
                })
            for side, idx, cand in leftovers:
                point = pts_a[idx] if side == "from" else pts_b[idx]
                conflicts.append({
                    "floor_from": lo,
                    "floor_to": hi,
                    "type": _TYPE_NAME[ptype],
                    "id": point["id"],
                    "candidates": cand,
                })
    return {"links": links, "conflicts": conflicts}


def main():
    parser = argparse.ArgumentParser(
        description="Межэтажное связывание лифтов и лестниц")
    parser.add_argument("--input", required=True,
                        help="входной JSON с этажами")
    parser.add_argument("--output", required=True,
                        help="выходной JSON со связями")
    parser.add_argument("--tolerance", type=float, default=1.5,
                        help="максимальное расстояние сопоставления, м "
                             "(по умолчанию 1.5)")
    args = parser.parse_args()

    try:
        with open(args.input, "r", encoding="utf-8") as f:
            data = json.load(f)
        result = link_floors(data, args.tolerance)
    except (OSError, json.JSONDecodeError, ValueError) as e:
        print(f"ошибка: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)
    except OSError as e:
        print(f"ошибка записи {args.output}: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"links={len(result['links'])} "
          f"conflicts={len(result['conflicts'])}")


if __name__ == "__main__":
    main()
