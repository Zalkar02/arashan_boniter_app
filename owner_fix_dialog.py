"""Окно после синхронизации: хозяина этих овец нет на сервере, выберите нового."""
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QComboBox,
    QCompleter,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from db.models import User
from services.owner_fix_service import missing_owner_rows, reassign_owner_links
from services.sheep_lookup_service import get_all_owners


def _owner_label(owner):
    label = owner.name or f"ID {owner.id}"
    if owner.phone:
        label += f" ({owner.phone})"
    return label


class OwnerFixDialog(QDialog):
    def __init__(self, session, link_ids, parent=None):
        super().__init__(parent)
        self.session = session
        self.saved_count = 0
        self.rows = missing_owner_rows(session, link_ids)
        self.setWindowTitle("Выберите хозяина")
        self.resize(1000, 420)

        layout = QVBoxLayout(self)
        info = QLabel(
            "Сервер не принял этих овец: их хозяина на сервере больше нет "
            "(обычно это удалённый дубль). Выберите нового хозяина, "
            "и данные отправятся заново."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        self.table = QTableWidget(len(self.rows), 4)
        self.table.setHorizontalHeaderLabels(["ID №", "Кличка", "Был хозяин", "Новый хозяин"])
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)

        owners = get_all_owners(session, User)
        self.combos = []
        for row_index, row in enumerate(self.rows):
            for col, value in enumerate((row["sheep_idn"], row["sheep_nick"], row["old_owner_name"])):
                self.table.setItem(row_index, col, QTableWidgetItem(str(value)))
            combo = self._owner_combo(owners, row)
            self.table.setCellWidget(row_index, 3, combo)
            self.combos.append(combo)
        layout.addWidget(self.table)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.btn_later = QPushButton("Позже")
        self.btn_save = QPushButton("Сохранить и синхронизировать")
        self.btn_save.setDefault(True)
        buttons.addWidget(self.btn_later)
        buttons.addWidget(self.btn_save)
        layout.addLayout(buttons)

        self.btn_later.clicked.connect(self.reject)
        self.btn_save.clicked.connect(self.save)

    def _owner_combo(self, owners, row):
        combo = QComboBox()
        combo.setEditable(True)
        combo.setInsertPolicy(QComboBox.NoInsert)
        combo.addItem("— выберите —", None)
        for owner in owners:
            if owner.id == row["old_owner_id"]:
                continue
            combo.addItem(_owner_label(owner), owner.id)
        completer = combo.completer()
        completer.setFilterMode(Qt.MatchContains)
        completer.setCompletionMode(QCompleter.PopupCompletion)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        index = combo.findData(row["suggested_owner_id"]) if row["suggested_owner_id"] else 0
        combo.setCurrentIndex(max(index, 0))
        combo.lineEdit().setCursorPosition(0)  # видно начало ФИО, а не конец
        return combo

    def _selected_owner(self, combo):
        # введённый текст выбирает владельца, только если совпал с пунктом списка
        index = combo.findText(combo.currentText(), Qt.MatchExactly)
        return combo.itemData(index) if index >= 0 else None

    def selection(self):
        return {
            row["link_id"]: self._selected_owner(combo)
            for row, combo in zip(self.rows, self.combos)
        }

    def save(self):
        chosen = {link_id: owner_id for link_id, owner_id in self.selection().items() if owner_id}
        if not chosen:
            QMessageBox.information(self, "Выберите хозяина", "Выберите нового хозяина хотя бы для одной овцы.")
            return
        try:
            self.saved_count = reassign_owner_links(self.session, chosen)
        except Exception as exc:
            self.session.rollback()
            QMessageBox.critical(self, "Ошибка", str(exc))
            return
        self.accept()
