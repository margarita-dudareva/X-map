import tkinter
import unittest

from ui.tk_attrs_panel import AttrsPanel, FIELD_LABELS


class TkTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


class TestPlaceholder(TkTestCase):
    def test_starts_with_disabled_save_button(self):
        panel = AttrsPanel(self.root)
        self.assertEqual(str(panel.btn_save["state"]), "disabled")

    def test_starts_with_disabled_delete_button(self):
        panel = AttrsPanel(self.root)
        self.assertEqual(str(panel.btn_delete["state"]), "disabled")

    def test_clear_resets_loaded_object(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point", {"id": "P-001", "floor": 1})
        panel.clear()
        self.assertIsNone(panel._obj_id)
        self.assertEqual(str(panel.btn_save["state"]), "disabled")
        self.assertEqual(str(panel.btn_delete["state"]), "disabled")
        self.assertEqual(panel._editors, {})


class TestLoadObject(TkTestCase):
    def test_load_enables_save_and_sets_header(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point",
                           {"id": "P-001", "floor": 1, "name": "", "type": "", "color": ""})
        self.assertEqual(str(panel.btn_save["state"]), "normal")
        self.assertEqual(str(panel.btn_delete["state"]), "normal")
        self.assertIn("P-001", panel.header["text"])
        self.assertEqual(panel.type_badge["text"], "Точка")

    def test_field_labels_are_russian(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point",
                           {"id": "P-001", "floor": 1, "name": "", "type": "",
                            "color": ""})
        labels = {row.winfo_children()[0].cget("text")
                  for row in panel.fields_frame.winfo_children()}
        self.assertEqual(labels, {"ID", "Этаж", "Название", "Тип", "Цвет"})

    def test_creates_editor_per_field(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point",
                           {"id": "P-001", "floor": 2, "name": "Вход", "color": "#fff"})
        self.assertEqual(set(panel._editors.keys()),
                          {"id", "floor", "name", "color"})
        self.assertEqual(panel._editors["id"].get(), "P-001")
        self.assertEqual(panel._editors["floor"].get(), 2)  # floor -> spinner (IntVar)
        self.assertEqual(panel._editors["name"].get(), "Вход")

    def test_stroke_width_uses_spinner(self):
        panel = AttrsPanel(self.root)
        panel.load_object("L-001", "Line",
                           {"id": "L-001", "floor": 1, "stroke_width": 2.5})
        self.assertIsInstance(panel._editors["stroke_width"], tkinter.DoubleVar)
        self.assertEqual(panel._editors["stroke_width"].get(), 2.5)

    def test_relation_bidirectional_uses_checkbox(self):
        panel = AttrsPanel(self.root)
        panel.load_object("R-001", "Relation",
                           {"id": "R-001", "floor": 1, "from": "P-001",
                            "to": "P-002", "bidirectional": True})
        self.assertIsInstance(panel._editors["bidirectional"], tkinter.BooleanVar)
        self.assertEqual(panel._editors["bidirectional"].get(), True)

    def test_relation_from_to_fields_are_readonly(self):
        """3.2.5: from/to заполняются кликами RelationTool, а не руками —
        руками их менять нельзя (geometry уже снята при создании)."""
        panel = AttrsPanel(self.root)
        panel.load_object("R-001", "Relation",
                           {"id": "R-001", "floor": 1, "from": "P-001",
                            "to": "P-002", "name": ""})
        rows_by_label = {
            row.winfo_children()[0].cget("text"): row.winfo_children()[1]
            for row in panel.fields_frame.winfo_children()
        }
        self.assertEqual(str(rows_by_label[FIELD_LABELS["from"]].cget("state")),
                          "readonly")
        self.assertEqual(str(rows_by_label[FIELD_LABELS["to"]].cget("state")),
                          "readonly")
        self.assertEqual(str(rows_by_label[FIELD_LABELS["name"]].cget("state")),
                          "normal")

    def test_reload_clears_previous_fields(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point", {"id": "P-001", "floor": 1, "name": "a"})
        panel.load_object("P-002", "Point", {"id": "P-002", "floor": 1})
        self.assertNotIn("name", panel._editors)

    def test_no_id_field_when_absent_from_attrs(self):
        # Оверлей: только name+floor, без id — лишнего пустого поля "id"
        # быть не должно.
        panel = AttrsPanel(self.root)
        panel.load_object("overlay", "Image", {"floor": 1, "name": "план.png"})
        self.assertNotIn("id", panel._editors)
        self.assertIn("floor", panel._editors)
        self.assertIn("name", panel._editors)
        self.assertEqual(panel._editors["name"].get(), "план.png")

    def test_save_without_id_field_omits_it_from_emitted_attrs(self):
        panel = AttrsPanel(self.root)
        panel.load_object("overlay", "Image", {"floor": 1, "name": "план.png"})
        received = []
        panel.attrs_saved.connect(lambda obj_id, attrs: received.append(attrs))
        panel._on_save()
        self.assertNotIn("id", received[0])


class TestSave(TkTestCase):
    def test_save_emits_current_field_values(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point",
                           {"id": "P-001", "floor": 1, "name": "old"})
        panel._editors["name"].set("new name")
        received = []
        panel.attrs_saved.connect(lambda obj_id, attrs: received.append((obj_id, attrs)))
        panel._on_save()
        self.assertEqual(len(received), 1)
        obj_id, attrs = received[0]
        self.assertEqual(obj_id, "P-001")
        self.assertEqual(attrs["name"], "new name")

    def test_save_without_loaded_object_is_noop(self):
        panel = AttrsPanel(self.root)
        received = []
        panel.attrs_saved.connect(lambda *a: received.append(a))
        panel._on_save()
        self.assertEqual(received, [])


class TestDelete(TkTestCase):
    def test_delete_emits_obj_id(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point", {"id": "P-001", "floor": 1})
        received = []
        panel.delete_requested.connect(lambda obj_id: received.append(obj_id))
        panel._on_delete()
        self.assertEqual(received, ["P-001"])

    def test_delete_without_loaded_object_is_noop(self):
        panel = AttrsPanel(self.root)
        received = []
        panel.delete_requested.connect(lambda *a: received.append(a))
        panel._on_delete()
        self.assertEqual(received, [])


class TestLoadMulti(TkTestCase):
    """Мультивыбор: несколько объектов сразу в панели атрибутов —
    показываются только общие поля, различающиеся значения — пустыми."""

    def test_shows_only_fields_common_to_all(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1, "name": "a", "color": ""}),
            ("O-001", "Polygon", {"id": "O-001", "floor": 1, "name": "b",
                                   "color": "", "area": 10.0}),
        ])
        # "area" есть только у полигона — не общее, не должно быть показано
        self.assertNotIn("area", panel._editors)
        self.assertIn("floor", panel._editors)
        self.assertIn("name", panel._editors)
        self.assertIn("color", panel._editors)
        self.assertNotIn("id", panel._editors)  # id никогда не показываем при мульти

    def test_same_value_across_objects_is_shown(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 2, "name": "a"}),
            ("P-002", "Point", {"id": "P-002", "floor": 2, "name": "b"}),
        ])
        self.assertEqual(panel._editors["floor"].get(), 2)

    def test_differing_value_is_shown_blank(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1, "name": "a"}),
            ("P-002", "Point", {"id": "P-002", "floor": 2, "name": "b"}),
        ])
        self.assertEqual(panel._editors["name"].get(), "")

    def test_header_shows_count(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1}),
            ("P-002", "Point", {"id": "P-002", "floor": 1}),
            ("P-003", "Point", {"id": "P-003", "floor": 1}),
        ])
        self.assertIn("3", panel.header["text"])

    def test_type_badge_single_type(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1}),
            ("P-002", "Point", {"id": "P-002", "floor": 1}),
        ])
        self.assertEqual(panel.type_badge["text"], "Точка")

    def test_type_badge_mixed_types(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1}),
            ("O-001", "Polygon", {"id": "O-001", "floor": 1}),
        ])
        self.assertEqual(panel.type_badge["text"], "2 типов")

    def test_empty_list_shows_placeholder(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point", {"id": "P-001", "floor": 1})
        panel.load_multi([])
        self.assertEqual(str(panel.btn_save["state"]), "disabled")

    def test_save_emits_all_obj_ids_with_merged_attrs(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1, "name": "a"}),
            ("O-001", "Polygon", {"id": "O-001", "floor": 1, "name": "b"}),
        ])
        panel._editors["name"].set("новое имя для всех")
        received = []
        panel.multi_attrs_saved.connect(
            lambda items, attrs: received.append((items, attrs)))
        panel._on_save()
        self.assertEqual(len(received), 1)
        items, attrs = received[0]
        self.assertEqual(set(items), {("P-001", "Point"), ("O-001", "Polygon")})
        self.assertEqual(attrs["name"], "новое имя для всех")

    def test_delete_emits_all_items(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1}),
            ("P-002", "Point", {"id": "P-002", "floor": 1}),
        ])
        received = []
        panel.multi_delete_requested.connect(lambda items: received.append(items))
        panel._on_delete()
        self.assertEqual(received, [[("P-001", "Point"), ("P-002", "Point")]])

    def test_single_load_object_after_multi_uses_single_signal(self):
        """Переключение обратно с мульти- на одиночное выделение не должно
        оставлять "залипший" мульти-режим — save/delete должны снова идти
        через обычные attrs_saved/delete_requested."""
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1}),
            ("P-002", "Point", {"id": "P-002", "floor": 1}),
        ])
        panel.load_object("P-003", "Point", {"id": "P-003", "floor": 1})
        received_single = []
        received_multi = []
        panel.attrs_saved.connect(lambda *a: received_single.append(a))
        panel.multi_attrs_saved.connect(lambda *a: received_multi.append(a))
        panel._on_save()
        self.assertEqual(len(received_single), 1)
        self.assertEqual(received_multi, [])


