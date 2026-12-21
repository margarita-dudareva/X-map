"""История состояний для Ctrl+Z / Ctrl+Shift+Z в редакторе плана.

Хранит СНИМКИ состояния целиком, а не команды: правки приходят из разных
источников (инструменты, склейка зазоров, импорт, слои, атрибуты), и
единый механизм «откатить к предыдущему снимку» надёжнее, чем учить каждый
из них писать обратную операцию. Чистый класс без Tk.

Снимок кладут ПОСЛЕ изменения: текущее состояние — вершина стека, undo
возвращает предыдущий снимок.
"""
from __future__ import annotations


class StateHistory:
    def __init__(self, initial, limit: int = 50):
        self._limit = limit
        self._states = [initial]
        self._redo = []

    def reset(self, initial):
        self._states = [initial]
        self._redo = []

    @property
    def current(self):
        return self._states[-1]

    def commit(self, state) -> bool:
        """Запоминает новое состояние. False — ничего не изменилось
        (одинаковый снимок не засоряет историю)."""
        if state == self._states[-1]:
            return False
        self._states.append(state)
        if len(self._states) > self._limit + 1:
            self._states.pop(0)
        self._redo.clear()
        return True

    def can_undo(self) -> bool:
        return len(self._states) > 1

    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self):
        """Состояние, к которому надо вернуться, либо None."""
        if not self.can_undo():
            return None
        self._redo.append(self._states.pop())
        return self._states[-1]

    def redo(self):
        if not self._redo:
            return None
        state = self._redo.pop()
        self._states.append(state)
        return state
