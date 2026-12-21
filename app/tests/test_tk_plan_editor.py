import os
import tempfile
import time
import tkinter
import unittest
from tkinter import ttk

import cv2
import numpy as np

from core.feature_store import FeatureStore
from core.plan_session import PlanSession
from unittest import mock
from ui.tk_object_manager import ObjectManager
from ui.tk_plan_editor import PlanEditor, PlanBackdrop
from ui.tk_toolbar import Toolbar
from ui.tk_undo import UndoManager

RECOG = {
    "walls": [[[10, 10], [200, 10]]],
    "rooms": [[[10, 20], [100, 20], [100, 100], [10, 100]],
              [[104, 20], [200, 20], [200, 100], [104, 100]]],  # зазор 4px
    "stairs": [[50, 150]], "elevators": [],
}


class PlanEditorCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.image = os.path.join(self.tmp.name, "plan.png")
        img = np.full((300, 400, 3), 255, np.uint8)
        cv2.rectangle(img, (10, 10), (390, 290), (0, 0, 0), 3)
        cv2.imwrite(self.image, img)
        self.editor = PlanEditor(self.root, floor=2)
        self.addCleanup(self._close)

    def _close(self):
        if self.editor.top.winfo_exists():
            self.editor._dirty = False
            self.editor.close()


class TestLoadAndRecognition(PlanEditorCase):
    def test_backdrop_sets_size_and_fits_view(self):
        self.assertTrue(self.editor.load_backdrop(self.image))
        self.assertEqual(self.editor.image_size, (400, 300))
        self.assertEqual(self.editor.canvas.center, (200.0, -150.0))

    def test_bad_image_is_reported_not_raised(self):
        bad = os.path.join(self.tmp.name, "nope.png")
        self.assertFalse(self.editor.load_backdrop(bad))

    def test_apply_recognition_fills_store_with_floor_and_flipped_y(self):
        self.editor.apply_recognition(RECOG, self.image, self.image)
        s = self.editor.store
        self.assertEqual((s.count("Line"), s.count("Polygon"), s.count("Point")),
                         (1, 2, 1))
        wall = s.get_all("Line")[0]
        self.assertEqual(wall["attrs"]["floor"], 2)
        self.assertEqual(wall["attrs"]["type"], "wall")
        self.assertEqual(wall["geometry"][0], (10.0, -10.0))
        self.assertTrue(self.editor._dirty)

    def test_new_objects_do_not_collide_with_loaded_ids(self):
        self.editor.apply_recognition(RECOG, self.image, self.image)
        new_id = self.editor.obj_mgr.create_polygon([(0, 0), (1, 0), (1, 1)])
        ids = [f["attrs"]["id"] for f in self.editor.store.get_all("Polygon")]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn(new_id, ids)

    def test_recognizer_runs_in_thread_and_applies_result(self):
        calls = []

        def fake(src, save_aligned=None):
            calls.append((src, save_aligned))
            return RECOG

        editor = PlanEditor(self.root, recognizer=fake)
        self.addCleanup(lambda: (setattr(editor, "_dirty", False), editor.close()))
        editor.source_image = self.image
        editor.start_recognition(self.image, self.image)
        deadline = time.monotonic() + 10  # по времени, а не по числу циклов:
        while editor._recognition_queue is not None and time.monotonic() < deadline:
            self.root.update()            # поток может отстать под нагрузкой
            time.sleep(0.01)
        self.assertEqual(calls, [(self.image, self.image)])
        self.assertEqual(editor.store.count("Polygon"), 2)
        self.assertEqual(str(editor.recognize_btn["state"]), "normal")


