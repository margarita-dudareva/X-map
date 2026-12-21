"""Мост к внешним компонентам (components/*).

Компоненты — самостоятельные программы без qgis/PyQt; приложение
вызывает их через subprocess.run, обмениваясь временными JSON-файлами.
Сам мост тоже не импортирует qgis/PyQt — его можно тестировать без QGIS.

Интерпретатор компонентов (нужны numpy/opencv/scipy, которых нет
в питоне QGIS) ищется в порядке:
  1. переменная окружения X_MAP_COMPONENTS_PYTHON
  2. components/.venv/bin/python (Scripts/python.exe на Windows)
  3. python3.12 в PATH
"""

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

COMPONENTS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "components")

_EARTH_R = 6378137.0  # радиус сферы Web Mercator (EPSG:3857)


def components_python() -> str:
    """Путь к интерпретатору Python для запуска компонентов."""
    env = os.environ.get("X_MAP_COMPONENTS_PYTHON")
    if env:
        return env
    venv_py = os.path.join(
        COMPONENTS_DIR, ".venv",
        "Scripts" if sys.platform == "win32" else "bin",
        "python.exe" if sys.platform == "win32" else "python")
    if os.path.exists(venv_py):
        return venv_py
    found = shutil.which("python3.12")
    if found:
        return found
    raise RuntimeError(
        "не найден Python для компонентов: создайте components/.venv "
        "или задайте X_MAP_COMPONENTS_PYTHON")


def _run(script_relpath: str, args: list, timeout: int = 300):
    """Запускает компонент; при ненулевом коде возврата — RuntimeError."""
    script = os.path.join(COMPONENTS_DIR, script_relpath)
    cmd = [components_python(), script] + args
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(
            f"{os.path.basename(script)} завершился с кодом "
            f"{proc.returncode}: {proc.stderr.strip()}")


def _run_json(script_relpath: str, payload, extra_args=(),
              input_is_file: str = None) -> dict:
    """Обмен с компонентом через временные JSON-файлы.

    payload пишется во временный входной JSON (если input_is_file не
    задан — тогда вход это существующий файл, например изображение).
    """
    fd_out, out_path = tempfile.mkstemp(suffix=".json")
    os.close(fd_out)
    in_path = input_is_file
    tmp_in = None
    try:
        if in_path is None:
            fd_in, tmp_in = tempfile.mkstemp(suffix=".json")
            with os.fdopen(fd_in, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            in_path = tmp_in
        _run(script_relpath,
             ["--input", in_path, "--output", out_path] + list(extra_args))
        with open(out_path, "r", encoding="utf-8") as f:
            return json.load(f)
    finally:
        os.unlink(out_path)
        if tmp_in:
            os.unlink(tmp_in)


# ── Обёртки компонентов ──────────────────────────────────────────────────────

def recognize_plan(image_path: str, min_wall_px: int = 4,
                   save_aligned: str = None) -> dict:
    """cadastre_recognizer: план -> {walls, rooms, stairs, elevators} (пиксели).

    save_aligned — куда записать выровненное (deskew) изображение: координаты
    результата заданы в его пикселях."""
    extra = ["--min-wall-px", str(min_wall_px)]
    if save_aligned:
        extra += ["--save-aligned", save_aligned]
    return _run_json(
        os.path.join("cadastre_recognizer", "recognize.py"),
        None, extra_args=extra, input_is_file=image_path)


def georef_points(src_points: list, dst_points: list,
                  points: list) -> list:
    """georef_tool: пиксели -> EPSG:3857 по парам точек привязки."""
    result = _run_json(
        os.path.join("georef_tool", "georef.py"),
        {"src_points": src_points, "dst_points": dst_points,
         "points": points})
    return result["points"]


def link_floors(floors: dict, tolerance: float = 1.5) -> dict:
    """floor_linker: {floors: {...}} -> {links, conflicts}."""
    return _run_json(
        os.path.join("floor_linker", "floor_linker.py"),
        floors, extra_args=["--tolerance", str(tolerance)])


# ── Конвертация в GeoJSON для object_manager.load_from_geojson ───────────────

def _merc_to_lonlat(x: float, y: float) -> list:
    """EPSG:3857 -> EPSG:4326 (load_from_geojson ждёт lon/lat)."""
    lon = math.degrees(x / _EARTH_R)
    lat = math.degrees(math.atan(math.sinh(y / _EARTH_R)))
    return [lon, lat]


def import_plan(image_path: str, src_points: list, dst_points: list,
                floor: int, min_wall_px: int = 4) -> dict:
    """Полный конвейер: распознавание -> привязка -> GeoJSON.

    src_points/dst_points — пары привязки (пиксели плана -> EPSG:3857).
    Возвращает FeatureCollection (EPSG:4326), пригодный для
    object_manager.load_from_geojson.
    """
    recog = recognize_plan(image_path, min_wall_px)

    # Все пиксельные координаты преобразуем одним вызовом georef_tool
    flat = []
    for wall in recog["walls"]:
        flat.extend(wall)
    for room in recog["rooms"]:
        flat.extend(room)
    flat.extend(recog["stairs"])
    flat.extend(recog["elevators"])
    if not flat:
        return {"type": "FeatureCollection", "features": []}

    merc = georef_points(src_points, dst_points, flat)
    lonlat = [_merc_to_lonlat(x, y) for x, y in merc]

    features = []
    pos = 0

    def take(n):
        nonlocal pos
        chunk = lonlat[pos:pos + n]
        pos += n
        return chunk

    for i, wall in enumerate(recog["walls"], 1):
        features.append({
            "type": "Feature",
            "geometry": {"type": "LineString",
                         "coordinates": take(len(wall))},
            "properties": {"id": f"W-{floor}-{i:03d}",
                           "floor": floor, "type": "wall"},
        })
    for i, room in enumerate(recog["rooms"], 1):
        features.append({
            "type": "Feature",
            "geometry": {"type": "Polygon",
                         "coordinates": [take(len(room))]},
            "properties": {"id": f"R-{floor}-{i:03d}",
                           "floor": floor, "type": "room"},
        })
    for i, _ in enumerate(recog["stairs"], 1):
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": take(1)[0]},
            "properties": {"id": f"S-{floor}-{i:03d}",
                           "floor": floor, "type": "stair"},
        })
    for i, _ in enumerate(recog["elevators"], 1):
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": take(1)[0]},
            "properties": {"id": f"L-{floor}-{i:03d}",
                           "floor": floor, "type": "elevator"},
        })

    return {"type": "FeatureCollection", "features": features}
