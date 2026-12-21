import json
import os
import tempfile
import unittest

from core.plan_import import detect_format, parse_import, find_image

ROOMS = {
    "image": "level3", "size": [100, 50],
    "rooms": [{"id": 1, "area_px": 10, "center": [5, 5],
               "polygon": [[0, 0], [10, 0], [10, 10], [0, 10]]},
              {"id": 2, "area_px": 10, "center": [15, 5],
               "polygon": [[10, 0], [20, 0], [20, 10], [10, 10], [10, 0]]}],
    "doors": [{"id": 1, "center": [10, 5], "rooms": [1, 2]},
              {"id": 2, "center": [0, 5], "rooms": [1]}],
    "graph": [[1, 2], [1, 99]],  # 99 нет в комнатах — пропускается
}
VECTOR = {
    "image": "level3.png", "size": [100, 50],
    "walls": [[[0, 0], [10, 0], [10, 10]], [[1, 1]]],
    "doors": [[[0, 0], [2, 0], [2, 2], [0, 2]]],
}


class TestDetect(unittest.TestCase):
    def test_formats(self):
        self.assertEqual(detect_format(ROOMS), "rooms")
        self.assertEqual(detect_format(VECTOR), "vector")
        self.assertIsNone(detect_format({"a": 1}))
        self.assertIsNone(detect_format([1, 2]))

    def test_unknown_raises(self):
        with self.assertRaises(ValueError):
            parse_import({"features": []})


class TestRooms(unittest.TestCase):
    def setUp(self):
        self.r = parse_import(ROOMS, floor=3)
        self.by = {}
        for gt, geom, attrs in self.r["features"]:
            self.by.setdefault(attrs["layer"], []).append((gt, geom, attrs))

    def test_layers_and_graph_hidden(self):
        names = [l["name"] for l in self.r["layers"]]
        self.assertEqual(names, ["Комнаты", "Двери (центры)", "Граф"])
        self.assertFalse(self.r["layers"][2]["visible"])
        self.assertEqual(self.r["size"], (100, 50))

    def test_rooms_flipped_closed_ring_stripped(self):
        gt, geom, attrs = self.by["Комнаты"][1]
        self.assertEqual(gt, "Polygon")
        self.assertEqual(len(geom), 4)  # замыкающая копия убрана
        self.assertEqual(geom[2], (20.0, -10.0))
        self.assertEqual((attrs["id"], attrs["name"], attrs["floor"]),
                         ("room-2", "2", 3))

    def test_rooms_get_different_colors(self):
        colors = [a["color"] for _, _, a in self.by["Комнаты"]]
        self.assertEqual(len(set(colors)), 2)
        self.assertNotEqual(colors[0], self.by["Двери (центры)"][0][2]["color"])

    def test_doors_and_graph(self):
        doors = self.by["Двери (центры)"]
        self.assertEqual(doors[0][1], (10.0, -5.0))
        self.assertEqual(doors[0][2]["rooms"], "1,2")
        graph = self.by["Граф"]
        self.assertEqual(len(graph), 1)
        self.assertEqual(graph[0][1], [(5, -5), (15, -5)])


class TestVector(unittest.TestCase):
    def test_walls_and_doors(self):
        r = parse_import(VECTOR)
        kinds = [(g, a["layer"]) for g, _, a in r["features"]]
        self.assertEqual(kinds, [("Line", "Стены"), ("Polygon", "Двери (контуры)")])
        self.assertTrue(all(l["visible"] for l in r["layers"]))


class TestFindImage(unittest.TestCase):
    def test_with_and_without_extension(self):
        with tempfile.TemporaryDirectory() as d:
            img = os.path.join(d, "level3.png")
            open(img, "wb").close()
            js = os.path.join(d, "x.json")
            self.assertEqual(find_image("level3", js), img)
            self.assertEqual(find_image("level3.png", js), img)
            self.assertIsNone(find_image("other", js))
            self.assertIsNone(find_image(None, js))


if __name__ == "__main__":
    unittest.main()