class TestGaps(PlanEditorCase):
    def test_close_gaps_then_undo(self):
        self.editor.apply_recognition(RECOG, self.image, self.image)
        before = [list(p["geometry"]) for p in self.editor.store.get_all("Polygon")]
        self.editor.weld_px.set(6)
        self.editor.close_gaps()
        a, b = (p["geometry"] for p in self.editor.store.get_all("Polygon"))
        self.assertTrue(set(a) & set(b))  # общие вершины — зазора нет

        self.root.update()
        self.editor.undo_btn.invoke()
        self.assertEqual([p["geometry"] for p in self.editor.store.get_all("Polygon")],
                         before)

    def test_small_tolerance_changes_nothing(self):
        self.editor.apply_recognition(RECOG, self.image, self.image)
        before = self.editor.store.snapshot()
        self.editor.weld_px.set(1)
        self.editor.close_gaps()
        self.root.update()
        self.assertEqual(self.editor.store.snapshot(), before)
        self.assertEqual(str(self.editor.undo_btn["state"]), "disabled")


class TestSnap(PlanEditorCase):
    def test_snap_fn_respects_toggle_and_radius(self):
        self.editor.obj_mgr.create_point(100.0, -100.0)
        self.editor.canvas.set_view(100, -100, meters_per_pixel=1.0)
        self.editor.snap_px.set(10)
        self.assertEqual(self.editor._snap_fn((104.0, -100.0)), (100.0, -100.0))
        self.assertEqual(self.editor._snap_fn((130.0, -100.0)), (130.0, -100.0))
        self.editor.snap_enabled.set(False)
        self.assertEqual(self.editor._snap_fn((104.0, -100.0)), (104.0, -100.0))


class TestSaveOpen(PlanEditorCase):
    def test_roundtrip_restores_objects_backdrop_and_floor(self):
        self.editor.load_backdrop(self.image)
        self.editor.apply_recognition(RECOG, self.image, self.image)
        path = os.path.join(self.tmp.name, "plan.plan.json")
        self.assertTrue(self.editor._write(path))
        self.assertFalse(self.editor._dirty)

        other = PlanEditor(self.root, floor=7)
        self.addCleanup(lambda: (setattr(other, "_dirty", False), other.close()))
        self.assertTrue(other.open_plan(path))
        self.assertEqual(other.obj_mgr.current_floor, 2)
        self.assertEqual(other.image_size, (400, 300))
        self.assertEqual(other.store.count(), self.editor.store.count())
        self.assertEqual(
            [f["geometry"] for f in other.store.get_all("Polygon")],
            [f["geometry"] for f in self.editor.store.get_all("Polygon")])
        self.assertFalse(other._dirty)

    def test_open_broken_file_does_not_crash(self):
        path = os.path.join(self.tmp.name, "bad.json")
        with open(path, "w") as f:
            f.write("{")
        import tkinter.messagebox as mb
        shown = []
        orig = mb.showerror
        mb.showerror = lambda *a, **k: shown.append(a)
        self.addCleanup(lambda: setattr(mb, "showerror", orig))
        self.assertFalse(self.editor.open_plan(path))
        self.assertEqual(len(shown), 1)


class TestBackdropRender(PlanEditorCase):
    def test_extreme_zoom_renders_only_visible_part(self):
        self.editor.load_backdrop(self.image)
        c = self.editor.canvas
        c.set_view(200, -150, meters_per_pixel=0.05)  # ~20 экранных px на пиксель плана
        photo = self.editor.backdrop._photo
        self.assertIsNotNone(photo)
        # кусок выровнен по границам пикселей плана: выступает за холст не
        # больше чем на 2 пикселя плана — но НЕ растёт с зумом (весь план
        # при таком зуме был бы ~8000x6000)
        slack = 2 / c.meters_per_pixel + 1
        self.assertLessEqual(photo.width(), c.width + slack)
        self.assertLessEqual(photo.height(), c.height + slack)
        self.assertLess(photo.width(), 2000)

    def test_view_outside_image_draws_nothing(self):
        self.editor.load_backdrop(self.image)
        self.editor.canvas.set_view(10_000, 10_000, meters_per_pixel=1.0)
        self.assertIsNone(self.editor.backdrop._item)

    def test_hidden_backdrop_draws_nothing(self):
        self.editor.load_backdrop(self.image)
        self.editor.backdrop.set_visible(False)
        self.assertIsNone(self.editor.backdrop._item)

    def test_backdrop_is_below_features(self):
        self.editor.load_backdrop(self.image)
        self.editor.obj_mgr.create_polygon([(10, -10), (50, -10), (50, -50)])
        w = self.editor.canvas.widget
        items = w.find_all()
        self.assertEqual(items[0], self.editor.backdrop._item)


