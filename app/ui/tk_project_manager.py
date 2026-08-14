"""Открытие/сохранение проекта — диалоги на tkinter вместо Qt (замена
project_manager.py). Манифест/недавние проекты — tk_storage.py, GeoJSON —
geojson_io.py (оба без qgis); components_bridge.py уже не трогает qgis —
используется как есть.
"""
import json
import os
import tkinter
from tkinter import filedialog, messagebox, simpledialog, ttk

import components_bridge
from . import tk_storage as storage
from core.geojson_io import save_geojson, load_geojson_file, parse_features


class ProjectManager:
    """status — любой объект с методом .show(text, timeout_ms=...)."""

    def __init__(self, root, obj_mgr, left_panel, status, on_project_loaded=None):
        self.root = root
        self.obj_mgr = obj_mgr
        self.left_panel = left_panel
        self.status = status
        self.on_project_loaded = on_project_loaded or (lambda: None)
        self._project_dir = None
        self.recent_menu = None

    # ─── меню недавних ───────────────────────────────────────────────────

    def build_recent_menu(self, parent_menu: tkinter.Menu) -> tkinter.Menu:
        self.recent_menu = tkinter.Menu(parent_menu, tearoff=0)
        parent_menu.add_cascade(label="Недавние проекты", menu=self.recent_menu)
        self.refresh_recent_menu()
        return self.recent_menu

    def refresh_recent_menu(self):
        if self.recent_menu is None:
            return
        self.recent_menu.delete(0, "end")
        recent = storage.get_recent_projects()
        if not recent:
            self.recent_menu.add_command(label="Нет недавних проектов", state="disabled")
            return
        for path in recent:
            self.recent_menu.add_command(
                label=f"{os.path.basename(path)}  ({path})",
                command=lambda p=path: self.load_from_dir(p))

    # ─── новый проект ────────────────────────────────────────────────────

    def new_project(self):
        if not messagebox.askyesno(
                "Новый проект",
                "Создать новый проект? Несохранённые изменения будут потеряны."):
            return
        self.obj_mgr.clear()
        self._project_dir = None
        self.left_panel.clear_files()
        self.root.title("Indoor Mapping Tool — Новый проект")
        self.status.show("Новый проект создан")

    # ─── открытие ────────────────────────────────────────────────────────

    def open_dialog(self):
        folder = filedialog.askdirectory(
            title="Выберите папку проекта", initialdir=os.path.expanduser("~"))
        if folder:
            self.load_from_dir(folder)

    def open_geojson_dialog(self):
        filepath = filedialog.askopenfilename(
            title="Открыть GeoJSON файл", initialdir=os.path.expanduser("~"),
            filetypes=[("GeoJSON файлы", "*.geojson"), ("Все файлы", "*.*")])
        if filepath:
            self._load_geojson_path(filepath)

    def _load_geojson_path(self, filepath: str):
        data = load_geojson_file(filepath)
        if not data:
            self.status.show("Ошибка загрузки файла")
            return
        parsed = parse_features(data)
        self.obj_mgr.load_features(parsed, self.obj_mgr.current_floor)
        self.left_panel.add_file(filepath)
        self.status.show(f"Загружен: {os.path.basename(filepath)}")

    def import_plan_dialog(self):
        image = filedialog.askopenfilename(
            title="Изображение плана этажа", initialdir=os.path.expanduser("~"),
            filetypes=[("Изображения", "*.png *.jpg *.jpeg"), ("Все файлы", "*.*")])
        if not image:
            return
        georef_file = filedialog.askopenfilename(
            title="Файл привязки JSON: src_points/dst_points",
            initialdir=os.path.dirname(image),
            filetypes=[("JSON", "*.json"), ("Все файлы", "*.*")])
        if not georef_file:
            return
        floor = simpledialog.askinteger(
            "Импорт плана", "Этаж:", initialvalue=1, minvalue=-10, maxvalue=200)
        if floor is None:
            return
        self._import_plan(image, georef_file, floor)

    def _import_plan(self, image: str, georef_file: str, floor: int):
        try:
            with open(georef_file, "r", encoding="utf-8") as f:
                pairs = json.load(f)
            geojson = components_bridge.import_plan(
                image, pairs["src_points"], pairs["dst_points"], floor)
        except Exception as e:
            messagebox.showerror("Импорт плана", f"Ошибка: {e}")
            return
        parsed = parse_features(geojson)
        self.obj_mgr.load_features(parsed, floor)
        self.status.show(f"Импортировано объектов: {len(geojson['features'])}")

    # ─── файлы из левой панели ───────────────────────────────────────────

    def open_file_from_panel(self, path: str):
        data = load_geojson_file(path)
        if not data:
            self.status.show(f"Не удалось открыть: {path}")
            return
        existing = {o["id"] for o in self.obj_mgr.get_all()}
        parsed = parse_features(data)
        new_parsed = [(gt, geom, props) for gt, geom, props in parsed
                      if props.get("id") not in existing]
        if new_parsed:
            self.obj_mgr.load_features(new_parsed, self.obj_mgr.current_floor)
        self.left_panel.add_file(path)
        skipped = len(parsed) - len(new_parsed)
        msg = f"Загружено объектов: {len(new_parsed)}"
        if skipped:
            msg += f" (уже открыты: {skipped})"
        self.status.show(msg)

    def remove_file_from_panel(self, path: str):
        data = load_geojson_file(path)
        removed = 0
        if data:
            for geom_type, _, props in parse_features(data):
                obj_id = props.get("id")
                if obj_id and self.obj_mgr.store.find(geom_type, obj_id):
                    self.obj_mgr.delete(obj_id, geom_type)
                    removed += 1
        self.left_panel.remove_file(path)
        self.status.show(
            f"Файл закрыт, объектов удалено с карты: {removed}. "
            "Файл на диске сохранён")

    def delete_file_from_disk(self, path: str):
        if not messagebox.askyesno(
                "Удалить файл",
                f"Удалить файл с диска?\n{path}\n\n"
                "Загруженные объекты останутся на карте."):
            return
        try:
            os.remove(path)
        except OSError as e:
            messagebox.showerror("Удалить файл", f"Ошибка удаления: {e}")
            return
        self.left_panel.remove_file(path)
        self._remove_from_manifest(path)
        self.status.show(f"Удалён: {path}")

    def _remove_from_manifest(self, path: str):
        project_dir = self._project_dir or storage.get_project_dir()
        manifest = storage.open_project_dir(project_dir)
        if not manifest:
            return
        rel = os.path.relpath(path, project_dir).replace(os.sep, "/")
        layers = [e for e in manifest.get("layers", []) if e.get("file") != rel]
        if len(layers) != len(manifest.get("layers", [])):
            storage.save_manifest(manifest.get("name", "Мой проект"), layers,
                                   project_dir=project_dir)

    # ─── загрузка проекта ────────────────────────────────────────────────

    def auto_load_last(self):
        last = storage.get_last_project()
        if last and os.path.exists(last):
            self.load_from_dir(last)
            return
        default = storage.get_project_dir()
        if os.path.exists(os.path.join(default, "project.json")):
            self.load_from_dir(default)

    def load_from_dir(self, project_dir: str):
        manifest = storage.open_project_dir(project_dir)
        if not manifest:
            self.status.show(f"Не найден project.json в {project_dir}")
            return
        self.obj_mgr.clear()
        self._project_dir = project_dir

        loaded_files = []
        for layer_info in manifest.get("layers", []):
            filepath = os.path.join(project_dir, layer_info["file"])
            data = load_geojson_file(filepath)
            if data:
                parsed = parse_features(data)
                self.obj_mgr.load_features(parsed, layer_info.get("floor", 1))
                loaded_files.append((filepath, layer_info["file"]))
        self.left_panel.set_files(loaded_files)

        storage.save_recent_project(project_dir)
        self.refresh_recent_menu()
        name = manifest.get("name", os.path.basename(project_dir))
        self.root.title(f"Indoor Mapping Tool — {name}")
        self.status.show(f"Проект загружен: {name}")
        self.on_project_loaded()

    # ─── сохранение ──────────────────────────────────────────────────────

    def _save_candidates(self) -> list:
        """[(floor, geom_type, имя_файла, число_объектов), ...]."""
        floors = sorted({o.get("floor", 1) for o in self.obj_mgr.get_all()})
        candidates = []
        for floor in floors:
            for geom_type, name in (("Point", "points"), ("Line", "lines"),
                                     ("Polygon", "polygons"),
                                     ("Relation", "relations")):
                count = sum(1 for f in self.obj_mgr.store.get_all(geom_type)
                            if f["attrs"].get("floor") == floor)
                if count:
                    candidates.append((floor, geom_type, name, count))
        return candidates

    def _save_files(self, chosen: list, keep_existing: bool,
                     project_dir: str = None) -> bool:
        project_dir = project_dir or self._project_dir or storage.get_project_dir()
        os.makedirs(project_dir, exist_ok=True)

        saved_entries = []
        for floor, geom_type, name, _ in chosen:
            floor_dir = storage.get_floor_dir(floor, project_dir)
            filepath = os.path.join(floor_dir, f"{name}.geojson")
            features = [f for f in self.obj_mgr.store.get_all(geom_type)
                        if f["attrs"].get("floor") == floor]
            save_geojson(geom_type, features, filepath, name=name)
            saved_entries.append({"name": name, "floor": floor,
                                   "file": f"floor_{floor}/{name}.geojson",
                                   "type": name})

        old_manifest = storage.open_project_dir(project_dir) or {}
        merged = ({e["file"]: e for e in old_manifest.get("layers", [])}
                  if keep_existing else {})
        for e in saved_entries:
            merged[e["file"]] = e
        layers_info = sorted(merged.values(), key=lambda e: (e["floor"], e["name"]))

        storage.save_manifest(old_manifest.get("name", "Мой проект"), layers_info,
                               project_dir=project_dir)
        storage.save_recent_project(project_dir)
        self.refresh_recent_menu()
        for e in saved_entries:
            self.left_panel.add_file(os.path.join(project_dir, e["file"]), e["file"])
        self.status.show(f"Сохранено файлов: {len(saved_entries)} → {project_dir}")
        return True

    def save(self):
        self._save_files(self._save_candidates(), keep_existing=False)

    def save_as(self):
        folder = filedialog.askdirectory(
            title="Папка для сохранения проекта",
            initialdir=self._project_dir or storage.get_project_dir())
        if not folder:
            return
        if self._save_files(self._save_candidates(), keep_existing=False,
                             project_dir=folder):
            self._project_dir = folder
            self.root.title(f"Indoor Mapping Tool — {os.path.basename(folder)}")

    def save_selected(self):
        candidates = self._save_candidates()
        if not candidates:
            self.status.show("Нет объектов для сохранения")
            return

        dlg = tkinter.Toplevel(self.root)
        dlg.title("Сохранить выбранное")
        dlg.transient(self.root)
        dlg.grab_set()

        target = {"dir": self._project_dir or storage.get_project_dir()}
        dir_label = ttk.Label(dlg, text=f"Папка: {target['dir']}", wraplength=350)
        dir_label.pack(fill="x", padx=8, pady=4)

        def pick_dir():
            folder = filedialog.askdirectory(title="Куда сохранить", initialdir=target["dir"])
            if folder:
                target["dir"] = folder
                dir_label.config(text=f"Папка: {folder}")

        ttk.Button(dlg, text="Изменить...", command=pick_dir).pack(padx=8, pady=(0, 8))
        ttk.Label(dlg, text="Отметьте файлы для сохранения:").pack(anchor="w", padx=8)

        checkbox_vars = []
        for floor, geom_type, name, count in candidates:
            var = tkinter.BooleanVar(value=True)
            ttk.Checkbutton(
                dlg, variable=var,
                text=f"floor_{floor}/{name}.geojson  ({count} объектов)"
            ).pack(anchor="w", padx=8)
            checkbox_vars.append(var)

        result = {"ok": False}

        def on_ok():
            result["ok"] = True
            dlg.destroy()

        buttons = ttk.Frame(dlg)
        buttons.pack(fill="x", padx=8, pady=8)
        ttk.Button(buttons, text="OK", command=on_ok).pack(side="right", padx=4)
        ttk.Button(buttons, text="Отмена", command=dlg.destroy).pack(side="right")

        self.root.wait_window(dlg)
        if not result["ok"]:
            return

        chosen = [c for c, var in zip(candidates, checkbox_vars) if var.get()]
        if not chosen:
            self.status.show("Не выбрано ни одного файла")
            return
        self._save_files(chosen, keep_existing=True, project_dir=target["dir"])