class TestMergeButton(TkTestCase):
    """Кнопка «Объединить» доступна только для 2+ объектов одного
    объединяемого типа (Line/Polygon) — Point/Relation, смешанные типы и
    одиночный объект её не включают."""

    def test_enabled_for_two_polygons(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("O-001", "Polygon", {"id": "O-001", "floor": 1}),
            ("O-002", "Polygon", {"id": "O-002", "floor": 1}),
        ])
        self.assertEqual(str(panel.btn_merge["state"]), "normal")

    def test_enabled_for_two_lines(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("L-001", "Line", {"id": "L-001", "floor": 1}),
            ("L-002", "Line", {"id": "L-002", "floor": 1}),
        ])
        self.assertEqual(str(panel.btn_merge["state"]), "normal")

    def test_disabled_for_points(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1}),
            ("P-002", "Point", {"id": "P-002", "floor": 1}),
        ])
        self.assertEqual(str(panel.btn_merge["state"]), "disabled")

    def test_disabled_for_mixed_types(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("O-001", "Polygon", {"id": "O-001", "floor": 1}),
            ("L-001", "Line", {"id": "L-001", "floor": 1}),
        ])
        self.assertEqual(str(panel.btn_merge["state"]), "disabled")

    def test_disabled_for_single_object(self):
        panel = AttrsPanel(self.root)
        panel.load_object("O-001", "Polygon", {"id": "O-001", "floor": 1})
        self.assertEqual(str(panel.btn_merge["state"]), "disabled")

    def test_disabled_on_placeholder(self):
        panel = AttrsPanel(self.root)
        self.assertEqual(str(panel.btn_merge["state"]), "disabled")

    def test_merge_emits_selected_items(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("O-001", "Polygon", {"id": "O-001", "floor": 1}),
            ("O-002", "Polygon", {"id": "O-002", "floor": 1}),
        ])
        received = []
        panel.merge_requested.connect(lambda items: received.append(items))
        panel._on_merge()
        self.assertEqual(received, [[("O-001", "Polygon"), ("O-002", "Polygon")]])

    def test_merge_noop_when_disabled_state_but_called_directly(self):
        """_on_merge сам тоже проверяет длину — защита от прямого вызова
        в обход состояния кнопки (например, программно)."""
        panel = AttrsPanel(self.root)
        panel.load_object("O-001", "Polygon", {"id": "O-001", "floor": 1})
        received = []
        panel.merge_requested.connect(lambda items: received.append(items))
        panel._on_merge()
        self.assertEqual(received, [])


