"""georef_tool — привязка плана к карте аффинным преобразованием.

Вычисляет по парам точек (пиксели плана -> координаты EPSG:3857)
аффинное преобразование методом наименьших квадратов.

API:
    fit(src_points, dst_points) -> matrix (numpy 3x3)
    transform(points, matrix)   -> [[x, y], ...]

CLI (для вызова из приложения через subprocess):
    georef.py --input in.json --output out.json
    in.json:  { "src_points": [[x,y]x>=3], "dst_points": [[x,y]...],
                "points": [[x,y], ...] }
    out.json: { "matrix": [[...]x3], "points": [[x,y], ...] }

Чистый Python 3.12 + numpy. Без qgis/PyQt.
"""

import argparse
import json
import sys

import numpy as np


def fit(src_points, dst_points) -> np.ndarray:
    """Аффинное преобразование src -> dst по методу наименьших квадратов.

    src_points, dst_points — последовательности пар [x, y], минимум 3 пары.
    Возвращает однородную матрицу 3x3:
        [[a, b, c],
         [d, e, f],
         [0, 0, 1]]
    где x' = a*x + b*y + c, y' = d*x + e*y + f.

    ValueError — если пар меньше 3, длины не совпадают или точки
    вырождены (коллинеарны).
    """
    src = np.asarray(src_points, dtype=float)
    dst = np.asarray(dst_points, dtype=float)

    if src.ndim != 2 or src.shape[1] != 2:
        raise ValueError("src_points должен быть последовательностью пар [x, y]")
    if dst.ndim != 2 or dst.shape[1] != 2:
        raise ValueError("dst_points должен быть последовательностью пар [x, y]")
    if len(src) != len(dst):
        raise ValueError(
            f"число точек не совпадает: {len(src)} != {len(dst)}")
    if len(src) < 3:
        raise ValueError("нужно минимум 3 пары точек")

    n = len(src)
    # Система A @ p = b для p = (a, b, c, d, e, f)
    a_mat = np.zeros((2 * n, 6))
    b_vec = np.zeros(2 * n)
    a_mat[0::2, 0] = src[:, 0]
    a_mat[0::2, 1] = src[:, 1]
    a_mat[0::2, 2] = 1.0
    a_mat[1::2, 3] = src[:, 0]
    a_mat[1::2, 4] = src[:, 1]
    a_mat[1::2, 5] = 1.0
    b_vec[0::2] = dst[:, 0]
    b_vec[1::2] = dst[:, 1]

    params, _, rank, _ = np.linalg.lstsq(a_mat, b_vec, rcond=None)
    if rank < 6:
        raise ValueError(
            "точки вырождены (коллинеарны) — преобразование не определяется")

    matrix = np.array([
        [params[0], params[1], params[2]],
        [params[3], params[4], params[5]],
        [0.0, 0.0, 1.0],
    ])
    return matrix


def transform(points, matrix) -> list:
    """Применяет аффинную матрицу 3x3 к точкам. Возвращает [[x, y], ...]."""
    pts = np.asarray(points, dtype=float)
    single = pts.ndim == 1
    pts = np.atleast_2d(pts)
    if pts.shape[1] != 2:
        raise ValueError("points должен быть парой или списком пар [x, y]")
    m = np.asarray(matrix, dtype=float)
    if m.shape != (3, 3):
        raise ValueError("matrix должна быть 3x3")

    homo = np.hstack([pts, np.ones((len(pts), 1))])
    out = (m @ homo.T).T[:, :2]
    result = out.tolist()
    return result[0] if single else result


def main():
    parser = argparse.ArgumentParser(
        description="Аффинная привязка: пиксели плана -> EPSG:3857")
    parser.add_argument("--input", required=True,
                        help="JSON: src_points, dst_points, points")
    parser.add_argument("--output", required=True, help="выходной JSON")
    args = parser.parse_args()

    try:
        with open(args.input, "r", encoding="utf-8") as f:
            data = json.load(f)
        matrix = fit(data["src_points"], data["dst_points"])
        points = transform(data.get("points", []), matrix)
        result = {"matrix": matrix.tolist(), "points": points}
    except KeyError as e:
        print(f"ошибка: во входном JSON нет поля {e}", file=sys.stderr)
        sys.exit(2)
    except (OSError, json.JSONDecodeError, ValueError) as e:
        print(f"ошибка: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False)
    except OSError as e:
        print(f"ошибка записи {args.output}: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
