"""Импорт готовых JSON с распознанным планом в слои редактора плана.

Понимает два формата (координаты — пиксели картинки плана, y вниз):

1. «комнаты» (level*_rooms.json):
   {"image", "size", "rooms": [{"id", "area_px", "center", "polygon"}],
    "doors": [{"id", "center", "rooms": [id, ...]}], "graph": [[id, id], ...]}
   -> слои «Комнаты» (Polygon), «Двери (центры)» (Point), «Граф» (Line между
   центрами комнат, по умолчанию скрыт).

2. «вектор» (level*_vector.json):
   {"image", "size", "walls": [[[x, y], ...], ...], "doors": [[[x, y], ...], ...]}
   -> слои «Стены» (Line — контуры стен, как их отдал трассировщик: часть
   замкнута, часть нет, поэтому не полигоны) и «Двери (контуры)» (Polygon).

Чистые функции без Tk. id берутся из источника ("room-12", "door-3", ...) —
по ним объекты можно сверять с исходным файлом.
"""
from __future__ import annotations

import os

from .plan_io import to_canvas

FORMAT_ROOMS = "rooms"
FORMAT_VECTOR = "vector"

LAYER_ROOMS = "Комнаты"
LAYER_DOOR_POINTS = "Двери (центры)"
LAYER_GRAPH = "Граф"
LAYER_WALLS = "Стены"
LAYER_DOOR_SHAPES = "Двери (контуры)"

COLORS = {
    LAYER_ROOMS: "#1D9E75",
    LAYER_DOOR_POINTS: "#D81B9A",
    LAYER_GRAPH: "#D68910",
    LAYER_WALLS: "#C0392B",
    LAYER_DOOR_SHAPES: "#185FA5",
}

# Комнаты красим по кругу: с одним цветом заливка сливается в сплошное
# пятно и границы между помещениями не читаются (как на level*_rooms.png).
ROOM_PALETTE = ["#1D9E75", "#2E86C1", "#D68910", "#8E44AD", "#C0392B",
                "#16A085", "#B7950B", "#5D6D7E", "#D81B9A", "#7D6608"]

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".tif", ".tiff")


def detect_format(data) -> str | None:
    if not isinstance(data, dict):
        return None
    rooms = data.get("rooms")
    if isinstance(rooms, list) and (not rooms or (
            isinstance(rooms[0], dict) and "polygon" in rooms[0])):
        return FORMAT_ROOMS
    if isinstance(data.get("walls"), list):
        return FORMAT_VECTOR
    return None


def _ring(points) -> list:
    """Полигон без замыкающей копии первой вершины (в store кольцо не
    замкнуто явно)."""
    pts = [tuple(map(float, p)) for p in points]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts.pop()
    return pts


def _layer(name: str, visible: bool = True) -> dict:
    return {"name": name, "visible": visible, "locked": False}


def _attrs(layer: str, floor: int, kind: str, color: str = None, **extra) -> dict:
    return {"floor": floor, "layer": layer, "type": kind,
            "color": color or COLORS[layer], **extra}


def parse_import(data, floor: int = 1) -> dict:
    """-> {"format", "size", "image", "layers": [...], "features":
    [(geom_type, geometry_canvas, attrs), ...]}. ValueError — если файл не
    похож ни на один из форматов."""
    fmt = detect_format(data)
    if fmt == FORMAT_ROOMS:
        layers, features = _parse_rooms(data, floor)
    elif fmt == FORMAT_VECTOR:
        layers, features = _parse_vector(data, floor)
    else:
        raise ValueError(
            "неизвестный формат: ждём JSON с ключом rooms (комнаты) или walls (стены)")
    size = data.get("size")
    return {"format": fmt,
            "size": tuple(size) if isinstance(size, (list, tuple)) and len(size) == 2 else None,
            "image": data.get("image"), "layers": layers, "features": features}


def _parse_rooms(data: dict, floor: int):
    features, centers = [], {}
    for index, room in enumerate(data["rooms"]):
        ring = _ring(room["polygon"])
        if len(ring) < 3:
            continue
        rid = room["id"]
        centers[rid] = room.get("center")
        features.append(("Polygon", to_canvas("Polygon", ring), _attrs(
            LAYER_ROOMS, floor, "room", color=ROOM_PALETTE[index % len(ROOM_PALETTE)],
            id=f"room-{rid}", name=str(rid),
            src_id=rid, area_px=room.get("area_px", 0))))
    for door in data.get("doors", []):
        cx, cy = door["center"]
        rooms = ",".join(str(r) for r in door.get("rooms", []))
        features.append(("Point", to_canvas("Point", (cx, cy)), _attrs(
            LAYER_DOOR_POINTS, floor, "door", id=f"door-{door['id']}",
            src_id=door["id"], rooms=rooms)))
    for a, b in data.get("graph", []):
        if centers.get(a) and centers.get(b):
            features.append(("Line", to_canvas("Line", [centers[a], centers[b]]),
                             _attrs(LAYER_GRAPH, floor, "link",
                                    id=f"link-{a}-{b}", rooms=f"{a},{b}",
                                    stroke_width=1.0)))
    layers = [_layer(LAYER_ROOMS), _layer(LAYER_DOOR_POINTS),
              _layer(LAYER_GRAPH, visible=False)]
    return layers, features


def _parse_vector(data: dict, floor: int):
    features = []
    for i, wall in enumerate(data["walls"], 1):
        if len(wall) >= 2:
            features.append(("Line", to_canvas("Line", wall), _attrs(
                LAYER_WALLS, floor, "wall", id=f"wall-{i}", stroke_width=1.0)))
    for i, door in enumerate(data.get("doors", []), 1):
        ring = _ring(door)
        if len(ring) >= 3:
            features.append(("Polygon", to_canvas("Polygon", ring), _attrs(
                LAYER_DOOR_SHAPES, floor, "door", id=f"doorshape-{i}",
                stroke_width=1.0)))
    return [_layer(LAYER_WALLS), _layer(LAYER_DOOR_SHAPES)], features


def find_image(image_name, json_path: str) -> str | None:
    """Ищет картинку плана рядом с JSON по полю "image" ("level3" или
    "level3.png" — без расширения пробуем типичные)."""
    if not image_name:
        return None
    base_dir = os.path.dirname(os.path.abspath(json_path))
    stem = os.path.join(base_dir, str(image_name))
    candidates = [stem] + [stem + ext for ext in IMAGE_EXTENSIONS]
    for candidate in candidates:
        if os.path.isfile(candidate) and candidate.lower().endswith(IMAGE_EXTENSIONS):
            return candidate
    return None
