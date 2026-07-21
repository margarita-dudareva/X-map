"""Тулбар инструментов — ttk.Checkbutton(style="Toolbutton") вместо
QToolBar/QAction.setCheckable (замена toolbar.py)."""
import tkinter
from tkinter import ttk

from core.events import Signal

TOOL_DEFS = [
    ("pan",      "✋ Перемещение"),
    ("zoom_in",  "🔍+ Приблизить"),
    ("zoom_out", "🔍− Отдалить"),
    ("home",     "🏠 По умолчанию"),
    None,
    ("select",   "↖ Выбор"),
    ("point",    "📍 Точка"),
    ("line",     "〰 Линия"),
    ("polygon",  "⬡ Полигон"),
    ("delete",   "🗑 Удалить"),
    ("edit_geom", "✏ Вершины"),
]
# Оверлея на тулбаре больше нет: изображение накладывается через
# "Файл -> Наложить изображение...", а редактируется (передвинуть/
# повернуть/масштабировать) кликом по нему в списке объектов слева —
# см. tk_app.MainWindow._select_overlay().

# "home" — разовое действие (аналог zoom_home), не переключаемый режим
NON_CHECKABLE = {"home"}


class Toolbar:
    def __init__(self, parent):
        self.frame = ttk.Frame(parent)
        self.tool_changed = Signal()  # имя инструмента
        self._vars = {}
        self._build_ui()

    def _build_ui(self):
        for item in TOOL_DEFS:
            if item is None:
                ttk.Separator(self.frame, orient="vertical").pack(
                    side="left", fill="y", padx=4, pady=2)
                continue
            name, label = item
            if name in NON_CHECKABLE:
                btn = ttk.Button(self.frame, text=label,
                                  command=lambda n=name: self.tool_changed.emit(n))
            else:
                var = tkinter.BooleanVar(value=False)
                btn = ttk.Checkbutton(
                    self.frame, text=label, style="Toolbutton",
                    variable=var, command=lambda n=name: self.activate(n))
                self._vars[name] = var
            btn.pack(side="left", padx=1, pady=2)

        self.activate("pan")

    def activate(self, name: str):
        """Делает инструмент активным (снимает чекбоксы остальных) и
        эмитит tool_changed — вызывается и кликом по кнопке, и
        программно (например, возврат на "pan" после сохранения оверлея)."""
        for n, var in self._vars.items():
            var.set(n == name)
        self.tool_changed.emit(name)
