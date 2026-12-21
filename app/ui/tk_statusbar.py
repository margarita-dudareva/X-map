"""Строка состояния: label + автосброс через N мс (общая для главного окна
и редактора плана)."""
from tkinter import ttk


class StatusBar:
    """label.config(text=...) + автосброс через N мс — аналог
    QStatusBar.showMessage(text, timeout)."""

    def __init__(self, parent):
        self.frame = ttk.Frame(parent)
        self.label = ttk.Label(self.frame, text="Готово", anchor="w")
        self.label.pack(side="left", fill="x", expand=True, padx=6)
        self._after_id = None
        self._root = parent

    def show(self, text: str, timeout_ms: int = 4000):
        self.label.config(text=text)
        if self._after_id is not None:
            self._root.after_cancel(self._after_id)
            self._after_id = None
        if timeout_ms:
            self._after_id = self._root.after(timeout_ms, self._clear)

    def cancel(self):
        """Снимает отложенный сброс — вызывать при закрытии окна, иначе
        таймер сработает уже по уничтоженному виджету."""
        if self._after_id is not None:
            try:
                self._root.after_cancel(self._after_id)
            except Exception:  # noqa: BLE001 — окно уже могло быть уничтожено
                pass
            self._after_id = None

    def _clear(self):
        self.label.config(text="")
        self._after_id = None
