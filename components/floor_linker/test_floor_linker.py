"""Юнит-тесты floor_linker."""

import unittest

from floor_linker import link_floors


def floors(spec):
    """Собирает вход из компактного описания.
    spec: {этаж: {"elevators": [(id,x,y),...], "stairs": [...]}}"""
    return {"floors": {
        str(fl): {ptype: [{"id": i, "x": x, "y": y}
                          for i, x, y in pts]
                  for ptype, pts in fdata.items()}
        for fl, fdata in spec.items()
    }}


class LinkFloorsTest(unittest.TestCase):

    def test_simple_match(self):
        data = floors({
            1: {"elevators": [("E1-1", 10.0, 20.0)]},
            2: {"elevators": [("E2-1", 10.5, 20.5)]},
        })
        result = link_floors(data)
        self.assertEqual(result["links"], [
            {"from_id": "E1-1", "to_id": "E2-1", "type": "elevator"}])
        self.assertEqual(result["conflicts"], [])

    def test_too_far_not_linked(self):
        data = floors({
            1: {"elevators": [("E1-1", 0.0, 0.0)]},
            2: {"elevators": [("E2-1", 5.0, 0.0)]},
        })
        result = link_floors(data)
        self.assertEqual(result["links"], [])
        self.assertEqual(result["conflicts"], [])

    def test_default_tolerance_is_1_5(self):
        near = floors({1: {"stairs": [("S1", 0, 0)]},
                       2: {"stairs": [("S2", 1.4, 0)]}})
        far = floors({1: {"stairs": [("S1", 0, 0)]},
                      2: {"stairs": [("S2", 1.6, 0)]}})
        self.assertEqual(len(link_floors(near)["links"]), 1)
        self.assertEqual(len(link_floors(far)["links"]), 0)

    def test_types_not_mixed(self):
        # Лифт и лестница в одной точке — связи быть не должно
        data = floors({
            1: {"elevators": [("E1", 0, 0)], "stairs": []},
            2: {"elevators": [], "stairs": [("S2", 0, 0)]},
        })
        result = link_floors(data)
        self.assertEqual(result["links"], [])

    def test_hungarian_resolves_crossing(self):
        # Жадный выбор дал бы A1->B1 и оставил A2 без пары;
        # венгерский находит полное назначение A1->B2, A2->B1
        data = floors({
            1: {"elevators": [("A1", 0.0, 0.0), ("A2", 1.0, 0.0)]},
            2: {"elevators": [("B1", 0.4, 0.0), ("B2", 0.8, 0.0)]},
        })
        result = link_floors(data)
        got = {(l["from_id"], l["to_id"]) for l in result["links"]}
        self.assertEqual(got, {("A1", "B1"), ("A2", "B2")})
        self.assertEqual(result["conflicts"], [])

    def test_ambiguous_leftover_goes_to_conflicts(self):
        # Две точки первого этажа претендуют на одну точку второго
        data = floors({
            1: {"elevators": [("A1", 0.0, 0.0), ("A2", 1.0, 0.0)]},
            2: {"elevators": [("B1", 0.4, 0.0)]},
        })
        result = link_floors(data)
        self.assertEqual(result["links"], [
            {"from_id": "A1", "to_id": "B1", "type": "elevator"}])
        self.assertEqual(len(result["conflicts"]), 1)
        c = result["conflicts"][0]
        self.assertEqual(c["id"], "A2")
        self.assertEqual(c["candidates"], ["B1"])
        self.assertEqual((c["floor_from"], c["floor_to"]), ("1", "2"))

    def test_only_adjacent_floors_linked(self):
        data = floors({
            1: {"elevators": [("E1", 0, 0)]},
            2: {"elevators": []},
            3: {"elevators": [("E3", 0, 0)]},
        })
        # Этажи 1 и 3 не соседние — связи нет
        self.assertEqual(link_floors(data)["links"], [])

    def test_nonconsecutive_floor_numbers_are_neighbors(self):
        # Соседство — по порядку следования, а не по разнице номеров
        data = floors({
            1: {"stairs": [("S1", 0, 0)]},
            4: {"stairs": [("S4", 0.5, 0)]},
        })
        result = link_floors(data)
        self.assertEqual(result["links"], [
            {"from_id": "S1", "to_id": "S4", "type": "stair"}])

    def test_custom_tolerance(self):
        data = floors({
            1: {"elevators": [("E1", 0, 0)]},
            2: {"elevators": [("E2", 3.0, 0)]},
        })
        self.assertEqual(len(link_floors(data, tolerance=4.0)["links"]), 1)

    def test_multi_floor_chain(self):
        data = floors({
            1: {"elevators": [("E1", 0, 0)]},
            2: {"elevators": [("E2", 0.2, 0)]},
            3: {"elevators": [("E3", 0.4, 0)]},
        })
        got = {(l["from_id"], l["to_id"]) for l in link_floors(data)["links"]}
        self.assertEqual(got, {("E1", "E2"), ("E2", "E3")})

    def test_invalid_input(self):
        with self.assertRaises(ValueError):
            link_floors({})
        with self.assertRaises(ValueError):
            link_floors({"floors": {"a": {}}})
        with self.assertRaises(ValueError):
            link_floors({"floors": {"1": {"elevators": [{"id": "E"}]}}})
        with self.assertRaises(ValueError):
            link_floors(floors({1: {}}), tolerance=0)


if __name__ == "__main__":
    unittest.main()
