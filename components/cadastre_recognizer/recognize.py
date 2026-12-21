#!/usr/bin/env python3
"""cadastre_recognizer — распознавание поэтажного плана из растра.

Вход:  PNG/JPG с планом этажа.
Выход: JSON { walls, rooms, stairs, elevators }, координаты в пикселях
       выровненного (deskew) изображения.

Использование:
    recognize.py --input plan.png --output result.json [--min-wall-px 4]

Зависимости: numpy (BSD), opencv-python (Apache-2.0). Без qgis/PyQt.
"""

import argparse
import json
import sys

import cv2
import numpy as np


# ── 1. Подготовка изображения ────────────────────────────────────────────────

def deskew(gray: np.ndarray) -> np.ndarray:
    """Выравнивает наклон скана по доминирующему направлению линий."""
    edges = cv2.Canny(gray, 50, 150)
    lines = cv2.HoughLines(edges, 1, np.pi / 180, threshold=150)
    if lines is None:
        return gray

    # Отклонения от ближайшей оси (горизонтали/вертикали), в градусах
    devs = []
    for rho_theta in lines[:200]:
        theta = rho_theta[0][1]
        deg = np.degrees(theta)
        dev = ((deg + 45) % 90) - 45
        devs.append(dev)
    angle = float(np.median(devs))
    if abs(angle) < 0.2 or abs(angle) > 15:
        # Нет измеримого наклона либо оценка ненадёжна
        return gray

    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(gray, m, (w, h),
                          flags=cv2.INTER_LINEAR,
                          borderMode=cv2.BORDER_CONSTANT,
                          borderValue=255)


def binarize(gray: np.ndarray) -> np.ndarray:
    """Шумоподавление + адаптивный порог. Возвращает маску: чернила = 255."""
    den = cv2.medianBlur(gray, 3)
    return cv2.adaptiveThreshold(
        den, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV, blockSize=25, C=15)


# ── 2. Стены ─────────────────────────────────────────────────────────────────

def extract_wall_mask(bw: np.ndarray, min_wall_px: int) -> np.ndarray:
    """Оставляет только штрихи толщиной >= min_wall_px (стены)."""
    k = cv2.getStructuringElement(
        cv2.MORPH_RECT, (min_wall_px, min_wall_px))
    walls = cv2.morphologyEx(bw, cv2.MORPH_OPEN, k)
    # Сшиваем разрывы от растеризации
    k3 = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    return cv2.morphologyEx(walls, cv2.MORPH_CLOSE, k3)


