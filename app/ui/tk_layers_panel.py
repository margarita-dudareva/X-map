"""Панель слоёв редактора плана: видимость, замок, активный слой.

Панель ничего не знает про store — только рисует переданное состояние и
сообщает о действиях пользователя сигналами; решает и меняет данные окно
редактора (tk_plan_editor.py).
"""
import tkinter
from tkinter import ttk

from core.events import Signal


class LayersPanel:
    def __init__(self, parent):
        self.frame = ttk.Frame(parent)
        self.layer_toggled = Signal()    # имя, "visible"|"locked", bool
        self.active_changed = Signal()   # имя
        self.add_requested = Signal()
        self.rename_requested = Signal()  # имя активного слоя
        self.delete_requested = Signal()  # имя активного слоя
        self._active = None
        self._active_var = tkinter.StringVar()
        self._vars = []  # держим ссылки: Tk не хранит Python-переменные

        ttk.Label(self.frame, text="Слои", font=("Arial", 11, "bold")
                  ).pack(anchor="w", padx=6, pady=(6, 0))
        ttk.Label(self.frame, justify="left", foreground="#666666",
                  text="👁 видимость · 🔒 блокировка\n● слой для новых объектов",
                  ).pack(anchor="w", padx=6, pady=(0, 4))

        self.rows = ttk.Frame(self.frame)
        self.rows.pack(fill="x", padx=4)

        buttons = ttk.Frame(self.frame)
        buttons.pack(fill="x", padx=4, pady=6)
        ttk.Button(buttons, text="+ Слой", width=7,
                   command=self.add_requested.emit).pack(side="left", padx=1)
        ttk.Button(buttons, text="Имя…", width=6,
                   command=lambda: self._emit_active(self.rename_requested)
                   ).pack(side="left", padx=1)
        ttk.Button(buttons, text="Удалить", width=9,
                   command=lambda: self._emit_active(self.delete_requested)
                   ).pack(side="left", padx=1)

    def _emit_active(self, signal):
        if self._active is not None:
            signal.emit(self._active)

    def refresh(self, layers: dict, counts: dict, active: str):
        """layers — {имя: {"visible", "locked"}} в порядке показа."""
        for child in self.rows.winfo_children():
            child.destroy()
        self._vars = []
        self._active = active
        self._active_var.set(active)

        header = ttk.Frame(self.rows)
        header.pack(fill="x")
        ttk.Label(header, text="👁", width=3).pack(side="left")
        ttk.Label(header, text="🔒", width=3).pack(side="left")

        for name, flags in layers.items():
            row = ttk.Frame(self.rows)
            row.pack(fill="x", pady=1)
            for key, text_value in (("visible", flags["visible"]),
                                    ("locked", flags["locked"])):
                var = tkinter.BooleanVar(value=text_value)
                self._vars.append(var)
                ttk.Checkbutton(
                    row, variable=var, width=1,
                    command=lambda n=name, k=key, v=var:
                        self.layer_toggled.emit(n, k, v.get())
                ).pack(side="left", padx=(2, 8))
            ttk.Radiobutton(
                row, text=f"{name} ({counts.get(name, 0)})",
                variable=self._active_var, value=name,
                command=lambda n=name: self.active_changed.emit(n)
            ).pack(side="left", fill="x", expand=True)