class TestLayersAndImport(PlanEditorCase):
    def _import(self, data, name):
        import json
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        # подтверждения диалогов — «да»
        import tkinter.messagebox as mb
        orig = mb.askyesno
        mb.askyesno = lambda *a, **k: True
        self.addCleanup(lambda: setattr(mb, "askyesno", orig))
        return self.editor.import_json(path)

    def test_import_autoloads_backdrop_and_creates_layers(self):
        from tests.test_plan_import import ROOMS
        data = dict(ROOMS, image="plan", size=[400, 300])
        self.assertTrue(self._import(data, "rooms.json"))
        self.assertEqual(self.editor.image_size, (400, 300))
        self.assertEqual(self.editor.store.count("Polygon"), 2)
        self.assertIn("Комнаты", self.editor.store.layers)
        self.assertFalse(self.editor.store.layers["Граф"]["visible"])
        self.assertEqual(self.editor.store.get_all("Line"), [])  # граф скрыт
        # пустой «Основной» убран, активным стал первый импортированный слой
        self.assertNotIn("Основной", self.editor.store.layers)
        self.assertEqual(self.editor.store.active_layer, "Комнаты")

    def test_reimport_replaces_layer_no_duplicates(self):
        from tests.test_plan_import import ROOMS
        data = dict(ROOMS, image="plan", size=[400, 300])
        self._import(data, "rooms.json")
        self._import(data, "rooms.json")
        self.assertEqual(self.editor.store.count("Polygon"), 2)
        ids = [f["attrs"]["id"] for f in self.editor.store.all_features("Polygon")]
        self.assertEqual(len(ids), len(set(ids)))

    def test_hidden_layer_survives_save_and_open(self):
        from tests.test_plan_import import ROOMS, VECTOR
        self._import(dict(ROOMS, image="plan", size=[400, 300]), "rooms.json")
        self._import(dict(VECTOR, image="plan", size=[400, 300]), "vec.json")
        self.editor.store.set_flags("Комнаты", visible=False)
        self.editor.store.set_flags("Стены", locked=True)
        path = os.path.join(self.tmp.name, "p.plan.json")
        self.assertTrue(self.editor._write(path))

        other = PlanEditor(self.root)
        self.addCleanup(lambda: (setattr(other, "_dirty", False), other.close()))
        other.open_plan(path)
        self.assertEqual(other.store.count(), self.editor.store.count())
        self.assertFalse(other.store.layers["Комнаты"]["visible"])
        self.assertTrue(other.store.layers["Стены"]["locked"])
        self.assertEqual(list(other.store.layers), list(self.editor.store.layers))

    def test_locked_layer_not_hit_but_visible_on_canvas(self):
        from tests.test_plan_import import VECTOR
        self._import(dict(VECTOR, image="plan", size=[400, 300]), "vec.json")
        from ui.tk_tools import find_feature_at
        # до блокировки стена под курсором находится
        self.assertEqual(find_feature_at(self.editor.store, (10, -5), 1)[0], "Line")
        self.editor._on_layer_toggled("Стены", "locked", True)
        self.assertEqual(find_feature_at(self.editor.store, (10, -5), 1), (None, None))
        self.assertEqual(len(self.editor.store.visible_features("Line")), 1)

    def test_toggle_clears_selection_of_now_hidden_object(self):
        self.editor.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.editor._on_selection_changed([("Polygon", "O-001")])
        self.assertEqual(len(self.editor._selection), 1)
        self.editor._on_layer_toggled(self.editor.store.active_layer, "visible", False)
        self.assertEqual(self.editor._selection, [])

    def test_attr_layer_change_registers_layer(self):
        self.editor.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.editor.obj_mgr.save_attrs("O-001", "Polygon", {"layer": "Свой"})
        self.assertIn("Свой", self.editor.store.layers)

    def test_new_objects_go_to_active_layer(self):
        self.editor.store.add_layer("Ручной")
        self.editor.store.active_layer = "Ручной"
        self.editor.obj_mgr.create_point(1.0, -1.0)
        self.assertEqual(self.editor.store.find("Point", "P-001")["attrs"]["layer"], "Ручной")

    def test_delete_layer_with_confirmation(self):
        from tests.test_plan_import import VECTOR
        self._import(dict(VECTOR, image="plan", size=[400, 300]), "vec.json")
        self.editor.delete_layer_dialog("Стены")
        self.assertNotIn("Стены", self.editor.store.layers)
        self.assertEqual(self.editor.store.count("Line"), 0)

    def test_bad_json_reports_error(self):
        import tkinter.messagebox as mb
        shown = []
        orig = mb.showerror
        mb.showerror = lambda *a, **k: shown.append(a)
        self.addCleanup(lambda: setattr(mb, "showerror", orig))
        self.assertFalse(self._import({"nothing": 1}, "bad.json"))
        self.assertEqual(len(shown), 1)

    def test_merge_lines_keeps_source_layer(self):
        self.editor.store.add_layer("A")
        self.editor.store.active_layer = "A"
        self.editor.obj_mgr.create_line([(0, 0), (10, 0)])
        self.editor.obj_mgr.create_line([(10, 0), (20, 0)])
        self.editor.store.active_layer = "Основной"
        self.editor._on_merge_requested([("L-001", "Line"), ("L-002", "Line")])
        merged = self.editor.store.get_all("Line")
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["attrs"]["layer"], "A")


