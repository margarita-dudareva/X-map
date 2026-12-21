"""Файл плана для «Редактора плана»: объекты в локальных координатах плана.

Координаты на диске — пиксели изображения плана (x вправо, y ВНИЗ), как их
отдаёт распознаватель и как их будет ждать georef_tool при последующей
привязке к карте. На холсте редактора ось Y смотрит вверх (как у MapCanvas),
поэтому при загрузке/сохранении y инвертируется — см. to_canvas/from_canvas.

Формат (plan.json):
{
  "version": 1,
  "image": "путь/к/подложке.png",   # относительно файла плана, если можно
  "image_size": [ширина, высота],
  "floor": 1,
  "layers": [{"name": "Комнаты", "visible": true, "locked": false}, ...],
  "features": [{"type": "Polygon", "geometry": [[x, y], ...],
                "attrs": {...}}, ...]
}
"""
from __future__ import annotations

import json
import os

PLAN_VERSION = 1
GEOM_TYPES = ("Point", "Line", "Polygon", "Relation")


def to_canvas(geom_type: str, geometry):
    """Пиксели плана (y вниз) -> координаты холста редактора (y вверх)."""
    if geom_type == "Point":
        return (float(geometry[0]), -float(geometry[1]))
    return [(float(x), -float(y)) for x, y in geometry]


def from_canvas(geom_type: str, geometry):
    """Обратное преобразование: холст -> пиксели плана (списки для JSON)."""
    if geom_type == "Point":
        return [geometry[0], -geometry[1]]
    return [[x, -y] for x, y in geometry]


LAYER_WALLS, LAYER_ROOMS, LAYER_STAIRS = "Стены", "Комнаты", "Лестницы и лифты"


def recognition_to_features(recog: dict, floor: int = 1) -> list:
    """Результат recognize_plan -> [(geom_type, geometry_canvas, attrs), ...].
    Стены — Line type=wall (слой «Стены»), комнаты — Polygon type=room
    («Комнаты»), лестницы/лифты — Point type=stair/elevator («Лестницы и
    лифты»). id не задаём: их выдаёт ObjectManager."""
    out = []
    for wall in recog.get("walls", []):
        if len(wall) >= 2:
            out.append(("Line", to_canvas("Line", wall),
                        {"floor": floor, "type": "wall", "layer": LAYER_WALLS}))
    for room in recog.get("rooms", []):
        if len(room) >= 3:
            out.append(("Polygon", to_canvas("Polygon", room),
                        {"floor": floor, "type": "room", "layer": LAYER_ROOMS}))
    for pt in recog.get("stairs", []):
        out.append(("Point", to_canvas("Point", pt),
                    {"floor": floor, "type": "stair", "layer": LAYER_STAIRS}))
    for pt in recog.get("elevators", []):
        out.append(("Point", to_canvas("Point", pt),
                    {"floor": floor, "type": "elevator", "layer": LAYER_STAIRS}))
    return out


def save_plan(path: str, image_path: str | None, image_size, floor: int,
              store, layers: list | None = None) -> None:
    """Пишет план в JSON. Путь к подложке хранится относительно файла плана
    (проект можно переносить вместе с картинкой), если они на одном диске."""
    image = None
    if image_path:
        try:
            image = os.path.relpath(image_path, os.path.dirname(os.path.abspath(path)))
        except ValueError:  # другой диск на Windows
            image = image_path
    features = []
    for geom_type in GEOM_TYPES:
        for feature in store.all_features(geom_type):  # все, в т.ч. скрытых слоёв
            features.append({
                "type": geom_type,
                "geometry": from_canvas(geom_type, feature["geometry"]),
                "attrs": dict(feature["attrs"]),
            })
    data = {
        "version": PLAN_VERSION,
        "image": image,
        "image_size": list(image_size) if image_size else None,
        "floor": floor,
        "layers": layers or [],
        "features": features,
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)  # не оставляем полузаписанный файл при сбое


def load_plan(path: str) -> dict:
    """Читает план. Возвращает {"image": абсолютный путь|None, "image_size",
    "floor", "layers": [{"name","visible","locked"}], "features":
    [(geom_type, geometry_canvas, attrs), ...]}."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if data.get("version") != PLAN_VERSION:
        raise ValueError(f"неизвестная версия плана: {data.get('version')}")
    image = data.get("image")
    if image and not os.path.isabs(image):
        image = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(path)), image))
    features = []
    for item in data.get("features", []):
        geom_type = item["type"]
        if geom_type not in GEOM_TYPES:
            continue
        features.append((geom_type, to_canvas(geom_type, item["geometry"]),
                         dict(item.get("attrs", {}))))
    return {"image": image, "image_size": data.get("image_size"),
            "floor": data.get("floor", 1),
            "layers": list(data.get("layers", [])), "features": features}
