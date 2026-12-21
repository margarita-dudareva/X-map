"""Требует настоящего tkinter. Клики по строкам эмулируются вызовом
приватных _emit_*/_toggle_* методов напрямую (не через nearest()/
identify_row(), которые нуждаются в реально размеченном окне — см.
комментарий в tk_left_panel.py), event_generate тоже не используется
(виснет в этой безголовой среде без WindowServer)."""
import tkinter
import unittest
import unittest.mock

from ui.tk_left_panel import LeftPanel


class TkTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


class TestObjects(TkTestCase):
    def test_add_item_creates_floor_group(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        self.assertEqual(panel.count(), 1)
        self.assertIn(1, panel._floor_nodes)
        floor_node = panel._floor_nodes[1]
        self.assertEqual(panel.tree.item(floor_node, "text"), "Этаж 1")

    def test_items_grouped_under_correct_floor(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("P-002", "Point", 2)
        self.assertEqual(len(panel._floor_nodes), 2)
        self.assertEqual(panel.count(), 2)

    def test_floors_sorted_numerically(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-003", "Point", 3)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("P-002", "Point", 2)
        top_level = panel.tree.get_children("")
        floors_in_order = [panel.tree.item(n, "text") for n in top_level]
        self.assertEqual(floors_in_order, ["Этаж 1", "Этаж 2", "Этаж 3"])

    def test_remove_item_updates_count(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.remove_item("P-001")
        self.assertEqual(panel.count(), 0)
        self.assertFalse(panel.tree.exists(panel._floor_nodes[1]) and
                          "P-001" in panel._obj_nodes)

    def test_remove_missing_item_is_noop(self):
        panel = LeftPanel(self.root)
        panel.remove_item("P-999")  # не должно бросать

    def test_clear_removes_everything(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("L-001", "Line", 2)
        panel.clear()
        self.assertEqual(panel.count(), 0)
        self.assertEqual(panel.tree.get_children(""), ())

    def test_item_clicked_signal_on_select(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        received = []
        panel.item_clicked.connect(lambda obj_id: received.append(obj_id))
        panel.tree.selection_set(panel._obj_nodes["P-001"])
        panel._on_select(None)
        self.assertEqual(received, ["P-001"])

    def test_select_item_sets_treeview_selection(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.select_item("P-001")
        self.assertEqual(panel.tree.selection(), (panel._obj_nodes["P-001"],))

    def test_select_item_does_not_reemit_item_clicked(self):
        """Регрессия: select_item() вызывается ПОСЛЕ того, как выбор уже
        произошёл где-то ещё (клик по карте, поиск, дублирование) — это
        просто подсветка строки в списке. Но selection_set() сам по себе
        генерирует <<TreeviewSelect>>, и без подавления это заново
        эмитило бы item_clicked -> tk_app._on_left_panel_item_clicked ->
        центрирование карты. Получалось, что ЛЮБОЙ выбор объекта (даже
        клик прямо по нему на карте, где центрировать нечего) через
        мгновение сам дёргал камеру — то самое "при выборе объекта он
        открывается близко", хотя видимого клика по левой панели не было."""
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("P-002", "Point", 1)
        received = []
        panel.item_clicked.connect(lambda obj_id: received.append(obj_id))

        panel.select_item("P-001")
        self.root.update()  # <<TreeviewSelect>> у Tk уходит в очередь ("tail")
        self.assertEqual(received, [])

        panel.select_item("P-002")
        self.root.update()
        self.assertEqual(received, [])

    def test_genuine_user_selection_still_emits_item_clicked(self):
        """Подавление в select_item() не должно ломать обычный клик
        пользователя по строке — тот идёт через selection_set() Treeview
        напрямую, минуя select_item()."""
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        received = []
        panel.item_clicked.connect(lambda obj_id: received.append(obj_id))
        panel.tree.selection_set(panel._obj_nodes["P-001"])
        self.root.update()
        self.assertEqual(received, ["P-001"])

    def test_select_item_already_selected_does_not_touch_tk_selection(self):
        """Регрессия: клик по строке -> <<TreeviewSelect>> -> item_clicked ->
        обработчик наверху (tk_app._select_overlay) снова зовёт
        select_item() на тот же узел. Если бы select_item() безусловно
        дёргал selection_set(), Tk сгенерировал бы <<TreeviewSelect>>
        заново — и так по кругу бесконечно (реально воспроизведено при
        клике по оверлею в левой панели — приложение зависало)."""
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.select_item("P-001")
        with unittest.mock.patch.object(panel.tree, "selection_set") as mocked:
            panel.select_item("P-001")  # уже выбран
            mocked.assert_not_called()

    def test_select_item_different_node_still_updates_selection(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("P-002", "Point", 1)
        panel.select_item("P-001")
        with unittest.mock.patch.object(panel.tree, "selection_set") as mocked:
            panel.select_item("P-002")
            mocked.assert_called_once()

        # Без мока selection_set — теперь реально проверяем, что второй
        # раз (другой узел) действительно переключает выбор.
        panel.select_item("P-002")
        self.assertEqual(panel.tree.selection(), (panel._obj_nodes["P-002"],))

    def test_reentrant_select_from_click_handler_does_not_loop(self):
        """Прямая симуляция бага: обработчик item_clicked сам вызывает
        select_item() на тот же obj_id (как делает tk_app._select_overlay).
        Без фикса это привело бы к повторному selection_set() и, в
        реальном Tk, к новому <<TreeviewSelect>> — бесконечно."""
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.tree.selection_set(panel._obj_nodes["P-001"])

        calls = []

        def on_clicked(obj_id):
            calls.append(obj_id)
            panel.select_item(obj_id)  # реентрантный вызов, как в tk_app.py

        panel.item_clicked.connect(on_clicked)
        panel._on_select(None)  # эмулируем срабатывание <<TreeviewSelect>>
        self.assertEqual(calls, ["P-001"])

    def test_emit_if_already_selected_fires_for_already_selected_row(self):
        """Регрессия «через раз»: <<TreeviewSelect>> не срабатывает при
        повторном клике по уже выделенной строке (Tk эмитит событие только
        когда выбор реально меняется) — из-за этого повторный клик по
        оверлею в списке иногда не включал редактирование. Обработчик
        нажатия мыши должен сам эмитить item_clicked в этом случае."""
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.tree.selection_set(panel._obj_nodes["P-001"])
        received = []
        panel.item_clicked.connect(lambda obj_id: received.append(obj_id))
        panel._emit_if_already_selected(panel._obj_nodes["P-001"])
        self.assertEqual(received, ["P-001"])

    def test_emit_if_already_selected_noop_for_unselected_row(self):
        """Новая (ещё не выбранная) строка обрабатывается обычным
        <<TreeviewSelect>>-путём — здесь эмиссии быть не должно, иначе
        item_clicked прилетел бы дважды на одном клике."""
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("P-002", "Point", 1)
        panel.tree.selection_set(panel._obj_nodes["P-001"])
        received = []
        panel.item_clicked.connect(lambda obj_id: received.append(obj_id))
        panel._emit_if_already_selected(panel._obj_nodes["P-002"])
        self.assertEqual(received, [])

    def test_emit_if_already_selected_noop_for_empty_node(self):
        panel = LeftPanel(self.root)
        received = []
        panel.item_clicked.connect(lambda obj_id: received.append(obj_id))
        panel._emit_if_already_selected("")  # клик мимо строк — identify_row вернёт ""
        self.assertEqual(received, [])


class TestLabelAndUpdates(TkTestCase):
    """Оверлей использует технический obj_id ("overlay"), но хочет
    показывать в списке своё имя файла, менять его и переносить между
    этажами при редактировании атрибутов."""

    def test_label_overrides_displayed_text(self):
        panel = LeftPanel(self.root)
        panel.add_item("overlay", "Image", 1, label="план_1_этажа.png")
        node = panel._obj_nodes["overlay"]
        self.assertEqual(panel.tree.item(node, "text"), "🖼 план_1_этажа.png")

    def test_no_label_falls_back_to_obj_id(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        node = panel._obj_nodes["P-001"]
        self.assertEqual(panel.tree.item(node, "text"), "📍 P-001")

    def test_update_item_text_changes_label_not_id(self):
        panel = LeftPanel(self.root)
        panel.add_item("overlay", "Image", 1, label="old.png")
        panel.update_item_text("overlay", "Image", "new.png")
        node = panel._obj_nodes["overlay"]
        self.assertEqual(panel.tree.item(node, "text"), "🖼 new.png")
        self.assertIn("overlay", panel._obj_nodes)  # id не менялся

    def test_update_item_text_missing_obj_is_noop(self):
        panel = LeftPanel(self.root)
        panel.update_item_text("nope", "Image", "x")  # не должно бросать

    def test_move_item_floor_reparents_to_existing_floor(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("overlay", "Image", 1, label="a.png")
        panel.move_item_floor("overlay", 2)
        node = panel._obj_nodes["overlay"]
        self.assertEqual(panel.tree.parent(node), panel._floor_nodes[2])
        self.assertNotEqual(panel.tree.parent(node), panel._floor_nodes[1])

    def test_move_item_floor_creates_new_floor_group(self):
        panel = LeftPanel(self.root)
        panel.add_item("overlay", "Image", 1, label="a.png")
        panel.move_item_floor("overlay", 9)
        self.assertIn(9, panel._floor_nodes)
        node = panel._obj_nodes["overlay"]
        self.assertEqual(panel.tree.parent(node), panel._floor_nodes[9])

    def test_move_item_floor_missing_obj_is_noop(self):
        panel = LeftPanel(self.root)
        panel.move_item_floor("nope", 3)  # не должно бросать
        self.assertNotIn(3, panel._floor_nodes)

    def test_rename_item_rekeys_updates_text_and_values(self):
        """Регрессия: после переименования "id" через панель атрибутов
        строка в дереве должна и выглядеть, и откликаться на клики/
        move_item_floor по НОВОМУ id, а не оставаться привязанной к
        старому до перезагрузки проекта."""
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        node = panel._obj_nodes["P-001"]

        panel.rename_item("P-001", "MY-NAME", "Point")

        self.assertNotIn("P-001", panel._obj_nodes)
        self.assertIs(panel._obj_nodes["MY-NAME"], node)
        self.assertEqual(panel.tree.item(node, "text"), "📍 MY-NAME")
        self.assertEqual(panel.tree.item(node, "values"), ("MY-NAME",))

    def test_rename_item_then_move_item_floor_finds_it_by_new_id(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.rename_item("P-001", "MY-NAME", "Point")
        panel.move_item_floor("MY-NAME", 2)
        node = panel._obj_nodes["MY-NAME"]
        self.assertEqual(panel.tree.parent(node), panel._floor_nodes[2])

    def test_rename_item_missing_obj_is_noop(self):
        panel = LeftPanel(self.root)
        panel.rename_item("nope", "new", "Point")  # не должно бросать
        self.assertNotIn("new", panel._obj_nodes)


class TestFloorVisibility(TkTestCase):
    def test_toggle_floor_hides_then_shows(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        received = []
        panel.floor_visibility.connect(lambda floor, vis: received.append((floor, vis)))
        panel._toggle_floor(1, False)
        panel._toggle_floor(1, True)
        self.assertEqual(received, [(1, False), (1, True)])
        self.assertNotIn(1, panel._hidden_floors)

    def test_show_all_clears_hidden_floors(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        panel.add_item("P-002", "Point", 2)
        panel._toggle_floor(1, False)
        panel._toggle_floor(2, False)
        received = []
        panel.floor_visibility.connect(lambda floor, vis: received.append((floor, vis)))
        panel._show_all()
        self.assertEqual(set(received), {(1, True), (2, True)})
        self.assertEqual(panel._hidden_floors, set())


class TestFiles(TkTestCase):
    def test_add_file_no_duplicates(self):
        panel = LeftPanel(self.root)
        panel.add_file("/a/b.geojson")
        panel.add_file("/a/b.geojson")
        self.assertEqual(panel.files_list.size(), 1)

    def test_set_files_replaces_list(self):
        panel = LeftPanel(self.root)
        panel.add_file("/old.geojson")
        panel.set_files([("/new1.geojson", None), ("/new2.geojson", "custom label")])
        self.assertEqual(panel._file_paths, ["/new1.geojson", "/new2.geojson"])
        self.assertEqual(panel.files_list.size(), 2)

    def test_remove_file(self):
        panel = LeftPanel(self.root)
        panel.add_file("/a.geojson")
        panel.add_file("/b.geojson")
        panel.remove_file("/a.geojson")
        self.assertEqual(panel._file_paths, ["/b.geojson"])

    def test_clear_files(self):
        panel = LeftPanel(self.root)
        panel.add_file("/a.geojson")
        panel.clear_files()
        self.assertEqual(panel._file_paths, [])
        self.assertEqual(panel.files_list.size(), 0)

    def test_emit_file_clicked_by_index(self):
        panel = LeftPanel(self.root)
        panel.add_file("/a.geojson")
        panel.add_file("/b.geojson")
        received = []
        panel.file_clicked.connect(lambda p: received.append(p))
        panel._emit_file_clicked(1)
        self.assertEqual(received, ["/b.geojson"])

    def test_emit_file_open_by_index(self):
        panel = LeftPanel(self.root)
        panel.add_file("/a.geojson")
        received = []
        panel.file_open_requested.connect(lambda p: received.append(p))
        panel._emit_file_open(0)
        self.assertEqual(received, ["/a.geojson"])

    def test_emit_out_of_range_index_is_noop(self):
        panel = LeftPanel(self.root)
        received = []
        panel.file_clicked.connect(lambda p: received.append(p))
        panel._emit_file_clicked(99)
        self.assertEqual(received, [])


class TestSearch(TkTestCase):
    def test_enter_emits_query(self):
        panel = LeftPanel(self.root)
        panel.search_var.set("P-001")
        received = []
        panel.search_requested.connect(lambda q: received.append(q))
        panel._on_search()
        self.assertEqual(received, ["P-001"])

    def test_blank_query_is_noop(self):
        panel = LeftPanel(self.root)
        panel.search_var.set("   ")
        received = []
        panel.search_requested.connect(lambda q: received.append(q))
        panel._on_search()
        self.assertEqual(received, [])


class TestDuplicateFromPanel(TkTestCase):
    """Правый клик по объекту в левой панели -> "🗐 Дублировать". Сам
    tk_popup() (реальное всплывающее меню) в headless-окружении не
    поднять — логика вынесена в _emit_duplicate(node), тестируется
    напрямую по известному node, как identify_row-зависимые обработчики
    в остальных тестах этого файла."""

    def test_emit_duplicate_sends_obj_id(self):
        panel = LeftPanel(self.root)
        panel.add_item("P-001", "Point", 1)
        node = panel._obj_nodes["P-001"]
        received = []
        panel.duplicate_requested.connect(lambda obj_id: received.append(obj_id))
        panel._emit_duplicate(node)
        self.assertEqual(received, ["P-001"])


if __name__ == "__main__":
    unittest.main()
