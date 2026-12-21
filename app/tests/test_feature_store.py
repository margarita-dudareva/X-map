import unittest

from core.feature_store import FeatureStore, SCHEMAS


class TestAdd(unittest.TestCase):
    def setUp(self):
        self.store = FeatureStore()

    def test_add_point_applies_schema_defaults(self):
        f = self.store.add("Point", (1.0, 2.0), obj_id="P-001", floor=2)
        self.assertEqual(f["geometry"], (1.0, 2.0))
        self.assertEqual(f["attrs"]["id"], "P-001")
        self.assertEqual(f["attrs"]["floor"], 2)
        self.assertEqual(f["attrs"]["name"], "")
        self.assertEqual(set(f["attrs"].keys()), set(SCHEMAS["Point"]))

    def test_add_line_defaults_include_stroke_width(self):
        f = self.store.add("Line", [(0, 0), (1, 1)], obj_id="L-001")
        self.assertEqual(f["attrs"]["stroke_width"], 1.5)
        self.assertEqual(f["attrs"]["floor"], 1)

    def test_extra_attrs_override_defaults(self):
        f = self.store.add("Polygon", [(0, 0)], obj_id="O-001",
                            color="#ff0000", area=42.0)
        self.assertEqual(f["attrs"]["color"], "#ff0000")
        self.assertEqual(f["attrs"]["area"], 42.0)

    def test_add_relation_defaults_include_from_to(self):
        f = self.store.add("Relation", [(0, 0), (1, 1)], obj_id="R-001",
                            **{"from": "P-001", "to": "P-002"})
        self.assertEqual(f["attrs"]["from"], "P-001")
        self.assertEqual(f["attrs"]["to"], "P-002")
        self.assertEqual(set(f["attrs"].keys()), set(SCHEMAS["Relation"]))

    def test_add_relation_defaults_to_bidirectional(self):
        f = self.store.add("Relation", [(0, 0), (1, 1)], obj_id="R-001",
                            **{"from": "P-001", "to": "P-002"})
        self.assertIs(f["attrs"]["bidirectional"], True)

    def test_features_of_different_types_are_isolated(self):
        self.store.add("Point", (0, 0), obj_id="P-001")
        self.store.add("Line", [(0, 0), (1, 1)], obj_id="L-001")
        self.assertEqual(self.store.count("Point"), 1)
        self.assertEqual(self.store.count("Line"), 1)
        self.assertEqual(self.store.count("Polygon"), 0)


class TestFindDelete(unittest.TestCase):
    def setUp(self):
        self.store = FeatureStore()
        self.store.add("Point", (0, 0), obj_id="P-001")
        self.store.add("Point", (5, 5), obj_id="P-002")

    def test_find_existing(self):
        f = self.store.find("Point", "P-002")
        self.assertEqual(f["geometry"], (5, 5))

    def test_find_missing_returns_none(self):
        self.assertIsNone(self.store.find("Point", "P-999"))

    def test_delete_removes_and_returns(self):
        deleted = self.store.delete("Point", "P-001")
        self.assertEqual(deleted["attrs"]["id"], "P-001")
        self.assertIsNone(self.store.find("Point", "P-001"))
        self.assertEqual(self.store.count("Point"), 1)

    def test_delete_missing_returns_none(self):
        self.assertIsNone(self.store.delete("Point", "P-999"))


class TestMutation(unittest.TestCase):
    def setUp(self):
        self.store = FeatureStore()
        self.store.add("Line", [(0, 0), (1, 1)], obj_id="L-001")

    def test_set_geometry(self):
        self.store.set_geometry("Line", "L-001", [(0, 0), (9, 9)])
        f = self.store.find("Line", "L-001")
        self.assertEqual(f["geometry"], [(0, 0), (9, 9)])

    def test_set_attrs_merges(self):
        self.store.set_attrs("Line", "L-001", {"color": "#123456"})
        f = self.store.find("Line", "L-001")
        self.assertEqual(f["attrs"]["color"], "#123456")
        self.assertEqual(f["attrs"]["id"], "L-001")  # остальное не тронуто

    def test_set_geometry_on_missing_is_noop(self):
        result = self.store.set_geometry("Line", "L-999", [(0, 0)])
        self.assertIsNone(result)


class TestClear(unittest.TestCase):
    def setUp(self):
        self.store = FeatureStore()
        self.store.add("Point", (0, 0), obj_id="P-001")
        self.store.add("Line", [(0, 0), (1, 1)], obj_id="L-001")

    def test_clear_single_type(self):
        self.store.clear("Point")
        self.assertEqual(self.store.count("Point"), 0)
        self.assertEqual(self.store.count("Line"), 1)

    def test_clear_all(self):
        self.store.clear()
        self.assertEqual(self.store.count("Point"), 0)
        self.assertEqual(self.store.count("Line"), 0)


class TestAddRaw(unittest.TestCase):
    def test_add_raw_bypasses_defaults(self):
        store = FeatureStore()
        feature = {"geometry": (1, 1), "attrs": {"id": "P-777", "floor": 3}}
        store.add_raw("Point", feature)
        found = store.find("Point", "P-777")
        self.assertIs(found, feature)


class TestSearch(unittest.TestCase):
    def setUp(self):
        self.store = FeatureStore()
        self.store.add("Point", (0, 0), obj_id="P-001", name="Вход")
        self.store.add("Point", (1, 1), obj_id="P-002", name="Выход")
        self.store.add("Line", [(0, 0), (1, 1)], obj_id="L-001",
                        name="Коридор", type="corridor")
        self.store.add("Polygon", [(0, 0), (1, 0), (1, 1)], obj_id="O-001",
                        name="", color="#ff0000")

    def test_matches_by_id(self):
        self.assertEqual(self.store.search("P-001"), [("Point", "P-001")])

    def test_matches_by_id_case_insensitive_substring(self):
        self.assertEqual(self.store.search("p-00"),
                          [("Point", "P-001"), ("Point", "P-002")])

    def test_matches_by_name(self):
        self.assertEqual(self.store.search("вход"), [("Point", "P-001")])

    def test_matches_by_arbitrary_attribute(self):
        self.assertEqual(self.store.search("corridor"), [("Line", "L-001")])

    def test_matches_by_color_attribute(self):
        self.assertEqual(self.store.search("ff0000"), [("Polygon", "O-001")])

    def test_id_matches_ranked_before_name_matches(self):
        self.store.add("Point", (2, 2), obj_id="X-003", name="p-001-похожее")
        result = self.store.search("p-001")
        self.assertEqual(result[0], ("Point", "P-001"))  # по id — первым

    def test_no_match_returns_empty(self):
        self.assertEqual(self.store.search("несуществующее"), [])

    def test_blank_query_returns_empty(self):
        self.assertEqual(self.store.search("   "), [])

    def test_object_appears_once_even_if_multiple_fields_match(self):
        self.store.add("Point", (5, 5), obj_id="ЖЖ", name="ЖЖ")
        result = self.store.search("жж")
        self.assertEqual(result.count(("Point", "ЖЖ")), 1)


if __name__ == "__main__":
    unittest.main()
