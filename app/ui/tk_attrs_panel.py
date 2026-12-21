"""Панель атрибутов выбранного объекта — ttk.Entry/Spinbox вместо
QLineEdit/QDoubleSpinBox (замена attrs_panel.py)."""
import tkinter
from tkinter import ttk

from core.events import Signal

SPINNER_FIELDS = {"stroke_width", "width", "floor"}
INT_SPINNER_FIELDS = {"floor"}
# from/to у Relation (3.2.5) заполняются кликами RelationTool, а не руками
# — руками менять нельзя: geometry уже снята с исходных точек в момент
# создания и от правки этих полей не перестроится (см. create_relation).
READONLY_FIELDS = {"from", "to"}
BOOL_FIELDS = {"bidirectional"}
# Типы, которые умеет объединять ObjectManager.merge() — Point (нет формы)
# и Relation (снимок координат точек) объединять нельзя.
MERGEABLE_TYPES = {"Line", "Polygon"}

# Внутренние ключи (совпадают с GeoJSON properties и SCHEMAS в
# feature_store.py — их менять нельзя) остаются английскими, на русский
# переводится только то, что видит пользователь: подписи полей и бейдж
# типа объекта. Неизвестное поле показывается как есть (на случай нового
# поля, для которого перевод ещё не добавили).
FIELD_LABELS = {
    "id": "ID",
    "floor": "Этаж",
    "name": "Название",
    "type": "Тип",
    "color": "Цвет",
    "layer": "Слой",
    "width": "Ширина",
    "stroke_width": "Толщина линии",
    "area": "Площадь",
    "from": "Откуда",
    "to": "Куда",
    "bidirectional": "Двунаправленная",
}

TYPE_LABELS = {
    "Point": "Точка",
    "Line": "Линия",
    "Polygon": "Полигон",
    "Relation": "Связь",
    "Image": "Изображение",
}


