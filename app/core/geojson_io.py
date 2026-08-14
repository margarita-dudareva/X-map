"""GeoJSON без GDAL: замена QgsVectorFileWriter/QgsCoordinateTransform.

Данные на диске — в WGS84 (как и раньше), холст/feature_store работают в
Web Mercator (EPSG:3857) — пересчёт через geo.py. Полигон без дыр: одно
кольцо в geometry.coordinates, как и раньше (QgsGeometry.fromPolygonXY).
"""
from __future__ import annotations

import json
import os

from .geo import lonlat_to_3857, merc_to_lonlat

_GEOJSON_TYPE = {"Point": "Point", "Line": "LineString", "Polygon": "Polygon",
                  "Relation": "LineString"}
# У Line и Relation одинаковый GeoJSON-тип (LineString) — при обратном
# разборе тип geom_type для них выбирается не по геометрии, а по тому, из
# какого файла фичи загружены (см. ProjectManager._save_candidates,
# сохраняющий Point/Line/Polygon/Relation в отдельные файлы), поэтому здесь
# для парсинга сопоставляем LineString с "Line" по умолчанию.
_FROM_GEOJSON_TYPE = {"Point": "Point", "LineString": "Line", "Polygon": "Polygon"}


def _geometry_to_lonlat(geom_type: str, geometry):
    if geom_type == "Point":
        x, y = geometry
        return list(merc_to_lonlat(x, y))
    if geom_type in ("Line", "Relation"):
        return [list(merc_to_lonlat(x, y)) for x, y in geometry]
    if geom_type == "Polygon":
        return [[list(merc_to_lonlat(x, y)) for x, y in geometry]]
    raise ValueError(f"неизвестный тип геометрии: {geom_type}")


def _geometry_from_lonlat(geojson_type: str, coords):
    geom_type = _FROM_GEOJSON_TYPE.get(geojson_type)
    if geom_type == "Point":
        lon, lat = coords
        return geom_type, lonlat_to_3857(lon, lat)
    if geom_type == "Line":
        return geom_type, [lonlat_to_3857(lon, lat) for lon, lat in coords]
    if geom_type == "Polygon":
        ring = coords[0]
        return geom_type, [lonlat_to_3857(lon, lat) for lon, lat in ring]
    return None, None


def feature_to_geojson(geom_type: str, feature: dict) -> dict:
    """feature — {"geometry": ..., "attrs": {...}} из feature_store."""
    return {
        "type": "Feature",
        "properties": dict(feature["attrs"]),
        "geometry": {
            "type": _GEOJSON_TYPE[geom_type],
            "coordinates": _geometry_to_lonlat(geom_type, feature["geometry"]),
        },
    }


def features_to_feature_collection(geom_type: str, features: list,
                                    name: str = "") -> dict:
    return {
        "type": "FeatureCollection",
        "name": name,
        "crs": {"type": "name",
                "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": [feature_to_geojson(geom_type, f) for f in features],
    }


def save_geojson(geom_type: str, features: list, filepath: str,
                  name: str = "") -> str:
    data = features_to_feature_collection(geom_type, features, name)
    dirname = os.path.dirname(filepath)
    if dirname:
        os.makedirs(dirname, exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return filepath


def load_geojson_file(filepath: str) -> dict | None:
    if not os.path.exists(filepath):
        return None
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)


def parse_features(data: dict) -> list:
    """Возвращает [(geom_type, geometry_3857, properties), ...] из
    распарсенного GeoJSON (properties — словарь свойств фичи как есть)."""
    result = []
    for feat in data.get("features", []):
        geom = feat.get("geometry") or {}
        coords = geom.get("coordinates")
        if not coords:
            continue
        geom_type, geometry = _geometry_from_lonlat(geom.get("type", ""), coords)
        if geom_type is None:
            continue
        properties = feat.get("properties", {})
        if geom_type == "Line" and "from" in properties and "to" in properties:
            # У Line и Relation (3.2.5) одинаковый GeoJSON-тип LineString —
            # различить их можно только по properties: from/to бывают
            # только у Relation (см. SCHEMAS в feature_store.py).
            geom_type = "Relation"
        result.append((geom_type, geometry, properties))
    return result