def walls_to_polylines(wall_mask: np.ndarray,
                       min_wall_px: int) -> list:
    """Контуры стен -> полилинии (Douglas-Peucker)."""
    contours, _ = cv2.findContours(
        wall_mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    polylines = []
    for cnt in contours:
        if cv2.arcLength(cnt, True) < 4 * min_wall_px:
            continue
        approx = cv2.approxPolyDP(cnt, epsilon=2.0, closed=True)
        pts = [[int(p[0][0]), int(p[0][1])] for p in approx]
        if len(pts) >= 2:
            pts.append(pts[0])  # замыкаем контур
            polylines.append(pts)
    return polylines


# ── 3. Комнаты ───────────────────────────────────────────────────────────────

def extract_rooms(wall_mask: np.ndarray,
                  min_wall_px: int,
                  min_room_area: int = 400) -> list:
    """Замыкает дверные проёмы, ищет связные области внутри стен."""
    gap = max(5, 6 * min_wall_px)  # дверной проём обычно до ~6 толщин стены
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (gap, gap))
    closed = cv2.morphologyEx(wall_mask, cv2.MORPH_CLOSE, k)

    free = cv2.bitwise_not(closed)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(free)

    h, w = wall_mask.shape
    rooms = []
    for i in range(1, n):
        x, y, bw_, bh, area = stats[i]
        if area < min_room_area:
            continue
        # Компонента, касающаяся края кадра, — внешнее пространство
        if x == 0 or y == 0 or x + bw_ >= w or y + bh >= h:
            continue
        comp = (labels == i).astype(np.uint8) * 255
        contours, _ = cv2.findContours(
            comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        cnt = max(contours, key=cv2.contourArea)
        approx = cv2.approxPolyDP(cnt, epsilon=3.0, closed=True)
        pts = [[int(p[0][0]), int(p[0][1])] for p in approx]
        if len(pts) >= 3:
            pts.append(pts[0])
            rooms.append(pts)
    return rooms


# ── 4. Лестницы ──────────────────────────────────────────────────────────────

def extract_stairs(bw: np.ndarray, wall_mask: np.ndarray,
                   min_wall_px: int) -> list:
    """Лестница = пучок из >=4 параллельных равноотстоящих ступеней.

    Ищем отрезки Хафом на тонких линиях (без стен), группируем по углу
    и пространственной близости, проверяем равномерность шага.
    """
    # Расширяем маску стен, иначе их контурные ореолы попадают в тонкие линии
    k = cv2.getStructuringElement(
        cv2.MORPH_RECT, (2 * min_wall_px + 1, 2 * min_wall_px + 1))
    thin = cv2.bitwise_and(bw, cv2.bitwise_not(cv2.dilate(wall_mask, k)))
    segs = cv2.HoughLinesP(thin, 1, np.pi / 180, threshold=25,
                           minLineLength=15, maxLineGap=3)
    if segs is None:
        return []

    items = []  # (угол°, midx, midy, длина)
    for s in np.asarray(segs).reshape(-1, 4):  # форма меняется между версиями OpenCV
        x1, y1, x2, y2 = map(int, s)
        length = float(np.hypot(x2 - x1, y2 - y1))
        ang = np.degrees(np.arctan2(y2 - y1, x2 - x1)) % 180
        items.append((ang, (x1 + x2) / 2, (y1 + y2) / 2, length))

    # Union-Find по парам «параллельны и рядом»
    parent = list(range(len(items)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            da = abs(items[i][0] - items[j][0])
            da = min(da, 180 - da)
            if da > 7:
                continue
            # Ступени одной лестницы близки по длине и лежат рядом
            len_i, len_j = items[i][3], items[j][3]
            if max(len_i, len_j) / max(min(len_i, len_j), 1e-6) > 3:
                continue
            dist = np.hypot(items[i][1] - items[j][1],
                            items[i][2] - items[j][2])
            if dist < min(len_i, len_j) * 1.5:
                parent[find(i)] = find(j)

    clusters = {}
    for i in range(len(items)):
        clusters.setdefault(find(i), []).append(items[i])

    stairs = []
    for group in clusters.values():
        if len(group) < 4:
            continue
        # Проекции середин на нормаль к среднему направлению
        mean_ang = np.radians(np.mean([g[0] for g in group]))
        nx, ny = -np.sin(mean_ang), np.cos(mean_ang)
        offs = sorted(g[1] * nx + g[2] * ny for g in group)
        # Хаф даёт несколько сегментов на одну ступень — склеиваем
        # проекции ближе 3px в одну
        merged = [offs[0]]
        for o in offs[1:]:
            if o - merged[-1] < 3:
                merged[-1] = (merged[-1] + o) / 2
            else:
                merged.append(o)
        if len(merged) < 4:
            continue
        steps = np.diff(merged)
        if np.std(steps) / max(np.mean(steps), 1e-6) > 0.6:
            continue  # шаг неравномерный — не лестница
        cx = int(np.mean([g[1] for g in group]))
        cy = int(np.mean([g[2] for g in group]))
        stairs.append([cx, cy])
    return stairs


# ── 5. Лифты ─────────────────────────────────────────────────────────────────

def _diag_filled(bw: np.ndarray, p1, p2, tol: int = 1) -> bool:
    """Есть ли нарисованная линия вдоль отрезка p1-p2 (доля чернил > 0.6)."""
    n = max(int(np.hypot(p2[0] - p1[0], p2[1] - p1[1])), 1)
    xs = np.linspace(p1[0], p2[0], n).astype(int)
    ys = np.linspace(p1[1], p2[1], n).astype(int)
    h, w = bw.shape
    hits = 0
    for x, y in zip(xs, ys):
        y0, y1 = max(0, y - tol), min(h, y + tol + 1)
        x0, x1 = max(0, x - tol), min(w, x + tol + 1)
        if bw[y0:y1, x0:x1].any():
            hits += 1
    return hits / n > 0.6


def extract_elevators(bw: np.ndarray) -> list:
    """Лифт = прямоугольник с двумя нарисованными диагоналями.

    Сопоставление с шаблоном инвариантно к масштабу: кандидаты-прямоугольники
    берём из контуров, затем проверяем заполненность обеих диагоналей.
    """
    contours, _ = cv2.findContours(
        bw, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    elevators = []
    seen = []
    for cnt in contours:
        approx = cv2.approxPolyDP(
            cnt, epsilon=0.04 * cv2.arcLength(cnt, True), closed=True)
        if len(approx) != 4 or not cv2.isContourConvex(approx):
            continue
        area = cv2.contourArea(approx)
        if area < 100:
            continue
        pts = [tuple(int(v) for v in p[0]) for p in approx]
        if not (_diag_filled(bw, pts[0], pts[2])
                and _diag_filled(bw, pts[1], pts[3])):
            continue
        cx = int(sum(p[0] for p in pts) / 4)
        cy = int(sum(p[1] for p in pts) / 4)
        # findContours даёт внешний и внутренний контур рамки — дедуп
        if any(np.hypot(cx - sx, cy - sy) < 10 for sx, sy in seen):
            continue
        seen.append((cx, cy))
        elevators.append([cx, cy])
    return elevators


# ── CLI ──────────────────────────────────────────────────────────────────────

def recognize(input_path: str, min_wall_px: int,
              save_aligned: str = None) -> dict:
    gray = cv2.imread(input_path, cv2.IMREAD_GRAYSCALE)
    if gray is None:
        raise ValueError(f"не удалось прочитать изображение: {input_path}")

    gray = deskew(gray)
    if save_aligned and not cv2.imwrite(save_aligned, gray):
        # Координаты результата — в системе ВЫРОВНЕННОГО изображения;
        # без него их нечем подложить под план (см. README).
        raise ValueError(f"не удалось записать {save_aligned}")
    bw = binarize(gray)
    wall_mask = extract_wall_mask(bw, min_wall_px)

    return {
        "walls": walls_to_polylines(wall_mask, min_wall_px),
        "rooms": extract_rooms(wall_mask, min_wall_px),
        "stairs": extract_stairs(bw, wall_mask, min_wall_px),
        "elevators": extract_elevators(bw),
    }


def main():
    parser = argparse.ArgumentParser(
        description="Распознавание поэтажного плана (стены, комнаты, "
                    "лестницы, лифты)")
    parser.add_argument("--input", required=True,
                        help="входное изображение плана (PNG/JPG)")
    parser.add_argument("--output", required=True,
                        help="выходной JSON")
    parser.add_argument("--min-wall-px", type=int, default=4,
                        help="минимальная толщина стены в пикселях "
                             "(по умолчанию 4)")
    parser.add_argument("--save-aligned", default=None,
                        help="сохранить выровненное (deskew) изображение — "
                             "в его пикселях заданы координаты результата")
    args = parser.parse_args()

    if args.min_wall_px < 1:
        print("ошибка: --min-wall-px должен быть >= 1", file=sys.stderr)
        sys.exit(2)

    try:
        result = recognize(args.input, args.min_wall_px, args.save_aligned)
    except Exception as e:
        print(f"ошибка: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)
    except OSError as e:
        print(f"ошибка записи {args.output}: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"walls={len(result['walls'])} rooms={len(result['rooms'])} "
          f"stairs={len(result['stairs'])} "
          f"elevators={len(result['elevators'])}")


if __name__ == "__main__":
    main()
