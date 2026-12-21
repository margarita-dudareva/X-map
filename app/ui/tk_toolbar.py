"""Тулбар инструментов — ttk.Checkbutton(style="Toolbutton") вместо
QToolBar/QAction.setCheckable (замена toolbar.py)."""
import tkinter
from tkinter import ttk

from core.events import Signal

ROW_BREAK = "ROW_BREAK"  # начать новую строку тулбара — всё не влезает в одну

TOOL_DEFS = [
    ("pan",      "✋ Перемещение"),
    ("zoom_in",  "🔍+ Приблизить"),
    ("zoom_out", "🔍− Отдалить"),
    ("home",     "🏠 По умолчанию"),
    None,
    ("select",   "↖ Выбор"),
    ("multiselect", "⬚ Мультивыбор"),
    ("point",    "📍 Точка"),
    ("line",     "〰 Линия"),
    ("polygon",  "⬡ Полигон"),
    ROW_BREAK,
    ("circle",   "⭕ Круг"),
    ("oval",     "🥚 Овал"),
    ("square",   "⬜ Квадрат"),
    ("relation", "➜ Связь"),
    None,
    ("delete",   "🗑 Удалить"),
    ("edit_geom", "✏ Вершины"),
    ("move",     "✥ Двигать"),
    ("transform", "⤢ Масштаб/поворот"),
]
# Оверлея на тулбаре больше нет: изображение накладывается через
# "Файл -> Наложить изображение...", а редактируется (передвинуть/
# повернуть/масштабировать) кликом по нему в списке объектов слева —
# см. tk_app.MainWindow._select_overlay().

# "home" — разовое действие (аналог zoom_home), не переключаемый режим
NON_CHECKABLE = {"home"}


class Toolbar:
    def __init__(self, parent, tool_defs=None):
        self.frame = ttk.Frame(parent)
        self.tool_changed = Signal()  # имя инструмента
        self._vars = {}
        self._tool_defs = TOOL_DEFS if tool_defs is None else tool_defs
        self._first_row = None
        self._build_ui()

    def add_action_button(self, text: str, command):
        """Обычная (не переключаемая) кнопка справа в первой строке —
        например, «Редактор плана», открывающая отдельное окно."""
        btn = ttk.Button(self._first_row, text=text, command=command)
        btn.pack(side="right", padx=4, pady=2)
        return btn

    def _build_ui(self):
        row = self._first_row = self._new_row()
        for item in self._tool_defs:
            if item == ROW_BREAK:
                row = self._new_row()
                continue
            if item is None:
                ttk.Separator(row, orient="vertical").pack(
                    side="left", fill="y", padx=4, pady=2)
                continue
            name, label = item
            if name in NON_CHECKABLE:
                btn = ttk.Button(row, text=label,
                                  command=lambda n=name: self.tool_changed.emit(n))
            else:
                var = tkinter.BooleanVar(value=False)
                btn = ttk.Checkbutton(
                    row, text=label, style="Toolbutton",
                    variable=var, command=lambda n=name: self.activate(n))
                self._vars[name] = var
            btn.pack(side="left", padx=1, pady=2)

        self.activate("pan")

    def _new_row(self):
        row = ttk.Frame(self.frame)
        row.pack(side="top", fill="x")
        return row

    def activate(self, name: str):
        """Делает инструмент активным (снимает чекбоксы остальных) и
        эмитит tool_changed — вызывается и кликом по кнопке, и
        программно (например, возврат на "pan" после сохранения оверлея)."""
        for n, var in self._vars.items():
            var.set(n == name)
        self.tool_changed.emit(name)