class TestMergePolygons(PlanEditorCase):
    def setUp(self):
        super().setUp()
        self.editor.weld_px.set(1)  # фигуры в тестах маленькие: допуск по умолчанию (6) им велик

    def make_pair(self, gap=0.0):
        e = self.editor
        e.store.add_layer("Комнаты")
        e.store.active_layer = "Комнаты"
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10), (0, -10)])
        e.obj_mgr.create_polygon([(10 + gap, 0), (20, 0), (20, -10), (10 + gap, -10)])
        e.store.set_attrs("Polygon", "O-001", {"name": "Каб. 1", "color": "#123456",
                                                "area_px": 5, "src_id": 7})
        e.store.active_layer = "Основной"
        self.root.update()

    def test_adjacent_rooms_become_one_polygon_not_hull(self):
        e = self.editor
        self.make_pair()
        e._on_merge_requested([("O-001", "Polygon"), ("O-002", "Polygon")])
        polys = e.store.get_all("Polygon")
        self.assertEqual(len(polys), 1)
        self.assertEqual(sorted(polys[0]["geometry"]),
                         sorted([(0, 0), (20, 0), (20, -10), (0, -10)]))
        a = polys[0]["attrs"]
        # слой/имя/цвет — от первого выбранного; привязки к исходнику не копируются
        self.assertEqual((a["layer"], a["name"], a["color"]),
                         ("Комнаты", "Каб. 1", "#123456"))
        self.assertNotIn("area_px", a)
        self.assertNotIn("src_id", a)
        self.assertEqual(e._selection, [("Polygon", polys[0]["attrs"]["id"])])

    def test_l_shape_keeps_concavity(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (20, 0), (20, -10), (0, -10)])
        e.obj_mgr.create_polygon([(0, -10), (10, -10), (10, -20), (0, -20)])
        self.root.update()
        e._on_merge_requested([("O-001", "Polygon"), ("O-002", "Polygon")])
        ring = e.store.get_all("Polygon")[0]["geometry"]
        self.assertEqual(len(ring), 6)          # Г-образная, а не выпуклый четырёхугольник
        self.assertNotIn((20, -20), ring)

    def test_gap_within_tolerance_is_closed(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (30, 0), (30, -30), (0, -30)])
        e.obj_mgr.create_polygon([(34, 0), (64, 0), (64, -30), (34, -30)])  # зазор 4
        self.root.update()
        e.weld_px.set(6)
        e._on_merge_requested([("O-001", "Polygon"), ("O-002", "Polygon")])
        self.assertEqual(e.store.count("Polygon"), 1)

    def test_far_apart_is_refused_and_nothing_changes(self):
        e = self.editor
        self.make_pair(gap=30)
        before = e.store.snapshot()
        e._on_merge_requested([("O-001", "Polygon"), ("O-002", "Polygon")])
        self.assertEqual(e.store.snapshot(), before)
        self.assertIn("Не объединено", e.status.label.cget("text"))

    def test_merge_is_one_undo_step(self):
        e = self.editor
        self.make_pair()
        e._on_merge_requested([("O-001", "Polygon"), ("O-002", "Polygon")])
        self.root.update()
        e._undo()
        self.assertEqual(sorted(f["attrs"]["id"] for f in e.store.get_all("Polygon")),
                         ["O-001", "O-002"])

    def test_three_rooms(self):
        e = self.editor
        for x in (0, 10, 20):
            e.obj_mgr.create_polygon([(x, 0), (x + 10, 0), (x + 10, -10), (x, -10)])
        self.root.update()
        e._on_merge_requested([("O-001", "Polygon"), ("O-002", "Polygon"),
                               ("O-003", "Polygon")])
        self.assertEqual(sorted(e.store.get_all("Polygon")[0]["geometry"]),
                         sorted([(0, 0), (30, 0), (30, -10), (0, -10)]))


