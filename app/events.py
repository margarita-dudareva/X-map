"""Мини-замена pyqtSignal: список колбэков вместо сигналов Qt.

Не называть signal.py — совпало бы со стандартным модулем signal и
перекрыло бы его для любого кода в app/, который делает import signal.
"""


class Signal:
    def __init__(self):
        self._callbacks = []

    def connect(self, callback):
        self._callbacks.append(callback)

    def disconnect(self, callback):
        if callback in self._callbacks:
            self._callbacks.remove(callback)

    def emit(self, *args, **kwargs):
        for callback in list(self._callbacks):
            callback(*args, **kwargs)
