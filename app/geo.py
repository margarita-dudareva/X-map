"""Проекция сферический Меркатор (EPSG:3857) <-> WGS84 (EPSG:4326).

Замена QgsCoordinateTransform для единственной пары CRS, которая
используется в проекте: GeoJSON на диске в WGS84 (lon/lat), карта на
холсте — в метрах Web Mercator. Чистая математика, без сторонних
библиотек.
"""
import math

R = 6378137.0  # радиус сферы Web Mercator, метры
_MAX_LAT = 85.05112878  # широта, за которой Меркатор уходит в бесконечность


def lonlat_to_3857(lon: float, lat: float) -> tuple[float, float]:
    """WGS84 (градусы) -> Web Mercator (метры)."""
    lat = max(-_MAX_LAT, min(_MAX_LAT, lat))
    x = math.radians(lon) * R
    y = R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))
    return x, y


def merc_to_lonlat(x: float, y: float) -> tuple[float, float]:
    """Web Mercator (метры) -> WGS84 (градусы)."""
    lon = math.degrees(x / R)
    lat = math.degrees(2 * math.atan(math.exp(y / R)) - math.pi / 2)
    return lon, lat