class AttrsPanel:
    def __init__(self, parent):
        self.frame = ttk.Frame(parent)
        self.attrs_saved = Signal()  # obj_id, attrs
        self.delete_requested = Signal()  # obj_id
        self.multi_attrs_saved = Signal()  # [(obj_id, geom_type), ...], attrs
        self.multi_delete_requested = Signal()  # [(obj_id, geom_type), ...]
        self.merge_requested = Signal()  # [(obj_id, geom_type), ...]
        self.duplicate_requested = Signal()  # [(obj_id, geom_type), ...]

        self._obj_id = None
        self._geom_type = None  # geom_type для _obj_id (одиночный режим)
        self._obj_ids = []     # непусто, когда загружено несколько объектов сразу
        self._geom_types = []  # geom_type для каждого из _obj_ids, тот же порядок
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
        self.btn_save.pack(fill="x", padx=6, pady=(6, 0))
        self.btn_duplicate = ttk.Button(self.frame, text="🗐 Дублировать",
                                         command=self._on_duplicate, state="disabled")
        self.btn_duplicate.pack(fill="x", padx=6, pady=(6, 0))
        self.btn_merge = ttk.Button(self.frame, text="🔗 Объединить",
                                     command=self._on_merge, state="disabled")
        self.btn_merge.pack(fill="x", padx=6, pady=(6, 0))
        self.btn_delete = ttk.Button(self.frame, text="🗑 Удалить",
                                      command=self._on_delete, state="disabled")
        self.btn_delete.pack(fill="x", padx=6, pady=6)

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
        self.btn_duplicate.config(state="disabled")
        self.btn_merge.config(state="disabled")
        self.btn_delete.config(state="disabled")
        self.type_badge.config(text="")

    def clear(self):
        """Сбрасывает панель в пустое состояние — например, когда
        выбранный объект удалили."""
        self._obj_id = None
        self._geom_type = None
        self._obj_ids = []
        self._geom_types = []
        self._show_placeholder()

    def load_object(self, obj_id: str, geom_type: str, attrs: dict):
        self._obj_id = obj_id
        self._geom_type = geom_type
        self._obj_ids = []
        self._geom_types = []
        self._clear_fields()
        self.header.config(text=f"Атрибуты — {obj_id}")
        self.type_badge.config(text=TYPE_LABELS.get(geom_type, geom_type))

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
        self.btn_duplicate.config(state="normal")
        self.btn_merge.config(state="disabled")  # объединять можно только несколько сразу
        self.btn_delete.config(state="normal")

    def load_multi(self, items: list):
        """items: [(obj_id, geom_type, attrs), ...] — несколько выделенных
        объектов сразу (MultiSelectTool). Показываются только поля, общие
        для ВСЕХ объектов; если значение поля различается между ними —
        поле показывается пустым ("смешанное", как в большинстве
        редакторов), а при сохранении введённое значение применяется ко
        всем выделенным сразу. "id" не показывается — переименовать
        несколько объектов в один id нельзя."""
        if not items:
            self.clear()
            return
        self._obj_id = None
        self._obj_ids = [obj_id for obj_id, _, _ in items]
        self._geom_types = [geom_type for _, geom_type, _ in items]
        self._clear_fields()
        self.header.config(text=f"Атрибуты — {len(items)} объектов")

        distinct_types = set(self._geom_types)
        if len(distinct_types) == 1:
            self.type_badge.config(text=TYPE_LABELS.get(
                self._geom_types[0], self._geom_types[0]))
        else:
            self.type_badge.config(text=f"{len(distinct_types)} типов")

        common_fields = set(items[0][2].keys())
        for _, _, attrs in items[1:]:
            common_fields &= set(attrs.keys())
        common_fields.discard("id")

        # Порядок — как в первом объекте (множество порядок не хранит)
        ordered_fields = [f for f in items[0][2].keys() if f in common_fields]
        for field in ordered_fields:
            values = {attrs.get(field) for _, _, attrs in items}
            value = next(iter(values)) if len(values) == 1 else ""
            self._add_row(field, value)

        mergeable = (len(items) >= 2 and len(distinct_types) == 1
                     and self._geom_types[0] in MERGEABLE_TYPES)
        self.btn_merge.config(state="normal" if mergeable else "disabled")

        self.btn_save.config(state="normal")
        self.btn_duplicate.config(state="normal")
        self.btn_delete.config(state="normal")

    def _add_row(self, field: str, value):
        row = ttk.Frame(self.fields_frame)
        row.pack(fill="x", pady=2)
        ttk.Label(row, text=FIELD_LABELS.get(field, field), width=14).pack(side="left")

        if field in BOOL_FIELDS:
            var = tkinter.BooleanVar(value=bool(value))
            editor = ttk.Checkbutton(row, variable=var)
        elif field in INT_SPINNER_FIELDS:
            var = tkinter.IntVar(value=_safe_int(value))
            editor = ttk.Spinbox(row, from_=0, to=999, increment=1,
                                  textvariable=var, width=10)
        elif field in SPINNER_FIELDS:
            var = tkinter.DoubleVar(value=_safe_float(value))
            editor = ttk.Spinbox(row, from_=0, to=999, increment=0.5,
                                  textvariable=var, width=10)
        else:
            var = tkinter.StringVar(value="" if value is None else str(value))
            state = "readonly" if field in READONLY_FIELDS else "normal"
            editor = ttk.Entry(row, textvariable=var, state=state)

        editor.pack(side="left", fill="x", expand=True)
        self._editors[field] = var

    def _on_save(self):
        if self._obj_ids:
            attrs = {field: var.get() for field, var in self._editors.items()}
            self.multi_attrs_saved.emit(
                list(zip(self._obj_ids, self._geom_types)), attrs)
            return
        if not self._obj_id:
            return
        attrs = {field: var.get() for field, var in self._editors.items()}
        self.attrs_saved.emit(self._obj_id, attrs)

    def _on_delete(self):
        if self._obj_ids:
            self.multi_delete_requested.emit(
                list(zip(self._obj_ids, self._geom_types)))
            return
        if not self._obj_id:
            return
        self.delete_requested.emit(self._obj_id)

    def _on_merge(self):
        if len(self._obj_ids) < 2:
            return
        self.merge_requested.emit(list(zip(self._obj_ids, self._geom_types)))

    def _on_duplicate(self):
        if self._obj_ids:
            self.duplicate_requested.emit(list(zip(self._obj_ids, self._geom_types)))
            return
        if not self._obj_id:
            return
        self.duplicate_requested.emit([(self._obj_id, self._geom_type)])


def _safe_float(value) -> float:
    try:
        return float(value) if value not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _safe_int(value) -> int:
    try:
        return int(float(value)) if value not in (None, "") else 1
    except (TypeError, ValueError):
        return 1
