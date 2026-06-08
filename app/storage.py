import os
import json
from qgis.core import (
    QgsVectorLayer, QgsVectorFileWriter,
    QgsCoordinateReferenceSystem, QgsCoordinateTransformContext
)


def get_project_dir() -> str:
    """Возвращает путь к папке проекта."""
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "data")


def get_floor_dir(floor: int) -> str:
    """Возвращает путь к папке этажа, создаёт если нет."""
    path = os.path.join(get_project_dir(), f"floor_{floor}")
    os.makedirs(path, exist_ok=True)
    return path


def save_layer_to_geojson(layer: QgsVectorLayer, floor: int,
                           layer_name: str = "points") -> str:
    """Сохраняет слой в GeoJSON файл. Возвращает путь к файлу."""
    floor_dir = get_floor_dir(floor)
    filepath = os.path.join(floor_dir, f"{layer_name}.geojson")

    # Настройки экспорта
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GeoJSON"
    options.fileEncoding = "UTF-8"

    # Трансформация в EPSG:4326 (стандарт GeoJSON)
    from qgis.core import QgsCoordinateTransform, QgsProject
    crs_from = layer.crs()
    crs_to = QgsCoordinateReferenceSystem("EPSG:4326")
    if crs_from != crs_to:
        options.ct = QgsCoordinateTransform(
            crs_from, crs_to, QgsProject.instance())

    crs_4326 = QgsCoordinateReferenceSystem("EPSG:4326")

    error, msg, _, _ = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer,
        filepath,
        QgsCoordinateTransformContext(),
        options
    )

    if error == QgsVectorFileWriter.NoError:
        print(f"Сохранено: {filepath}")
        return filepath
    else:
        print(f"Ошибка сохранения: {msg}")
        return ""


def save_manifest(project_name: str, layers_info: list) -> str:
    """Сохраняет манифест проекта project.json."""
    project_dir = get_project_dir()
    os.makedirs(project_dir, exist_ok=True)
    manifest = {
        "name": project_name,
        "version": "1.0",
        "layers": layers_info
    }
    path = os.path.join(project_dir, "project.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"Манифест сохранён: {path}")
    return path


def load_geojson_to_layer(filepath: str,
                           layer_name: str) -> QgsVectorLayer:
    """Загружает GeoJSON файл как векторный слой."""
    if not os.path.exists(filepath):
        return None
    layer = QgsVectorLayer(filepath, layer_name, "ogr")
    if not layer.isValid():
        print(f"Ошибка загрузки: {filepath}")
        return None
    return layer