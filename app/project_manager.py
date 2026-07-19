"""Управление проектом: сохранение, загрузка, недавние файлы."""

import os

from qgis.PyQt.QtWidgets import (
    QAction, QMenu, QFileDialog, QMessageBox, QInputDialog
)

from storage import (
    save_layer_to_geojson, save_manifest,
    get_last_project, save_recent_project,
    get_recent_projects, open_project_dir,
    load_geojson_file, get_project_dir
)


class ProjectManager:
    """Отвечает за открытие, сохранение и историю проектов."""

    def __init__(self, main_window, object_mgr, status):
        self.mw         = main_window
        self.obj_mgr    = object_mgr
        self.status     = status
        self._project_dir = None

    # ─── МЕНЮ НЕДАВНИХ ───────────────────────────────────────────────────────

    def build_recent_menu(self, parent_menu: QMenu):
        """Создаёт подменю «Недавние проекты» и возвращает его."""
        self.recent_menu = QMenu("Недавние проекты", self.mw)
        parent_menu.addMenu(self.recent_menu)
        self.refresh_recent_menu()
        return self.recent_menu

    def refresh_recent_menu(self):
        self.recent_menu.clear()
        recent = get_recent_projects()
        if not recent:
            act = QAction("Нет недавних проектов", self.mw)
            act.setEnabled(False)
            self.recent_menu.addAction(act)
            return
        for path in recent:
            name = os.path.basename(path)
            act = QAction(f"{name}  ({path})", self.mw)
            act.triggered.connect(
                lambda checked, p=path: self.load_from_dir(p))
            self.recent_menu.addAction(act)

    # ─── НОВЫЙ ПРОЕКТ ────────────────────────────────────────────────────────

    def new_project(self):
        reply = QMessageBox.question(
            self.mw, "Новый проект",
            "Создать новый проект? Несохранённые изменения будут потеряны.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self.obj_mgr.clear()
            self._project_dir = None
            self.mw.setWindowTitle("Indoor Mapping Tool — Новый проект")
            self.status.showMessage("Новый проект создан", 3000)

    # ─── ОТКРЫТИЕ ────────────────────────────────────────────────────────────

    def open_dialog(self):
        folder = QFileDialog.getExistingDirectory(
            self.mw, "Выберите папку проекта",
            os.path.expanduser("~"))
        if folder:
            self.load_from_dir(folder)

    def open_geojson_dialog(self):
        filepath, _ = QFileDialog.getOpenFileName(
            self.mw, "Открыть GeoJSON файл",
            os.path.expanduser("~"),
            "GeoJSON файлы (*.geojson);;Все файлы (*)")
        if filepath:
            data = load_geojson_file(filepath)
            if data:
                self.obj_mgr.load_from_geojson(
                    data, self.obj_mgr.current_floor)
                self.status.showMessage(
                    f"Загружен: {os.path.basename(filepath)}", 4000)
            else:
                self.status.showMessage("Ошибка загрузки файла", 3000)

    def import_plan_dialog(self):
        """Импорт плана этажа: распознавание + привязка через components/."""
        image, _ = QFileDialog.getOpenFileName(
            self.mw, "Изображение плана этажа",
            os.path.expanduser("~"),
            "Изображения (*.png *.jpg *.jpeg);;Все файлы (*)")
        if not image:
            return

        georef_file, _ = QFileDialog.getOpenFileName(
            self.mw,
            "Файл привязки JSON: {src_points: [[px,py]x3], "
            "dst_points: [[x,y] EPSG:3857]}",
            os.path.dirname(image),
            "JSON (*.json);;Все файлы (*)")
        if not georef_file:
            return

        floor, ok = QInputDialog.getInt(
            self.mw, "Импорт плана", "Этаж:", 1, -10, 200)
        if not ok:
            return

        try:
            import json as _json
            with open(georef_file, "r", encoding="utf-8") as f:
                pairs = _json.load(f)
            from components_bridge import import_plan
            geojson = import_plan(
                image, pairs["src_points"], pairs["dst_points"], floor)
        except Exception as e:
            QMessageBox.critical(
                self.mw, "Импорт плана", f"Ошибка: {e}")
            return

        self.obj_mgr.load_from_geojson(geojson, floor)
        self.status.showMessage(
            f"Импортировано объектов: {len(geojson['features'])}", 5000)

    def auto_load_last(self):
        """Загружает последний открытый проект при старте."""
        last = get_last_project()
        if last and os.path.exists(last):
            self.load_from_dir(last)
        else:
            default = get_project_dir()
            if os.path.exists(os.path.join(default, "project.json")):
                self.load_from_dir(default)

    def load_from_dir(self, project_dir: str):
        manifest = open_project_dir(project_dir)
        if not manifest:
            self.status.showMessage(
                f"Не найден project.json в {project_dir}", 4000)
            return
        self.obj_mgr.clear()
        self._project_dir = project_dir

        for layer_info in manifest.get("layers", []):
            filepath = os.path.join(project_dir, layer_info["file"])
            data = load_geojson_file(filepath)
            if data:
                self.obj_mgr.load_from_geojson(
                    data, layer_info.get("floor", 1))

        save_recent_project(project_dir)
        self.refresh_recent_menu()
        name = manifest.get("name", os.path.basename(project_dir))
        self.mw.setWindowTitle(f"Indoor Mapping Tool — {name}")
        self.status.showMessage(f"Проект загружен: {name}", 4000)

    # ─── СОХРАНЕНИЕ ──────────────────────────────────────────────────────────

    def save(self):
        project_dir = self._project_dir or get_project_dir()
        os.makedirs(project_dir, exist_ok=True)

        # Собираем все уникальные этажи из объектов
        floors = set(o.get("floor", 1)
                     for o in self.obj_mgr.get_all())
        if not floors:
            floors = {self.obj_mgr.current_floor}

        layers_info = []
        saved_ok = True

        for floor in sorted(floors):
            for layer, name in [
                (self.obj_mgr.point_layer,   "points"),
                (self.obj_mgr.line_layer,    "lines"),
                (self.obj_mgr.polygon_layer, "polygons"),
            ]:
                # Проверяем есть ли объекты этого этажа в слое
                has_features = any(
                    True for f in layer.getFeatures()
                    if f["floor"] == floor
                )
                if not has_features:
                    continue

                path = save_layer_to_geojson(
                    layer, floor=floor,
                    layer_name=name,
                    floor_filter=floor)
                if path:
                    layers_info.append({
                        "name": name, "floor": floor,
                        "file": f"floor_{floor}/{name}.geojson",
                        "type": name
                    })
                else:
                    saved_ok = False

        if saved_ok:
            save_manifest("Мой проект", layers_info)
            save_recent_project(project_dir)
            self.refresh_recent_menu()
            self.status.showMessage(
                f"Сохранено → {project_dir}", 5000)
        else:
            self.status.showMessage("Ошибка сохранения!", 3000)