"""Левая панель — список объектов."""

from qgis.PyQt.QtWidgets import (
    QFrame, QVBoxLayout, QLabel, QListWidget, QListWidgetItem
)
from qgis.PyQt.QtCore import Qt, pyqtSignal


class LeftPanel(QFrame):
    """Панель со списком всех объектов проекта."""

    item_clicked = pyqtSignal(str)  # obj_id

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.StyledPanel)
        self.setMinimumWidth(180)
        self.setMaximumWidth(300)
        self.setStyleSheet("background:#faf9f6;")
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QLabel("  Объекты")
        header.setFixedHeight(34)
        header.setStyleSheet(
            "background:#f0efeb; font-weight:bold; font-size:13px;"
            "border-bottom:1px solid #ddd;")
        layout.addWidget(header)

        self.obj_list = QListWidget()
        self.obj_list.setStyleSheet("""
            QListWidget { border:none; font-size:12px; }
            QListWidget::item {
                padding:5px 8px; border-bottom:1px solid #eee; }
            QListWidget::item:selected {
                background:#E6F1FB; color:#0C447C; }
            QListWidget::item:hover { background:#f0efeb; }
        """)
        self.obj_list.itemClicked.connect(
            lambda item: self.item_clicked.emit(item.data(Qt.UserRole)))
        layout.addWidget(self.obj_list)

        self.count_label = QLabel("  0 объектов")
        self.count_label.setFixedHeight(24)
        self.count_label.setStyleSheet(
            "background:#f0efeb; font-size:11px; color:#888;"
            "border-top:1px solid #ddd;")
        layout.addWidget(self.count_label)

    def add_item(self, obj_id: str, geom_type: str, floor: int):
        """Добавляет объект в список."""
        icon = self._icon(geom_type)
        item = QListWidgetItem(f"{icon} {obj_id}  (эт. {floor})")
        item.setData(Qt.UserRole, obj_id)
        self.obj_list.addItem(item)
        self._update_count()

    def remove_item(self, obj_id: str):
        """Удаляет объект из списка."""
        for i in range(self.obj_list.count()):
            if self.obj_list.item(i).data(Qt.UserRole) == obj_id:
                self.obj_list.takeItem(i)
                break
        self._update_count()

    def update_item(self, obj_id: str, new_id: str,
                    geom_type: str, floor):
        """Обновляет подпись объекта в списке."""
        for i in range(self.obj_list.count()):
            item = self.obj_list.item(i)
            if item.data(Qt.UserRole) == obj_id:
                icon = self._icon(geom_type)
                item.setText(f"{icon} {new_id}  (эт. {floor})")
                item.setData(Qt.UserRole, new_id)
                break

    def select_item(self, obj_id: str):
        """Выделяет объект в списке."""
        for i in range(self.obj_list.count()):
            item = self.obj_list.item(i)
            if item.data(Qt.UserRole) == obj_id:
                self.obj_list.setCurrentItem(item)
                break

    def clear(self):
        self.obj_list.clear()
        self._update_count()

    def _update_count(self):
        n = self.obj_list.count()
        self.count_label.setText(f"  {n} объектов")

    @staticmethod
    def _icon(geom_type: str) -> str:
        return {"Point": "📍", "Line": "〰", "Polygon": "⬡"}.get(
            geom_type, "•")