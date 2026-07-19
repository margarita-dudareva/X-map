"""Левая панель — список объектов, сгруппированных по этажам."""

from qgis.PyQt.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel,
    QListWidget, QListWidgetItem, QPushButton,
    QScrollArea, QWidget
)
from qgis.PyQt.QtCore import Qt, pyqtSignal


class FloorGroup(QWidget):
    """Группа объектов одного этажа с заголовком и кнопкой видимости."""

    visibility_changed = pyqtSignal(int, bool)  # floor, visible
    item_clicked = pyqtSignal(str)               # obj_id

    def __init__(self, floor: int, parent=None):
        super().__init__(parent)
        self.floor   = floor
        self._visible = True
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Заголовок этажа
        header = QWidget()
        header.setFixedHeight(28)
        header.setStyleSheet(
            "background:#e8e7e3; border-bottom:1px solid #ddd;")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(8, 0, 4, 0)

        self.toggle_btn = QPushButton("▼")
        self.toggle_btn.setFixedSize(18, 18)
        self.toggle_btn.setStyleSheet(
            "QPushButton { border:none; background:transparent;"
            "font-size:10px; color:#666; }"
            "QPushButton:hover { color:#000; }")
        self.toggle_btn.clicked.connect(self._toggle_collapse)

        floor_label = QLabel(f"Этаж {self.floor}")
        floor_label.setStyleSheet(
            "font-size:12px; font-weight:bold; color:#444;")

        self.eye_btn = QPushButton("👁")
        self.eye_btn.setFixedSize(22, 22)
        self.eye_btn.setStyleSheet(
            "QPushButton { border:none; background:transparent;"
            "font-size:13px; }"
            "QPushButton:hover { background:#ddd; border-radius:3px; }")
        self.eye_btn.clicked.connect(self._toggle_visibility)

        h_layout.addWidget(self.toggle_btn)
        h_layout.addWidget(floor_label)
        h_layout.addStretch()
        h_layout.addWidget(self.eye_btn)
        layout.addWidget(header)

        # Список объектов этажа
        self.obj_list = QListWidget()
        self.obj_list.setStyleSheet("""
            QListWidget { border:none; font-size:12px;
                background:#faf9f6; color:#333; }
            QListWidget::item {
                padding:4px 8px 4px 20px;
                border-bottom:1px solid #eee; }
            QListWidget::item:selected {
                background:#E6F1FB; color:#0C447C; }
            QListWidget::item:hover { background:#f0efeb; }
        """)
        self.obj_list.itemClicked.connect(
            lambda item: self.item_clicked.emit(item.data(Qt.ItemDataRole.UserRole)))
        layout.addWidget(self.obj_list)

    def add_item(self, obj_id: str, geom_type: str):
        icon = {"Point": "📍", "Line": "〰", "Polygon": "⬡"}.get(
            geom_type, "•")
        item = QListWidgetItem(f"{icon} {obj_id}")
        item.setData(Qt.ItemDataRole.UserRole, obj_id)
        self.obj_list.addItem(item)

    def remove_item(self, obj_id: str):
        for i in range(self.obj_list.count()):
            if self.obj_list.item(i).data(Qt.ItemDataRole.UserRole) == obj_id:
                self.obj_list.takeItem(i)
                return

    def update_item(self, obj_id: str, new_id: str, geom_type: str):
        icon = {"Point": "📍", "Line": "〰", "Polygon": "⬡"}.get(
            geom_type, "•")
        for i in range(self.obj_list.count()):
            item = self.obj_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == obj_id:
                item.setText(f"{icon} {new_id}")
                item.setData(Qt.ItemDataRole.UserRole, new_id)
                return

    def select_item(self, obj_id: str):
        for i in range(self.obj_list.count()):
            item = self.obj_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == obj_id:
                self.obj_list.setCurrentItem(item)
                return

    def count(self) -> int:
        return self.obj_list.count()

    def _toggle_collapse(self):
        collapsed = self.obj_list.isHidden()
        self.obj_list.setVisible(collapsed)
        self.toggle_btn.setText("▼" if collapsed else "▶")

    def _toggle_visibility(self):
        self._visible = not self._visible
        self.eye_btn.setText("👁" if self._visible else "🚫")
        self.setStyleSheet(
            "" if self._visible else "opacity: 0.5;")
        self.visibility_changed.emit(self.floor, self._visible)


