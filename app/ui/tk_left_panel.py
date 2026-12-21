"""Левая панель — объекты по этажам + список открытых файлов.

Замена left_panel.py (QListWidget/самодельный FloorGroup): ttk.Treeview с
узлами-этажами и объектами внутри — сворачивание/разворачивание уже есть
из коробки, отдельный виджет на каждую группу не нужен.
"""
import os
import tkinter
from tkinter import ttk

from core.events import Signal

ICONS = {"Point": "📍", "Line": "〰", "Polygon": "⬡", "Image": "🖼", "Relation": "➜"}


class LeftPanel:
    def __init__(self, parent):
        self.frame = ttk.Frame(parent)

        self.item_clicked = Signal()          # obj_id
        self.floor_visibility = Signal()      # floor, visible
        self.file_clicked = Signal()          # path
        self.file_open_requested = Signal()   # path
        self.file_remove_requested = Signal()  # path
        self.file_delete_requested = Signal()  # path
        self.search_requested = Signal()      # query
        self.duplicate_requested = Signal()   # obj_id

        self._floor_nodes = {}   # floor -> tree item id
        self._obj_nodes = {}     # obj_id -> tree item id
        self._hidden_floors = set()
        self._file_paths = []    # индекс listbox -> путь
        self._suppress_item_clicked = False  # см. select_item()

        self._build_ui()

    def _build_ui(self):
        header = ttk.Frame(self.frame)
        header.pack(fill="x", padx=4, pady=(4, 0))
        ttk.Label(header, text="Объекты", font=("", 10, "bold")).pack(side="left")
        ttk.Button(header, text="Показать все", command=self._show_all).pack(side="right")

        search_row = ttk.Frame(self.frame)
        search_row.pack(fill="x", padx=4, pady=(4, 0))
        self.search_var = tkinter.StringVar()
        self.search_entry = ttk.Entry(search_row, textvariable=self.search_var)
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_entry.bind("<Return>", lambda e: self._on_search())
        ttk.Button(search_row, text="🔍", width=3, command=self._on_search).pack(
            side="left", padx=(4, 0))

        self.tree = ttk.Treeview(self.frame, show="tree", selectmode="browse")
        self.tree.pack(fill="both", expand=True, padx=4, pady=4)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        # <<TreeviewSelect>> срабатывает только когда выбор Tk реально
        # меняется — повторный клик по уже выделенной строке (например,
        # вернулись сюда после того, как переключили инструмент на
        # тулбаре, а выбор в дереве так и остался прежним) событие не
        # генерирует вообще. Ловим этот случай отдельно, по нажатию
        # мыши — привязка на самом виджете срабатывает раньше встроенной
        # обработки Treeview, так что self.tree.selection() тут ещё
        # старая (до клика), и можно точно определить "кликнули по уже
        # выбранной строке".
        self.tree.bind("<Button-1>", self._on_tree_press)
        self.tree.bind("<Button-3>", self._on_tree_right_click)

        self.count_label = ttk.Label(self.frame, text="0 объектов", foreground="#888")
        self.count_label.pack(fill="x", padx=4)

        ttk.Label(self.frame, text="Открытые файлы", font=("", 9, "bold")).pack(
            fill="x", padx=4, pady=(8, 0))
        self.files_list = tkinter.Listbox(self.frame, height=6, exportselection=False)
        self.files_list.pack(fill="x", padx=4, pady=4)
        self.files_list.bind("<Button-1>", self._on_file_click)
        self.files_list.bind("<Double-Button-1>", self._on_file_double_click)
        self.files_list.bind("<Button-3>", self._on_file_right_click)

    # ─── объекты ─────────────────────────────────────────────────────────

    def _get_or_create_floor(self, floor: int):
        if floor not in self._floor_nodes:
            node = self.tree.insert("", "end", text=f"Этаж {floor}",
                                     open=True, tags=("floor",))
            self._floor_nodes[floor] = node
            self._resort_floors()
        return self._floor_nodes[floor]

    def _resort_floors(self):
        for index, floor in enumerate(sorted(self._floor_nodes)):
            self.tree.move(self._floor_nodes[floor], "", index)

    def add_item(self, obj_id: str, geom_type: str, floor: int, label: str = None):
        """label — что показать вместо obj_id (например, имя файла для
        оверлея, у которого obj_id — технический константный идентификатор,
        а не то, что хочется увидеть в списке)."""
        parent = self._get_or_create_floor(floor)
        icon = ICONS.get(geom_type, "•")
        text = label if label is not None else obj_id
        node = self.tree.insert(parent, "end", text=f"{icon} {text}",
                                 values=(obj_id,), tags=("object",))
        self._obj_nodes[obj_id] = node
        self._update_count()

    def remove_item(self, obj_id: str):
        node = self._obj_nodes.pop(obj_id, None)
        if node is not None and self.tree.exists(node):
            self.tree.delete(node)
        self._update_count()

    def update_item_text(self, obj_id: str, geom_type: str, label: str):
        """Меняет отображаемый текст (например, после переименования),
        сам obj_id (ключ для поиска/выбора) не трогает."""
        node = self._obj_nodes.get(obj_id)
        if node is None:
            return
        icon = ICONS.get(geom_type, "•")
        self.tree.item(node, text=f"{icon} {label}")

    def rename_item(self, old_obj_id: str, new_obj_id: str, geom_type: str,
                     label: str = None):
        """Переносит запись об объекте на новый obj_id — после
        переименования "id" через панель атрибутов узел дерева тот же, но
        ключ в _obj_nodes, отображаемый текст и values (по ним клик по
        строке узнаёт, какой obj_id кликнули) всё ещё указывают на старый
        id. Без этого объект в списке визуально "не переименовывается" и
        перестаёт откликаться на клики/move_item_floor до перезагрузки
        проекта, хотя в хранилище id уже сменился."""
        node = self._obj_nodes.pop(old_obj_id, None)
        if node is None:
            return
        self._obj_nodes[new_obj_id] = node
        self.tree.item(node, values=(new_obj_id,))
        icon = ICONS.get(geom_type, "•")
        text = label if label is not None else new_obj_id
        self.tree.item(node, text=f"{icon} {text}")

    def move_item_floor(self, obj_id: str, floor: int):
        """Переносит уже существующий объект в другую этажную группу
        (например, после смены этажа через панель атрибутов)."""
        node = self._obj_nodes.get(obj_id)
        if node is None:
            return
        new_parent = self._get_or_create_floor(floor)
        self.tree.move(node, new_parent, "end")

    def select_item(self, obj_id: str):
        """Программно подсвечивает строку — вызывается ПОСЛЕ того, как
        выбор уже произошёл где-то ещё (клик по карте, поиск,
        дублирование и т.п.), просто чтобы синхронизировать список.
        selection_set() сам по себе генерирует <<TreeviewSelect>> (это
        внутреннее поведение Treeview, не наша логика) — без подавления
        это заново эмитило бы item_clicked, а обработчик наверху
        (tk_app._on_left_panel_item_clicked) среди прочего центрирует
        карту на объекте: получалось, что ЛЮБОЙ выбор объекта (даже клик
        прямо по нему на карте) через долю секунды сам дёргал камеру —
        то самое "при выборе объекта он открывается близко", хотя
        видимого клика по левой панели не было."""
        node = self._obj_nodes.get(obj_id)
        if node is None:
            return
        if self.tree.selection() == (node,):
            # Уже выбран — не дёргаем selection_set() повторно. Иначе
            # клик по строке -> <<TreeviewSelect>> -> item_clicked ->
            # обработчик наверху зовёт select_item() на тот же узел ->
            # Tk генерирует <<TreeviewSelect>> заново -> бесконечный цикл
            # (реально воспроизведено через оверлей в левой панели).
            return
        self._suppress_item_clicked = True
        self.tree.selection_set(node)
        self.tree.see(node)
        # <<TreeviewSelect>>, который сгенерировал selection_set(), у Tk
        # уходит в очередь ("tail"), а не срабатывает синхронно тут же —
        # снимаем подавление только после того, как Tk эту очередь
        # обработает, иначе флаг сбросится раньше, чем событие долетит.
        self.tree.after_idle(self._clear_suppress_item_clicked)

    def _clear_suppress_item_clicked(self):
        self._suppress_item_clicked = False

    def clear(self):
        for node in list(self._floor_nodes.values()):
            if self.tree.exists(node):
                self.tree.delete(node)
        self._floor_nodes.clear()
        self._obj_nodes.clear()
        self._hidden_floors.clear()
        self._update_count()

    def count(self) -> int:
        return len(self._obj_nodes)

    def _update_count(self):
        self.count_label.config(text=f"{len(self._obj_nodes)} объектов")

    def _on_select(self, event):
        if self._suppress_item_clicked:
            return
        selection = self.tree.selection()
        if not selection:
            return
        values = self.tree.item(selection[0], "values")
        if values:
            self.item_clicked.emit(values[0])

    def _on_tree_press(self, event):
        # identify_row(event.y) требует размеченного окна, как и
        # nearest() у files_list ниже — сама логика поэтому вынесена в
        # testable _emit_if_already_selected(node), вызываемый напрямую
        # из тестов с известным node.
        node = self.tree.identify_row(event.y)
        self._emit_if_already_selected(node)

    def _emit_if_already_selected(self, node: str):
        if not node or node not in self.tree.selection():
            return
        values = self.tree.item(node, "values")
        if values:
            self.item_clicked.emit(values[0])

    def _on_tree_right_click(self, event):
        node = self.tree.identify_row(event.y)
        if not node:
            return
        tags = self.tree.item(node, "tags")
        if "floor" in tags:
            self._show_floor_menu(node, event)
        elif "object" in tags:
            self._show_object_menu(node, event)

    def _show_floor_menu(self, node, event):
        floor = next((f for f, n in self._floor_nodes.items() if n == node), None)
        if floor is None:
            return
        menu = tkinter.Menu(self.tree, tearoff=0)
        if floor in self._hidden_floors:
            menu.add_command(label=f"Показать этаж {floor}",
                              command=lambda: self._toggle_floor(floor, True))
        else:
            menu.add_command(label=f"Скрыть этаж {floor}",
                              command=lambda: self._toggle_floor(floor, False))
        menu.tk_popup(event.x_root, event.y_root)

    def _show_object_menu(self, node, event):
        menu = tkinter.Menu(self.tree, tearoff=0)
        menu.add_command(label="🗐 Дублировать",
                          command=lambda: self._emit_duplicate(node))
        menu.tk_popup(event.x_root, event.y_root)

    def _emit_duplicate(self, node):
        values = self.tree.item(node, "values")
        if values:
            self.duplicate_requested.emit(values[0])

    def _toggle_floor(self, floor: int, visible: bool):
        if visible:
            self._hidden_floors.discard(floor)
        else:
            self._hidden_floors.add(floor)
        self.floor_visibility.emit(floor, visible)

    def _show_all(self):
        for floor in list(self._hidden_floors):
            self._hidden_floors.discard(floor)
            self.floor_visibility.emit(floor, True)

    def _on_search(self):
        query = self.search_var.get()
        if query.strip():
            self.search_requested.emit(query)

    # ─── файлы ───────────────────────────────────────────────────────────

    def add_file(self, path: str, label: str = None):
        if path in self._file_paths:
            return
        self._file_paths.append(path)
        self.files_list.insert("end", f"📄 {label or os.path.basename(path)}")

    def set_files(self, files: list):
        self.clear_files()
        for path, label in files:
            self.add_file(path, label)

    def clear_files(self):
        self.files_list.delete(0, "end")
        self._file_paths = []

    def remove_file(self, path: str):
        if path in self._file_paths:
            idx = self._file_paths.index(path)
            self.files_list.delete(idx)
            self._file_paths.pop(idx)

    # nearest(event.y) требует реально размеченного (замапленного) окна,
    # чтобы вернуть корректный индекс — в безголовых средах без показа
    # окна оно не считается. Поэтому сама логика вынесена в отдельные
    # _emit_*_at_index(idx) методы, которые можно тестировать напрямую
    # индексом, не полагаясь на geometry-запрос Tk.

    def _on_file_click(self, event):
        self._emit_file_clicked(self.files_list.nearest(event.y))

    def _on_file_double_click(self, event):
        self._emit_file_open(self.files_list.nearest(event.y))

    def _on_file_right_click(self, event):
        idx = self.files_list.nearest(event.y)
        if not (0 <= idx < len(self._file_paths)):
            return
        path = self._file_paths[idx]
        menu = tkinter.Menu(self.files_list, tearoff=0)
        menu.add_command(label="Открыть",
                          command=lambda: self.file_open_requested.emit(path))
        menu.add_command(label="Закрыть (убрать объекты с карты)",
                          command=lambda: self.file_remove_requested.emit(path))
        menu.add_separator()
        menu.add_command(label="Удалить файл с диска...",
                          command=lambda: self.file_delete_requested.emit(path))
        menu.tk_popup(event.x_root, event.y_root)

    def _emit_file_clicked(self, idx: int):
        if 0 <= idx < len(self._file_paths):
            self.file_clicked.emit(self._file_paths[idx])

    def _emit_file_open(self, idx: int):
        if 0 <= idx < len(self._file_paths):
            self.file_open_requested.emit(self._file_paths[idx])
