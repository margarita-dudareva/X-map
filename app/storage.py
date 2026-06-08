import os
import json
from qgis.core import (
    QgsVectorLayer, QgsVectorFileWriter,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCoordinateTransformContext,
    QgsProject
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


def save_layer_to_geojson(layer, floor: int,
                           layer_name: str = "points",
                           floor_filter: int = None) -> str:
    """Сохраняет слой в GeoJSON. floor_filter — сохранить только объекты этого этажа."""
    floor_dir = get_floor_dir(floor)
    filepath = os.path.join(floor_dir, f"{layer_name}.geojson")

    if floor_filter is not None:
        # Временно применяем фильтр по этажу
        old_filter = layer.subsetString()
        layer.setSubsetString(f'"floor" = {floor_filter}')

    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GeoJSON"
    options.fileEncoding = "UTF-8"

    crs_from = layer.crs()
    crs_to = QgsCoordinateReferenceSystem("EPSG:4326")
    if crs_from != crs_to:
        options.ct = QgsCoordinateTransform(
            crs_from, crs_to, QgsProject.instance())

    error, msg, _, _ = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, filepath,
        QgsCoordinateTransformContext(), options)

    if floor_filter is not None:
        # Восстанавливаем фильтр
        layer.setSubsetString(old_filter)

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


def load_project(floor: int, layer_name: str = "points") -> dict:
    """Загружает данные проекта из GeoJSON. 
    Возвращает словарь с объектами или None если файл не найден."""
    floor_dir = get_floor_dir(floor)
    filepath = os.path.join(floor_dir, f"{layer_name}.geojson")

    if not os.path.exists(filepath):
        return None

    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)

    return data

def get_recent_projects() -> list:
    """Возвращает список недавних проектов из settings.json."""
    settings_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "settings.json"
    )
    if not os.path.exists(settings_path):
        return []
    with open(settings_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("recent_projects", [])


def save_recent_project(project_dir: str):
    """Добавляет проект в список недавних."""
    settings_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "settings.json"
    )
    recent = get_recent_projects()

    # Убираем дубликат если есть
    recent = [p for p in recent if p != project_dir]
    recent.insert(0, project_dir)

    # Храним максимум 10 последних
    recent = recent[:10]

    with open(settings_path, "w", encoding="utf-8") as f:
        json.dump({"recent_projects": recent}, f,
                  ensure_ascii=False, indent=2)


def get_last_project() -> str:
    """Возвращает путь к последнему открытому проекту."""
    recent = get_recent_projects()
    return recent[0] if recent else None


def open_project_dir(project_dir: str) -> dict:
    """Загружает project.json из папки проекта."""
    manifest_path = os.path.join(project_dir, "project.json")
    if not os.path.exists(manifest_path):
        return None
    with open(manifest_path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_geojson_file(filepath: str) -> dict:
    """Загружает произвольный GeoJSON файл."""
    if not os.path.exists(filepath):
        return None
    with open(filepath, "r", encoding="utf-8") as f:
        return json.load(f)