class LeftPanel(QFrame):
    """Панель со списком объектов, сгруппированных по этажам."""

    item_clicked        = pyqtSignal(str)        # obj_id
    floor_visibility    = pyqtSignal(int, bool)  # floor, visible

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setMinimumWidth(200)
        self.setMaximumWidth(300)
        # color задаём явно: в тёмной теме macOS системный цвет текста
        # белый и сливается со светлым фоном панели
        self.setStyleSheet("background:#faf9f6; color:#333;")
        self._groups = {}  # floor -> FloorGroup
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        # Заголовок
        header_widget = QWidget()
        header_widget.setFixedHeight(34)
        header_widget.setStyleSheet(
            "background:#f0efeb; border-bottom:1px solid #ddd;")
        h_layout = QHBoxLayout(header_widget)
        h_layout.setContentsMargins(8, 0, 8, 0)

        title = QLabel("Объекты")
        title.setStyleSheet("font-weight:bold; font-size:13px; color:#333;")

        # Кнопки показать/скрыть все
        self.btn_show_all = QPushButton("Все 👁")
        self.btn_show_all.setFixedHeight(22)
        self.btn_show_all.setStyleSheet(
            "QPushButton { border:1px solid #ccc; border-radius:3px;"
            "background:#fff; color:#333; font-size:11px; padding:0 6px; }"
            "QPushButton:hover { background:#e8e7e3; }")
        self.btn_show_all.clicked.connect(self._show_all)

        h_layout.addWidget(title)
        h_layout.addStretch()
        h_layout.addWidget(self.btn_show_all)
        layout.addWidget(header_widget)

        # Скролл с группами
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background:#faf9f6;")

        self.groups_widget = QWidget()
        self.groups_layout = QVBoxLayout(self.groups_widget)
        self.groups_layout.setContentsMargins(0, 0, 0, 0)
        self.groups_layout.setSpacing(0)
        self.groups_layout.addStretch()

        scroll.setWidget(self.groups_widget)
        layout.addWidget(scroll)

        # Счётчик внизу
        self.count_label = QLabel("  0 объектов")
        self.count_label.setFixedHeight(24)
        self.count_label.setStyleSheet(
            "background:#f0efeb; font-size:11px; color:#888;"
            "border-top:1px solid #ddd;")
        layout.addWidget(self.count_label)

    def _get_or_create_group(self, floor: int) -> FloorGroup:
        if floor not in self._groups:
            group = FloorGroup(floor)
            group.item_clicked.connect(self.item_clicked)
            group.visibility_changed.connect(self.floor_visibility)
            # Вставляем перед stretch, отсортировано по этажу
            idx = self.groups_layout.count() - 1
            # Найти правильную позицию по порядку этажей
            insert_pos = 0
            for i in range(self.groups_layout.count() - 1):
                item = self.groups_layout.itemAt(i)
                if item and item.widget():
                    w = item.widget()
                    if isinstance(w, FloorGroup) and w.floor < floor:
                        insert_pos = i + 1
            self.groups_layout.insertWidget(insert_pos, group)
            self._groups[floor] = group
        return self._groups[floor]

    def add_item(self, obj_id: str, geom_type: str, floor: int):
        group = self._get_or_create_group(floor)
        group.add_item(obj_id, geom_type)
        self._update_count()

    def remove_item(self, obj_id: str):
        for group in self._groups.values():
            group.remove_item(obj_id)
        self._update_count()

    def update_item(self, obj_id: str, new_id: str,
                    geom_type: str, floor):
        for group in self._groups.values():
            group.update_item(obj_id, new_id, geom_type)

    def select_item(self, obj_id: str):
        for group in self._groups.values():
            group.select_item(obj_id)

    def clear(self):
        for group in list(self._groups.values()):
            self.groups_layout.removeWidget(group)
            group.deleteLater()
        self._groups.clear()
        self._update_count()

    def _show_all(self):
        for floor, group in self._groups.items():
            group._visible = True
            group.eye_btn.setText("👁")
            group.setStyleSheet("")
            self.floor_visibility.emit(floor, True)

    def _update_count(self):
        total = sum(g.count() for g in self._groups.values())
        self.count_label.setText(f"  {total} объектов")