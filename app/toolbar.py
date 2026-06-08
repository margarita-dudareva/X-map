"""Панель инструментов приложения."""

from qgis.PyQt.QtWidgets import QToolBar, QAction
from qgis.PyQt.QtCore import pyqtSignal, QObject


class AppToolbar(QObject):
    """Строит тулбар и управляет переключением инструментов."""

    tool_changed = pyqtSignal(str)  # имя инструмента

    def __init__(self, main_window):
        super().__init__(main_window)
        self.mw = main_window
        self._actions = {}
        self._checkable = []
        self.toolbar = self._build(main_window)

    def _build(self, mw) -> QToolBar:
        tb = QToolBar("Инструменты")
        tb.setMovable(False)
        mw.addToolBar(tb)

        defs = [
            ("pan",     "✋ Перемещение", "P",    True),
            ("zoom_in", "🔍+ Приблизить", "+",   True),
            ("zoom_out","🔍− Отдалить",   "-",   True),
            ("home",    "🏠 По умолчанию","Home", False),
            None,
            ("select",  "↖ Выбор",        "S",   True),
            ("point",   "📍 Точка",        "T",   True),
            ("line",    "〰 Линия",        "L",   True),
            ("polygon", "⬡ Полигон",      "G",   True),
            ("delete",  "🗑 Удалить",      "D",   True),
            ("edit_geom", "✏ Вершины",    "E",   True),
        ]

        for item in defs:
            if item is None:
                tb.addSeparator()
                continue
            name, label, shortcut, checkable = item
            act = QAction(label, mw)
            act.setShortcut(shortcut)
            act.setCheckable(checkable)
            act.triggered.connect(
                lambda checked, n=name: self._on_action(n))
            tb.addAction(act)
            self._actions[name] = act
            if checkable:
                self._checkable.append(name)

        self._actions["pan"].setChecked(True)
        return tb

    def _on_action(self, name: str):
        # Снимаем все чекбоксы
        for n in self._checkable:
            self._actions[n].setChecked(False)
        if name in self._checkable:
            self._actions[name].setChecked(True)
        self.tool_changed.emit(name)

    def get_action(self, name: str) -> QAction:
        return self._actions.get(name)