"""Панель атрибутов выбранного объекта — ttk.Entry/Spinbox вместо
QLineEdit/QDoubleSpinBox (замена attrs_panel.py)."""
import tkinter
from tkinter import ttk

from core.events import Signal

SPINNER_FIELDS = {"stroke_width", "width", "floor"}


class AttrsPanel:
    def __init__(self, parent):
        self.frame = ttk.Frame(parent)
        self.attrs_saved = Signal()  # obj_id, attrs

        self._obj_id = None
        self._editors = {}
        self._build_ui()

    def _build_ui(self):
        self.header = ttk.Label(self.frame, text="Атрибуты", font=("", 10, "bold"))
        self.header.pack(fill="x", padx=6, pady=(6, 0))
        self.type_badge = ttk.Label(self.frame, text="", foreground="#185FA5")
        self.type_badge.pack(fill="x", padx=6)

        self.fields_frame = ttk.Frame(self.frame)
        self.fields_frame.pack(fill="both", expand=True, padx=6, pady=6)

        self.btn_save = ttk.Button(self.frame, text="💾 Сохранить",
                                    command=self._on_save, state="disabled")
        self.btn_save.pack(fill="x", padx=6, pady=6)

        self._show_placeholder()

    def _clear_fields(self):
        for child in self.fields_frame.winfo_children():
            child.destroy()
        self._editors = {}

    def _show_placeholder(self):
        self._clear_fields()
        ttk.Label(self.fields_frame, text="Выберите объект\nна карте или в списке",
                  justify="center", foreground="#aaa").pack(pady=20)
        self.btn_save.config(state="disabled")
        self.type_badge.config(text="")

    def clear(self):
        """Сбрасывает панель в пустое состояние — например, когда
        выбранный объект удалили."""
        self._obj_id = None
        self._show_placeholder()

    def load_object(self, obj_id: str, geom_type: str, attrs: dict):
        self._obj_id = obj_id
        self._clear_fields()
        self.header.config(text=f"Атрибуты — {obj_id}")
        self.type_badge.config(text=geom_type)

        # Показываем "id"/"floor" только если они реально есть в attrs —
        # у обычных объектов есть оба, у оверлея (name+floor, без id)
        # не должно появляться лишнее пустое поле "id".
        system_fields = [f for f in ("id", "floor") if f in attrs]
        for field in system_fields:
            self._add_row(field, attrs.get(field, ""))

        user_fields = [f for f in attrs if f not in system_fields]
        for field in user_fields:
            self._add_row(field, attrs.get(field, ""))

        self.btn_save.config(state="normal")

    def _add_row(self, field: str, value):
        row = ttk.Frame(self.fields_frame)
        row.pack(fill="x", pady=2)
        ttk.Label(row, text=field, width=14).pack(side="left")

        if field in SPINNER_FIELDS:
            var = tkinter.DoubleVar(value=_safe_float(value))
            editor = ttk.Spinbox(row, from_=0, to=999, increment=0.5,
                                  textvariable=var, width=10)
        else:
            var = tkinter.StringVar(value="" if value is None else str(value))
            editor = ttk.Entry(row, textvariable=var)

        editor.pack(side="left", fill="x", expand=True)
        self._editors[field] = var

    def _on_save(self):
        if not self._obj_id:
            return
        attrs = {field: var.get() for field, var in self._editors.items()}
        self.attrs_saved.emit(self._obj_id, attrs)


def _safe_float(value) -> float:
    try:
        return float(value) if value not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0
