import json
import os
import tempfile
import unittest

from core.feature_store import FeatureStore
from core.plan_io import (
    to_canvas, from_canvas, recognition_to_features, save_plan, load_plan,
)


class TestCoords(unittest.TestCase):
    def test_flip_roundtrip(self):
        pts = [(1.0, 2.0), (3.0, 4.0)]
        self.assertEqual(to_canvas("Line", pts), [(1.0, -2.0), (3.0, -4.0)])
        self.assertEqual(from_canvas("Line", to_canvas("Line", pts)),
                         [[1.0, 2.0], [3.0, 4.0]])
        self.assertEqual(to_canvas("Point", [5, 6]), (5.0, -6.0))
        self.assertEqual(from_canvas("Point", (5.0, -6.0)), [5.0, 6.0])


class TestRecognition(unittest.TestCase):
    def test_maps_all_kinds(self):
        recog = {
            "walls": [[[0, 0], [10, 0]], [[1, 1]]],  # вторая вырождена
            "rooms": [[[0, 0], [10, 0], [10, 10]]],
            "stairs": [[3, 4]], "elevators": [[5, 6]],
        }
        feats = recognition_to_features(recog, floor=3)
        kinds = [(g, a["type"]) for g, _, a in feats]
        self.assertEqual(kinds, [("Line", "wall"), ("Polygon", "room"),
                                 ("Point", "stair"), ("Point", "elevator")])
        self.assertTrue(all(a["floor"] == 3 for _, _, a in feats))
        self.assertEqual(feats[0][1], [(0.0, 0.0), (10.0, -0.0)])
        self.assertEqual(feats[2][1], (3.0, -4.0))


class TestSaveLoad(unittest.TestCase):
    def test_roundtrip_with_relative_image(self):
        store = FeatureStore()
        store.add("Polygon", [(0, 0), (10, 0), (10, -10)], obj_id="O-1", floor=2,
                  type="room", name="Каб. 1")
        store.add("Point", (5.0, -7.0), obj_id="P-1", floor=2)
        with tempfile.TemporaryDirectory() as d:
            img = os.path.join(d, "scans", "plan.png")
            path = os.path.join(d, "plan.json")
            save_plan(path, img, (800, 600), 2, store)
            with open(path, encoding="utf-8") as f:
                raw = json.load(f)
            poly = next(x for x in raw["features"] if x["type"] == "Polygon")
            self.assertEqual(raw["image"], os.path.join("scans", "plan.png"))
            self.assertEqual(poly["geometry"][2], [10, 10])  # y вниз
            self.assertFalse(os.path.exists(path + ".tmp"))

            plan = load_plan(path)
            self.assertEqual(plan["image"], os.path.normpath(img))
            self.assertEqual(plan["image_size"], [800, 600])
            self.assertEqual(plan["floor"], 2)
            kinds = {g: (geom, attrs) for g, geom, attrs in plan["features"]}
            self.assertEqual(kinds["Polygon"][0][2], (10.0, -10.0))
            self.assertEqual(kinds["Polygon"][1]["name"], "Каб. 1")
            self.assertEqual(kinds["Point"][0], (5.0, -7.0))

    def test_rejects_unknown_version(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "p.json")
            with open(path, "w") as f:
                json.dump({"version": 99}, f)
            with self.assertRaises(ValueError):
                load_plan(path)


if __name__ == "__main__":
    unittest.main()
