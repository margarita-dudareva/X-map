"""Проект/манифест/недавние файлы — qgis-свободная часть storage.py.

storage.py целиком импортирует qgis.core (даже для этих чисто json/os
функций) — в среде без QGIS сам факт "from qgis.core import ..." наверху
файла уронит импорт. Поэтому здесь отдельная копия только той части,
которая никогда и не была qgis-специфичной; save_layer_to_geojson/
load_geojson_to_layer (единственные, что реально трогали qgis) заменяет
geojson_io.py.
"""
from __future__ import annotations

import json
import os


def get_project_dir() -> str:
    base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "data")


def get_floor_dir(floor: int, project_dir: str = None) -> str:
    base = project_dir or get_project_dir()
    path = os.path.join(base, f"floor_{floor}")
    os.makedirs(path, exist_ok=True)
    return path


def save_manifest(project_name: str, layers_info: list,
                   project_dir: str = None) -> str:
    project_dir = project_dir or get_project_dir()
    os.makedirs(project_dir, exist_ok=True)
    manifest = {"name": project_name, "version": "1.0", "layers": layers_info}
    path = os.path.join(project_dir, "project.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return path


def open_project_dir(project_dir: str) -> dict | None:
    manifest_path = os.path.join(project_dir, "project.json")
    if not os.path.exists(manifest_path):
        return None
    with open(manifest_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _settings_path() -> str:
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "settings.json")


def get_recent_projects() -> list:
    path = _settings_path()
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f).get("recent_projects", [])


def save_recent_project(project_dir: str):
    recent = [p for p in get_recent_projects() if p != project_dir]
    recent.insert(0, project_dir)
    recent = recent[:10]
    with open(_settings_path(), "w", encoding="utf-8") as f:
        json.dump({"recent_projects": recent}, f, ensure_ascii=False, indent=2)


def get_last_project() -> str | None:
    recent = get_recent_projects()
    return recent[0] if recent else None