class TestDuplicateButton(TkTestCase):
    """Кнопка «Дублировать» — доступна для одного объекта и для
    мультивыбора (в отличие от «Объединить», которой нужно 2+ одного
    типа); что именно можно продублировать (Point/Line/Polygon, но не
    Relation/Image) решает ObjectManager.copy_to_clipboard, не панель."""

    def test_enabled_for_single_object(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point", {"id": "P-001", "floor": 1})
        self.assertEqual(str(panel.btn_duplicate["state"]), "normal")

    def test_enabled_for_multi_selection(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1}),
            ("P-002", "Point", {"id": "P-002", "floor": 1}),
        ])
        self.assertEqual(str(panel.btn_duplicate["state"]), "normal")

    def test_disabled_on_placeholder(self):
        panel = AttrsPanel(self.root)
        self.assertEqual(str(panel.btn_duplicate["state"]), "disabled")

    def test_disabled_after_clear(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point", {"id": "P-001", "floor": 1})
        panel.clear()
        self.assertEqual(str(panel.btn_duplicate["state"]), "disabled")

    def test_duplicate_emits_single_object_as_list(self):
        panel = AttrsPanel(self.root)
        panel.load_object("P-001", "Point", {"id": "P-001", "floor": 1})
        received = []
        panel.duplicate_requested.connect(lambda items: received.append(items))
        panel._on_duplicate()
        self.assertEqual(received, [[("P-001", "Point")]])

    def test_duplicate_emits_multi_selection(self):
        panel = AttrsPanel(self.root)
        panel.load_multi([
            ("P-001", "Point", {"id": "P-001", "floor": 1}),
            ("O-001", "Polygon", {"id": "O-001", "floor": 1}),
        ])
        received = []
        panel.duplicate_requested.connect(lambda items: received.append(items))
        panel._on_duplicate()
        self.assertEqual(received, [[("P-001", "Point"), ("O-001", "Polygon")]])

    def test_duplicate_without_loaded_object_is_noop(self):
        panel = AttrsPanel(self.root)
        received = []
        panel.duplicate_requested.connect(lambda items: received.append(items))
        panel._on_duplicate()
        self.assertEqual(received, [])


if __name__ == "__main__":
    unittest.main()
