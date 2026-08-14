"""Требует настоящего tkinter (LeftPanel/Toplevel-диалоги строятся на
ttk). Диалоги выбора файлов/папок и messagebox мокаются — реальные модальные
окна не поднимаются, поэтому save_selected() (blocking wait_window) не
вызывается напрямую — тестируется его внутренняя логика: _save_candidates/
_save_files.
"""
import json
import os
import tempfile
import tkinter
import unittest
from unittest import mock

import ui.tk_project_manager as pm_module
from core.feature_store import FeatureStore
from ui.tk_undo import UndoManager
from ui.tk_object_manager import ObjectManager
from ui.tk_left_panel import LeftPanel
from ui.tk_project_manager import ProjectManager


class FakeStatus:
    def __init__(self):
        self.messages = []

    def show(self, text, timeout_ms=None):
        self.messages.append(text)


class TkTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def make_pm(self):
        store = FeatureStore()
        obj_mgr = ObjectManager(store, UndoManager())
        left_panel = LeftPanel(self.root)
        status = FakeStatus()
        pm = ProjectManager(self.root, obj_mgr, left_panel, status)
        return pm, obj_mgr, left_panel, status

    def patched_settings(self, tmp):
        return mock.patch.object(
            pm_module.storage, "_settings_path",
            return_value=os.path.join(tmp, "settings.json"))


