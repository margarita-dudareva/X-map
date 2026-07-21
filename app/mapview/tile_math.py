"""Математика тайловой сетки XYZ (Web Mercator), схема как у OSM: тайлы
256x256, z/x/y, y=0 сверху (север). Чистая математика — без сети, без
cv2/tkinter, замена ручного расчёта, который раньше QGIS делал сам внутри
провайдера "type=xyz&url=...".
"""
import math

from core.geo import R

TILE_SIZE = 256
EARTH_CIRCUMFERENCE = 2 * math.pi * R  # полный периметр мира в EPSG:3857, метры


def native_mupp(z: int) -> float:
    """Метров на пиксель на "родном" разрешении тайла уровня z."""
    return EARTH_CIRCUMFERENCE / (TILE_SIZE * 2 ** z)


def zoom_for_scale(meters_per_pixel: float, zmin: int = 0, zmax: int = 19) -> int:
    """Ближайший целочисленный уровень зума под текущий масштаб холста."""
    ideal = math.log2(EARTH_CIRCUMFERENCE / (TILE_SIZE * meters_per_pixel))
    z = round(ideal)
    return max(zmin, min(zmax, z))


def tile_size_m(z: int) -> float:
    return EARTH_CIRCUMFERENCE / (2 ** z)


def tile_index(x: float, y: float, z: int):
    """Индекс тайла (tx, ty), содержащего точку (x, y) в EPSG:3857."""
    size = tile_size_m(z)
    tx = math.floor((x + EARTH_CIRCUMFERENCE / 2) / size)
    ty = math.floor((EARTH_CIRCUMFERENCE / 2 - y) / size)
    n = 2 ** z
    return tx % n, max(0, min(n - 1, ty))


def tile_origin(tx: int, ty: int, z: int):
    """Координаты (x, y) северо-западного (верхнего левого) угла тайла."""
    size = tile_size_m(z)
    x = tx * size - EARTH_CIRCUMFERENCE / 2
    y = EARTH_CIRCUMFERENCE / 2 - ty * size
    return x, y


def visible_tiles(center_x: float, center_y: float, meters_per_pixel: float,
                   width_px: float, height_px: float, z: int):
    """Список (tx, ty, z) тайлов, покрывающих видимую область, с запасом
    в один тайл по каждому краю (чтобы не мигало при панораме)."""
    half_w_m = (width_px / 2) * meters_per_pixel
    half_h_m = (height_px / 2) * meters_per_pixel
    x0, y0 = center_x - half_w_m, center_y - half_h_m
    x1, y1 = center_x + half_w_m, center_y + half_h_m

    tx0, ty0 = tile_index(x0, y1, z)  # верх-лево: max y (север) = верх
    tx1, ty1 = tile_index(x1, y0, z)  # низ-право

    n = 2 ** z
    tiles = []
    for ty in range(max(0, ty0 - 1), min(n, ty1 + 2)):
        for tx in range(tx0 - 1, tx1 + 2):
            tiles.append((tx % n, ty, z))
    return tiles
