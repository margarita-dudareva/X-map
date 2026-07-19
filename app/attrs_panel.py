from qgis.PyQt.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QFrame,
    QPushButton, QScrollArea, QDoubleSpinBox
)
from qgis.PyQt.QtCore import Qt, pyqtSignal


class AttrsPanel(QWidget):
    attrs_saved = pyqtSignal(str, dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._obj_id = None
        self._fields = []
        self._editors = {}
        self._build_ui()

    def _build_ui(self):
        self.setMinimumWidth(200)
        self.setMaximumWidth(320)
        # color задаём явно: в тёмной теме macOS системный цвет текста
        # белый и сливается со светлым фоном панели
        self.setStyleSheet("background:#faf9f6; color:#333;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QLabel("  Атрибуты")
        self.header.setFixedHeight(34)
        self.header.setStyleSheet(
            "background:#f0efeb; font-weight:bold; font-size:13px;"
            "color:#333; border-bottom:1px solid #ddd;")
        layout.addWidget(self.header)

        self.type_badge = QLabel("")
        self.type_badge.setFixedHeight(24)
        self.type_badge.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.type_badge.setStyleSheet(
            "background:#E6F1FB; color:#185FA5; font-size:11px;"
            "padding-right:8px; border-bottom:1px solid #ddd;")
        layout.addWidget(self.type_badge)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background:#faf9f6;")

        self.fields_widget = QWidget()
        self.fields_layout = QVBoxLayout(self.fields_widget)
        self.fields_layout.setContentsMargins(0, 0, 0, 0)
        self.fields_layout.setSpacing(0)
        self.fields_layout.addStretch()

        scroll.setWidget(self.fields_widget)
        layout.addWidget(scroll)

        self.btn_save = QPushButton("💾 Сохранить")
        self.btn_save.setFixedHeight(34)
        self.btn_save.setEnabled(False)
        self.btn_save.setStyleSheet("""
            QPushButton {
                background:#185FA5; color:white;
                border:none; font-size:12px;
            }
            QPushButton:hover { background:#1570C0; }
            QPushButton:disabled { background:#ccc; color:#999; }
        """)
        self.btn_save.clicked.connect(self._on_save)
        layout.addWidget(self.btn_save)

        self._show_placeholder()

    def _show_placeholder(self):
        self._clear_fields()
        lbl = QLabel("Выберите объект\nна карте или в списке")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("color:#aaa; font-size:12px; padding:20px;")
        self.fields_layout.insertWidget(0, lbl)
        self.btn_save.setEnabled(False)
        self.type_badge.setText("")

    def _clear_fields(self):
        self._editors = {}
        while self.fields_layout.count() > 1:
            item = self.fields_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    # Поля с колёсиком для числовых значений
    SPINNER_FIELDS = {"stroke_width", "width", "floor"}

    def load_object(self, obj_id: str, geom_type: str, attrs: dict):
        self._obj_id = obj_id
        self._clear_fields()

        self.header.setText(f"  Атрибуты  —  {obj_id}")
        self.type_badge.setText(f"{geom_type}  ")

        self._add_section("Системные")
        system_fields = ["id", "floor"]
        for field in system_fields:
            val = attrs.get(field, "")
            if field in self.SPINNER_FIELDS:
                self._add_spinner_row(field, val, min_val=0, max_val=99)
            else:
                self._add_field_row(field, str(val) if val is not None else "")

        user_fields = [f for f in attrs if f not in system_fields]
        if user_fields:
            self._add_section("Пользовательские")
            for field in user_fields:
                val = attrs.get(field, "")
                if field in self.SPINNER_FIELDS:
                    self._add_spinner_row(
                        field, val, min_val=0.0, max_val=50.0, step=0.5)
                else:
                    self._add_field_row(
                        field, str(val) if val is not None else "")

        self.btn_save.setEnabled(True)

    def _add_section(self, title: str):
        lbl = QLabel(f"  {title.upper()}")
        lbl.setFixedHeight(24)
        lbl.setStyleSheet(
            "font-size:10px; font-weight:bold; color:#999;"
            "background:#f5f4f0; border-bottom:1px solid #eee;"
            "border-top:1px solid #eee;")
        self.fields_layout.insertWidget(
            self.fields_layout.count() - 1, lbl)

    def _add_field_row(self, field: str, value: str, readonly: bool = False):
        row = QWidget()
        row.setFixedHeight(42)
        row.setStyleSheet("border-bottom:1px solid #eee;")
        row_layout = QVBoxLayout(row)
        row_layout.setContentsMargins(8, 4, 8, 4)
        row_layout.setSpacing(1)

        key_lbl = QLabel(field)
        key_lbl.setStyleSheet("font-size:10px; color:#999;")

        editor = QLineEdit(value)
        editor.setReadOnly(readonly)
        editor.setStyleSheet(f"""
            QLineEdit {{
                border:none; background:transparent;
                font-size:12px;
                color:{'#555' if readonly else '#0C447C'};
                padding:0;
            }}
            QLineEdit:focus {{ border-bottom:1px solid #185FA5; }}
        """)

        row_layout.addWidget(key_lbl)
        row_layout.addWidget(editor)
        self.fields_layout.insertWidget(
            self.fields_layout.count() - 1, row)
        self._editors[field] = editor

    def _add_spinner_row(self, field: str, value,
                          min_val=0.0, max_val=100.0, step=1.0):
        row = QWidget()
        row.setFixedHeight(42)
        row.setStyleSheet("border-bottom:1px solid #eee;")
        row_layout = QVBoxLayout(row)
        row_layout.setContentsMargins(8, 4, 8, 4)
        row_layout.setSpacing(1)

        key_lbl = QLabel(field)
        key_lbl.setStyleSheet("font-size:10px; color:#999;")

        spinner = QDoubleSpinBox()
        spinner.setMinimum(min_val)
        spinner.setMaximum(max_val)
        spinner.setSingleStep(step)
        spinner.setDecimals(1)
        spinner.setStyleSheet("""
            QDoubleSpinBox {
                border:none; background:transparent;
                font-size:12px; color:#0C447C; padding:0;
            }
            QDoubleSpinBox:focus {
                border-bottom:1px solid #185FA5;
            }
        """)

        try:
            spinner.setValue(float(value) if value else 0.0)
        except (ValueError, TypeError):
            spinner.setValue(0.0)

        spinner.valueChanged.connect(self._on_save)
        row_layout.addWidget(key_lbl)
        row_layout.addWidget(spinner)
        self.fields_layout.insertWidget(
            self.fields_layout.count() - 1, row)
        self._editors[field] = spinner

    def _on_save(self):
        if not self._obj_id:
            return
        attrs = {}
        for field, editor in self._editors.items():
            if isinstance(editor, QDoubleSpinBox):
                attrs[field] = editor.value()
            else:
                attrs[field] = editor.text()
        self.attrs_saved.emit(self._obj_id, attrs)