def write_geojson(path, features_lonlat):
    """features_lonlat: [(id, floor, [lon,lat])] — только точки, для тестов."""
    data = {
        "type": "FeatureCollection",
        "features": [
            {"type": "Feature",
             "properties": {"id": fid, "floor": floor, "name": "", "type": "", "color": ""},
             "geometry": {"type": "Point", "coordinates": coords}}
            for fid, floor, coords in features_lonlat
        ],
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


class TestNewProject(TkTestCase):
    def test_confirmed_clears_everything(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        obj_mgr.create_point(0, 0)
        left_panel.add_file("/a.geojson")
        with mock.patch("ui.tk_project_manager.messagebox.askyesno", return_value=True):
            pm.new_project()
        self.assertEqual(obj_mgr.count(), 0)
        self.assertEqual(left_panel._file_paths, [])
        self.assertIn("Новый проект создан", status.messages)

    def test_declined_keeps_state(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        obj_mgr.create_point(0, 0)
        with mock.patch("ui.tk_project_manager.messagebox.askyesno", return_value=False):
            pm.new_project()
        self.assertEqual(obj_mgr.count(), 1)


class TestOpenGeojson(TkTestCase):
    def test_load_geojson_path_adds_features_and_file(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "points.geojson")
            write_geojson(path, [("P-001", 1, [37.6, 55.7])])
            pm._load_geojson_path(path)
        self.assertEqual(obj_mgr.count(), 1)
        self.assertIn(path, left_panel._file_paths)

    def test_open_geojson_dialog_uses_filedialog(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "points.geojson")
            write_geojson(path, [("P-001", 1, [37.6, 55.7])])
            with mock.patch("ui.tk_project_manager.filedialog.askopenfilename",
                             return_value=path):
                pm.open_geojson_dialog()
        self.assertEqual(obj_mgr.count(), 1)

    def test_missing_file_shows_error_message(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        pm._load_geojson_path("/nonexistent/path.geojson")
        self.assertEqual(obj_mgr.count(), 0)
        self.assertIn("Ошибка загрузки файла", status.messages)


class TestImportPlan(TkTestCase):
    def test_import_plan_loads_returned_geojson(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        fake_geojson = {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {"id": "P-001", "floor": 2, "name": "", "type": "", "color": ""},
                "geometry": {"type": "Point", "coordinates": [37.6, 55.7]},
            }],
        }
        with tempfile.TemporaryDirectory() as tmp:
            georef_path = os.path.join(tmp, "georef.json")
            with open(georef_path, "w") as f:
                json.dump({"src_points": [[0, 0]], "dst_points": [[0, 0]]}, f)
            with mock.patch("ui.tk_project_manager.components_bridge.import_plan",
                             return_value=fake_geojson) as mocked:
                pm._import_plan("/fake/image.png", georef_path, floor=2)
                mocked.assert_called_once()
        self.assertEqual(obj_mgr.count(), 1)
        self.assertIn("Импортировано объектов: 1", status.messages)

    def test_import_plan_error_shows_messagebox(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        with tempfile.TemporaryDirectory() as tmp:
            georef_path = os.path.join(tmp, "georef.json")
            with open(georef_path, "w") as f:
                json.dump({"src_points": [], "dst_points": []}, f)
            with mock.patch("ui.tk_project_manager.components_bridge.import_plan",
                             side_effect=RuntimeError("boom")), \
                 mock.patch("ui.tk_project_manager.messagebox.showerror") as mocked_error:
                pm._import_plan("/fake/image.png", georef_path, floor=1)
                mocked_error.assert_called_once()
        self.assertEqual(obj_mgr.count(), 0)


class TestFilePanelActions(TkTestCase):
    def test_open_file_from_panel_skips_existing_ids(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "points.geojson")
            write_geojson(path, [("P-001", 1, [37.6, 55.7]), ("P-002", 1, [37.7, 55.8])])
            pm.open_file_from_panel(path)
            self.assertEqual(obj_mgr.count(), 2)
            # Второй раз — оба уже существуют, ничего не добавляется
            pm.open_file_from_panel(path)
            self.assertEqual(obj_mgr.count(), 2)
            self.assertIn("уже открыты: 2", status.messages[-1])

    def test_remove_file_from_panel_deletes_objects_keeps_disk_file(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "points.geojson")
            write_geojson(path, [("P-001", 1, [37.6, 55.7])])
            pm.open_file_from_panel(path)
            pm.remove_file_from_panel(path)
        self.assertEqual(obj_mgr.count(), 0)
        self.assertNotIn(path, left_panel._file_paths)

    def test_delete_file_from_disk_confirmed(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "points.geojson")
            write_geojson(path, [("P-001", 1, [37.6, 55.7])])
            left_panel.add_file(path)
            with mock.patch("ui.tk_project_manager.messagebox.askyesno", return_value=True):
                pm.delete_file_from_disk(path)
            self.assertFalse(os.path.exists(path))
            self.assertNotIn(path, left_panel._file_paths)

    def test_delete_file_from_disk_declined_keeps_file(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "points.geojson")
            write_geojson(path, [("P-001", 1, [37.6, 55.7])])
            with mock.patch("ui.tk_project_manager.messagebox.askyesno", return_value=False):
                pm.delete_file_from_disk(path)
            self.assertTrue(os.path.exists(path))


class TestLoadFromDir(TkTestCase):
    def test_load_from_dir_reads_manifest_and_geojson(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        with tempfile.TemporaryDirectory() as tmp, self.patched_settings(tmp):
            write_geojson(os.path.join(tmp, "floor_1", "points.geojson"),
                          [("P-001", 1, [37.6, 55.7])])
            manifest = {
                "name": "Тест",
                "layers": [{"name": "points", "floor": 1,
                            "file": "floor_1/points.geojson", "type": "points"}],
            }
            with open(os.path.join(tmp, "project.json"), "w") as f:
                json.dump(manifest, f)

            pm.load_from_dir(tmp)

            self.assertEqual(obj_mgr.count(), 1)
            self.assertEqual(self.root.title(), "Indoor Mapping Tool — Тест")
            self.assertIn("Проект загружен: Тест", status.messages)
            self.assertEqual(pm_module.storage.get_last_project(), tmp)

    def test_load_from_dir_missing_manifest(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        with tempfile.TemporaryDirectory() as tmp:
            pm.load_from_dir(tmp)
        self.assertIn(f"Не найден project.json в {tmp}", status.messages)

    def test_on_project_loaded_callback_fires(self):
        store = FeatureStore()
        obj_mgr = ObjectManager(store, UndoManager())
        left_panel = LeftPanel(self.root)
        status = FakeStatus()
        called = []
        pm = ProjectManager(self.root, obj_mgr, left_panel, status,
                             on_project_loaded=lambda: called.append(True))
        with tempfile.TemporaryDirectory() as tmp, self.patched_settings(tmp):
            with open(os.path.join(tmp, "project.json"), "w") as f:
                json.dump({"name": "x", "layers": []}, f)
            pm.load_from_dir(tmp)
        self.assertEqual(called, [True])


class TestSave(TkTestCase):
    def test_save_candidates_grouped_by_floor_and_type(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        obj_mgr.current_floor = 1
        obj_mgr.create_point(0, 0)
        obj_mgr.current_floor = 2
        obj_mgr.create_line([(0, 0), (1, 1)])
        candidates = pm._save_candidates()
        self.assertEqual(
            sorted(candidates),
            sorted([(1, "Point", "points", 1), (2, "Line", "lines", 1)]))

    def test_save_candidates_include_relations(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        p1 = obj_mgr.create_point(0, 0)
        p2 = obj_mgr.create_point(10, 10)
        obj_mgr.create_relation(p1, p2)
        candidates = pm._save_candidates()
        self.assertIn((1, "Relation", "relations", 1), candidates)

    def test_save_and_reload_round_trips_relation(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        p1 = obj_mgr.create_point(0, 0)
        p2 = obj_mgr.create_point(10, 10)
        rel_id = obj_mgr.create_relation(p1, p2)
        with tempfile.TemporaryDirectory() as tmp, self.patched_settings(tmp):
            pm._save_files(pm._save_candidates(), keep_existing=False, project_dir=tmp)
            pm.load_from_dir(tmp)
        loaded = obj_mgr.store.find("Relation", rel_id)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded["attrs"]["from"], p1)
        self.assertEqual(loaded["attrs"]["to"], p2)

    def test_save_writes_geojson_and_manifest(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        obj_mgr.create_point(100.0, 200.0)
        with tempfile.TemporaryDirectory() as tmp, self.patched_settings(tmp):
            pm._save_files(pm._save_candidates(), keep_existing=False, project_dir=tmp)
            manifest = pm_module.storage.open_project_dir(tmp)
            self.assertEqual(len(manifest["layers"]), 1)
            geojson_path = os.path.join(tmp, "floor_1", "points.geojson")
            self.assertTrue(os.path.exists(geojson_path))
            with open(geojson_path) as f:
                data = json.load(f)
            self.assertEqual(len(data["features"]), 1)

    def test_save_as_updates_project_dir_and_title(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        obj_mgr.create_point(0, 0)
        with tempfile.TemporaryDirectory() as tmp, self.patched_settings(tmp):
            with mock.patch("ui.tk_project_manager.filedialog.askdirectory",
                             return_value=tmp):
                pm.save_as()
        self.assertEqual(pm._project_dir, tmp)
        self.assertEqual(self.root.title(), f"Indoor Mapping Tool — {os.path.basename(tmp)}")

    def test_save_selected_with_no_objects_shows_message(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        pm.save_selected()
        self.assertIn("Нет объектов для сохранения", status.messages)

    def test_keep_existing_merges_manifest(self):
        pm, obj_mgr, left_panel, status = self.make_pm()
        with tempfile.TemporaryDirectory() as tmp, self.patched_settings(tmp):
            pm_module.storage.save_manifest(
                "Мой проект",
                [{"name": "polygons", "floor": 9,
                  "file": "floor_9/polygons.geojson", "type": "polygons"}],
                project_dir=tmp)
            obj_mgr.create_point(0, 0)
            pm._save_files(pm._save_candidates(), keep_existing=True, project_dir=tmp)
            manifest = pm_module.storage.open_project_dir(tmp)
            files = {e["file"] for e in manifest["layers"]}
            self.assertIn("floor_9/polygons.geojson", files)
            self.assertIn("floor_1/points.geojson", files)


if __name__ == "__main__":
    unittest.main()
