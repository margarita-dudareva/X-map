import json
import os
import tempfile
import unittest
from unittest import mock

import ui.tk_storage as storage


class TestFloorDir(unittest.TestCase):
    def test_creates_floor_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = storage.get_floor_dir(3, project_dir=tmp)
            self.assertTrue(os.path.isdir(path))
            self.assertTrue(path.endswith("floor_3"))


class TestManifest(unittest.TestCase):
    def test_save_then_open_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            layers = [{"name": "points", "floor": 1, "file": "floor_1/points.geojson"}]
            storage.save_manifest("Мой проект", layers, project_dir=tmp)
            manifest = storage.open_project_dir(tmp)
            self.assertEqual(manifest["name"], "Мой проект")
            self.assertEqual(manifest["layers"], layers)

    def test_open_missing_manifest_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(storage.open_project_dir(tmp))


class TestRecentProjects(unittest.TestCase):
    def _patched_settings_path(self, tmp):
        return mock.patch.object(
            storage, "_settings_path",
            return_value=os.path.join(tmp, "settings.json"))

    def test_empty_when_no_settings_file(self):
        with tempfile.TemporaryDirectory() as tmp, self._patched_settings_path(tmp):
            self.assertEqual(storage.get_recent_projects(), [])
            self.assertIsNone(storage.get_last_project())

    def test_save_recent_project_prepends(self):
        with tempfile.TemporaryDirectory() as tmp, self._patched_settings_path(tmp):
            storage.save_recent_project("/a")
            storage.save_recent_project("/b")
            self.assertEqual(storage.get_recent_projects(), ["/b", "/a"])
            self.assertEqual(storage.get_last_project(), "/b")

    def test_save_recent_project_moves_duplicate_to_front(self):
        with tempfile.TemporaryDirectory() as tmp, self._patched_settings_path(tmp):
            storage.save_recent_project("/a")
            storage.save_recent_project("/b")
            storage.save_recent_project("/a")
            self.assertEqual(storage.get_recent_projects(), ["/a", "/b"])

    def test_recent_projects_capped_at_ten(self):
        with tempfile.TemporaryDirectory() as tmp, self._patched_settings_path(tmp):
            for i in range(15):
                storage.save_recent_project(f"/p{i}")
            self.assertEqual(len(storage.get_recent_projects()), 10)
            self.assertEqual(storage.get_recent_projects()[0], "/p14")


if __name__ == "__main__":
    unittest.main()