class TestUndo(PlanEditorCase):
    def step(self):
        """Один «момент простоя» Tk — как между двумя действиями пользователя."""
        self.root.update()

    def test_select_is_default_tool(self):
        self.assertIs(self.editor._current_tool, self.editor.tools["select"])

    def test_undo_create_delete_and_redo(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        e.obj_mgr.create_polygon([(20, 0), (30, 0), (30, -10)])
        self.step()
        self.assertEqual(e.store.count("Polygon"), 2)
        e._undo()
        self.assertEqual(e.store.count("Polygon"), 1)
        e._undo()
        self.assertEqual(e.store.count("Polygon"), 0)
        e._undo()  # дальше нечего — не падает
        e._redo()
        e._redo()
        self.assertEqual(e.store.count("Polygon"), 2)

    def test_undo_geometry_edit(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        before = list(e.store.find("Polygon", "O-001")["geometry"])
        # так инструмент вершин/перемещения меняют геометрию: store + сигнал
        new = [(0, 0), (10, 0), (50, -50)]
        e.store.set_geometry("Polygon", "O-001", new)
        e._on_geometry_changed("O-001", "Polygon", new)
        self.step()
        e._undo()
        self.assertEqual(e.store.find("Polygon", "O-001")["geometry"], before)
        e._redo()
        self.assertEqual(e.store.find("Polygon", "O-001")["geometry"], new)

    def test_undo_attribute_edit(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        e.obj_mgr.save_attrs("O-001", "Polygon", {"name": "Каб. 5"})
        self.step()
        e._undo()
        self.assertEqual(e.store.find("Polygon", "O-001")["attrs"]["name"], "")

    def test_undo_close_gaps_and_layer_ops(self):
        e = self.editor
        e.apply_recognition(RECOG, self.image, self.image)
        self.step()
        before = [list(p["geometry"]) for p in e.store.get_all("Polygon")]
        e.weld_px.set(6)
        e.close_gaps()
        self.step()
        self.assertNotEqual([p["geometry"] for p in e.store.get_all("Polygon")], before)
        e._undo()
        self.assertEqual([p["geometry"] for p in e.store.get_all("Polygon")], before)

        e._on_layer_toggled("Комнаты", "visible", False)
        self.step()
        self.assertEqual(e.store.get_all("Polygon"), [])
        e._undo()
        self.assertTrue(e.store.layers["Комнаты"]["visible"])
        self.assertEqual(len(e.store.get_all("Polygon")), 2)

    def test_undo_import_removes_layers(self):
        from tests.test_plan_import import VECTOR
        import json
        path = os.path.join(self.tmp.name, "vec.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(dict(VECTOR, image="plan", size=[400, 300]), f)
        self.editor.import_json(path)
        self.step()
        self.assertIn("Стены", self.editor.store.layers)
        self.editor._undo()
        self.assertNotIn("Стены", self.editor.store.layers)
        self.assertEqual(self.editor.store.count(), 0)

    def test_burst_of_signals_is_one_step(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        e.obj_mgr.create_polygon([(20, 0), (30, 0), (30, -10)])
        self.step()  # оба создания — до простоя: один шаг истории
        e._undo()
        self.assertEqual(e.store.count("Polygon"), 0)

    def test_new_document_resets_history(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        e.apply_recognition(RECOG, self.image, self.image)
        e._undo()  # назад в «до распознавания» нельзя
        self.assertEqual(e.store.count("Polygon"), 2)

    def test_undo_clears_selection(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        e._on_selection_changed([("Polygon", "O-001")])
        e._undo()
        self.assertEqual(e._selection, [])

    def test_new_ids_do_not_collide_after_undo(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        e.obj_mgr.create_polygon([(20, 0), (30, 0), (30, -10)])
        self.step()
        e._undo()
        e.obj_mgr.create_polygon([(40, 0), (50, 0), (50, -10)])
        ids = [f["attrs"]["id"] for f in e.store.all_features("Polygon")]
        self.assertEqual(len(ids), len(set(ids)))


class TestUndoButtonsAndKeys(PlanEditorCase):
    def step(self):
        self.root.update()

    def state(self, btn):
        return str(btn["state"])

    def test_buttons_follow_history(self):
        e = self.editor
        self.assertEqual((self.state(e.undo_btn), self.state(e.redo_btn)),
                         ("disabled", "disabled"))
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        self.assertEqual((self.state(e.undo_btn), self.state(e.redo_btn)),
                         ("normal", "disabled"))
        e.undo_btn.invoke()
        self.assertEqual(e.store.count("Polygon"), 0)
        self.assertEqual((self.state(e.undo_btn), self.state(e.redo_btn)),
                         ("disabled", "normal"))
        e.redo_btn.invoke()
        self.assertEqual(e.store.count("Polygon"), 1)
        self.assertEqual((self.state(e.undo_btn), self.state(e.redo_btn)),
                         ("normal", "disabled"))

    def test_buttons_reset_for_new_document(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        e.apply_recognition(RECOG, self.image, self.image)
        self.assertEqual(self.state(e.undo_btn), "disabled")

    def test_button_undoes_vertex_move_not_only_gap_closing(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        new = [(0, 0), (10, 0), (50, -50)]
        e.store.set_geometry("Polygon", "O-001", new)
        e._on_geometry_changed("O-001", "Polygon", new)
        self.step()
        self.assertEqual(self.state(e.undo_btn), "normal")
        e.undo_btn.invoke()
        self.assertEqual(e.store.find("Polygon", "O-001")["geometry"],
                         [(0, 0), (10, 0), (10, -10)])

    def press(self, seq):
        self.editor.top.update()
        self.root.update()
        self.root.focus_force()
        return seq

    def test_ctrl_z_event_on_canvas(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        e.canvas.widget.focus_force()
        self.step()
        e.canvas.widget.event_generate("<Control-z>")
        self.step()
        self.assertEqual(e.store.count("Polygon"), 0)

    def test_ctrl_z_works_with_focus_in_entry(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        entries = [w for w in self._all_widgets(e.top) if isinstance(w, ttk.Spinbox)]
        spin = entries[0]
        spin.focus_force()
        self.step()
        spin.event_generate("<Control-z>")
        self.step()
        self.assertEqual(e.store.count("Polygon"), 0)

    def test_ctrl_c_in_entry_is_not_hijacked(self):
        e = self.editor
        e.obj_mgr.create_polygon([(0, 0), (10, 0), (10, -10)])
        self.step()
        e._on_selection_changed([("Polygon", "O-001")])
        spin = [w for w in self._all_widgets(e.top) if isinstance(w, ttk.Spinbox)][0]
        spin.focus_force()
        self.step()
        e.obj_mgr._clipboard = []
        spin.event_generate("<Control-c>")
        self.step()
        self.assertEqual(e.obj_mgr._clipboard, [])  # копирование объекта не сработало

    def test_click_on_canvas_takes_focus_even_after_tool_switch(self):
        e = self.editor
        spin = [w for w in self._all_widgets(e.top) if isinstance(w, ttk.Spinbox)][0]
        spin.focus_force()
        self.step()
        for tool in ("pan", "select", "polygon", "select"):
            e.toolbar.activate(tool)
        spin.focus_force()
        self.step()
        e.canvas.widget.event_generate("<ButtonPress-1>", x=10, y=10)
        self.step()
        self.assertIs(self.root.focus_get(), e.canvas.widget)

    def _all_widgets(self, w):
        out = []
        for c in w.winfo_children():
            out.append(c)
            out.extend(self._all_widgets(c))
        return out


class TestFillInEditor(PlanEditorCase):
    def test_fill_default_and_hidden_layer_not_filled(self):
        e = self.editor
        self.assertGreater(e.backdrop.fill_opacity, 0)
        e.apply_recognition(RECOG, self.image, self.image)
        self.assertEqual(len(e._fill_items()), 2)
        e.store.set_flags("Комнаты", visible=False)
        self.assertEqual(e._fill_items(), [])

    def test_fill_slider_changes_opacity_and_draws(self):
        e = self.editor
        e.apply_recognition(RECOG, self.image, self.image)
        e.fill_scale.set(0)
        self.assertEqual(e.backdrop.fill_opacity, 0.0)
        e.fill_scale.set(80)
        self.assertAlmostEqual(e.backdrop.fill_opacity, 0.8)
        self.assertIsNotNone(e.backdrop._item)


class TestSupport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def test_toolbar_action_button(self):
        tb = Toolbar(self.root)
        calls = []
        tb.add_action_button("X", lambda: calls.append(1))
        btn = [w for w in tb._first_row.winfo_children()
               if isinstance(w, ttk.Button) and w.cget("text") == "X"][0]
        btn.invoke()
        self.assertEqual(calls, [1])

    def test_sync_counters_uses_max_suffix(self):
        store = FeatureStore()
        store.add("Line", [(0, 0), (1, 1)], obj_id="L-001")
        store.add("Line", [(0, 0), (1, 1)], obj_id="L-007")
        store.add("Polygon", [(0, 0), (1, 0), (1, 1)], obj_id="custom")
        mgr = ObjectManager(store, UndoManager())
        mgr.sync_counters()
        self.assertEqual(mgr.create_line([(0, 0), (2, 2)]), "L-008")
        self.assertEqual(mgr.create_polygon([(0, 0), (1, 0), (1, 1)]), "O-001")

class TestSessionRestore(PlanEditorCase):
    """Автосохранение и вопрос «открыть последнее» при открытии редактора."""

    def setUp(self):
        super().setUp()
        self.session = PlanSession(os.path.join(self.tmp.name, "sess"))
        self.editor._dirty = False
        self.editor.close()
        self.editor = PlanEditor(self.root, floor=2, session=self.session)

    def fill(self, editor=None):
        e = editor or self.editor
        e.load_backdrop(self.image)
        e.obj_mgr.create_polygon([(0, 0), (30, 0), (30, -30), (0, -30)])
        e.obj_mgr.create_point(5, -5)
        self.root.update()

    def test_no_session_no_question(self):
        with mock.patch("ui.tk_plan_editor.messagebox.askyesno") as ask:
            self.assertFalse(self.editor.offer_restore())
        ask.assert_not_called()

    def test_autosave_runs_after_delay(self):
        self.editor.AUTOSAVE_DELAY_MS = 20
        self.fill()
        deadline = time.time() + 3
        while self.session.read_meta() is None and time.time() < deadline:
            self.root.update()
            time.sleep(0.01)
        meta = self.session.read_meta()
        self.assertIsNotNone(meta)
        self.assertTrue(meta["dirty"])
        self.assertEqual(meta["objects"], 2)

    def test_empty_editor_does_not_overwrite_session(self):
        self.fill()
        self.editor._autosave()
        self.editor._dirty = False
        self.editor.close()
        other = PlanEditor(self.root, floor=2, session=self.session)
        self.addCleanup(lambda: other.top.winfo_exists() and other.close())
        with mock.patch("ui.tk_plan_editor.messagebox.askyesno", return_value=False):
            other.offer_restore()
        other.close()  # пустой, без правок
        self.assertIsNotNone(self.session.read_meta())
        self.assertEqual(self.session.read_meta()["objects"], 2)

    def test_unsaved_work_is_restored_after_close_without_saving(self):
        self.fill()
        self.editor._autosave()
        with mock.patch("ui.tk_plan_editor.messagebox.askyesnocancel",
                        return_value=False):  # «Нет» — не писать в файл
            self.editor.close()
        other = PlanEditor(self.root, floor=1, session=self.session)
        self.addCleanup(lambda: setattr(other, "_dirty", False) or
                        (other.top.winfo_exists() and other.close()))
        with mock.patch("ui.tk_plan_editor.messagebox.askyesno",
                        return_value=True) as ask:
            self.assertTrue(other.offer_restore())
        self.assertIn("не записанные", ask.call_args[0][1])
        self.assertEqual(other.store.count("Polygon"), 1)
        self.assertEqual(other.store.count("Point"), 1)
        self.assertEqual(other.obj_mgr.current_floor, 2)
        self.assertEqual(other.image_size, (400, 300))
        self.assertTrue(other._dirty)

    def test_declined_restore_leaves_editor_empty(self):
        self.fill()
        self.editor._autosave()
        self.editor._dirty = False
        self.editor.close()
        other = PlanEditor(self.root, session=self.session)
        self.addCleanup(lambda: other.top.winfo_exists() and other.close())
        with mock.patch("ui.tk_plan_editor.messagebox.askyesno", return_value=False):
            self.assertFalse(other.offer_restore())
        self.assertEqual(other.store.count("Polygon"), 0)

    def test_saved_plan_reopens_from_its_file(self):
        self.fill()
        path = os.path.join(self.tmp.name, "my.plan.json")
        self.assertTrue(self.editor._write(path))
        self.assertFalse(self.session.read_meta()["dirty"])
        self.editor.close()
        other = PlanEditor(self.root, session=self.session)
        self.addCleanup(lambda: other.top.winfo_exists() and other.close())
        with mock.patch("ui.tk_plan_editor.messagebox.askyesno",
                        return_value=True) as ask:
            self.assertTrue(other.offer_restore())
        self.assertIn("my.plan.json", ask.call_args[0][1])
        self.assertEqual(other.plan_path, path)
        self.assertFalse(other._dirty)
        self.assertEqual(other.store.count("Polygon"), 1)

    def test_layers_survive_restore(self):
        self.fill()
        self.editor.store.add_layer("Мои")
        self.editor.store.set_flags("Мои", locked=True)
        self.editor._autosave()
        self.editor._dirty = False
        self.editor.close()
        other = PlanEditor(self.root, session=self.session)
        self.addCleanup(lambda: other.top.winfo_exists() and other.close())
        with mock.patch("ui.tk_plan_editor.messagebox.askyesno", return_value=True):
            other.offer_restore()
        layers = {l["name"]: l for l in other.store.layers_as_list()}
        self.assertTrue(layers["Мои"]["locked"])

    def test_editor_without_session_never_writes(self):
        e = PlanEditor(self.root)
        self.addCleanup(lambda: setattr(e, "_dirty", False) or
                        (e.top.winfo_exists() and e.close()))
        e.load_backdrop(self.image)
        self.assertFalse(e._autosave())


if __name__ == "__main__":
    unittest.main()
