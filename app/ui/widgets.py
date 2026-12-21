from __future__ import annotations

from PySide6.QtCore import Qt, QEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.ui.theme import BORDER_STRONG, INK, PRIMARY, PRIMARY_HOVER, PRIMARY_SOFT, SLATE_50, SURFACE


class SearchableComboBox(QComboBox):
    """QComboBox with a built-in search box inside its dropdown popup."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._popup_frame = None
        self._search_input = None
        self._list_widget = None

    def _ensure_popup(self):
        if self._popup_frame is not None:
            return
        frame = QFrame(self, Qt.WindowType.Popup)
        frame.setObjectName("searchableComboPopup")
        frame.setStyleSheet(
            f"QFrame#searchableComboPopup {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 8px; }}"
            f"QLineEdit#comboSearchInput {{ background: {SLATE_50}; color: {INK}; border: 1px solid {BORDER_STRONG}; "
            f"border-radius: 6px; padding: 4px 10px; min-height: 30px; font-size: 12.5px; }}"
            f"QLineEdit#comboSearchInput:focus {{ background: {SURFACE}; border: 1px solid {PRIMARY}; }}"
            f"QListWidget#comboSearchList {{ background: {SURFACE}; color: {INK}; border: none; outline: none; }}"
            f"QListWidget#comboSearchList::item {{ padding: 6px 10px; border-radius: 4px; min-height: 24px; }}"
            f"QListWidget#comboSearchList::item:hover {{ background: {SLATE_50}; }}"
            f"QListWidget#comboSearchList::item:selected {{ background: {PRIMARY_SOFT}; color: {PRIMARY_HOVER}; font-weight: 600; }}"
        )
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        search = QLineEdit(frame)
        search.setObjectName("comboSearchInput")
        search.setPlaceholderText("Search...")
        search.setClearButtonEnabled(True)
        search.textChanged.connect(self._filter_items)
        search.installEventFilter(self)

        list_widget = QListWidget(frame)
        list_widget.setObjectName("comboSearchList")
        list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        list_widget.itemClicked.connect(self._on_item_clicked)

        layout.addWidget(search)
        layout.addWidget(list_widget, 1)

        self._popup_frame = frame
        self._search_input = search
        self._list_widget = list_widget

    def showPopup(self):
        if not self.isEnabled():
            return
        self._ensure_popup()
        self._search_input.blockSignals(True)
        self._search_input.clear()
        self._search_input.blockSignals(False)
        self._populate_list("")

        below_pos = self.mapToGlobal(self.rect().bottomLeft())
        above_pos = self.mapToGlobal(self.rect().topLeft())
        popup_width = max(self.width(), 220)
        visible_rows = min(max(self.count(), 1), 8)
        popup_height = 56 + visible_rows * 34 + 12

        bounds = None
        top_win = self.window()
        if top_win is not None and top_win.isVisible():
            bounds = top_win.frameGeometry()
        else:
            screen = QApplication.screenAt(below_pos)
            if screen is not None:
                bounds = screen.availableGeometry()

        x = below_pos.x()
        y = below_pos.y() + 2
        if bounds is not None:
            if y + popup_height > bounds.bottom() - 8:
                flipped_y = above_pos.y() - popup_height - 2
                if flipped_y >= bounds.top() + 8:
                    y = flipped_y
                else:
                    y = max(bounds.top() + 8, bounds.bottom() - popup_height - 8)
            if x + popup_width > bounds.right() - 8:
                x = max(bounds.left() + 8, bounds.right() - popup_width - 8)
            if x < bounds.left() + 8:
                x = bounds.left() + 8

        self._popup_frame.setGeometry(x, y, popup_width, popup_height)
        self._popup_frame.show()
        self._search_input.setFocus()

    def hidePopup(self):
        if self._popup_frame is not None and self._popup_frame.isVisible():
            self._popup_frame.hide()
        super().hidePopup()

    def _populate_list(self, needle):
        self._list_widget.clear()
        clean_needle = needle.strip().casefold()
        current_idx = self.currentIndex()
        selected_row = -1
        for index in range(self.count()):
            text = self.itemText(index)
            if clean_needle and clean_needle not in text.casefold():
                continue
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, index)
            self._list_widget.addItem(item)
            if index == current_idx:
                selected_row = self._list_widget.count() - 1
        if selected_row >= 0:
            self._list_widget.setCurrentRow(selected_row)
        elif self._list_widget.count() > 0:
            self._list_widget.setCurrentRow(0)

    def _filter_items(self, text):
        self._populate_list(text)

    def _on_item_clicked(self, item):
        index = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(index, int) and 0 <= index < self.count():
            self.setCurrentIndex(index)
            self.activated.emit(index)
        self.hidePopup()

    def eventFilter(self, obj, event):
        if obj is self._search_input and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                current = self._list_widget.currentItem()
                if current is not None:
                    self._on_item_clicked(current)
                return True
            if key == Qt.Key.Key_Escape:
                self.hidePopup()
                return True
            if key == Qt.Key.Key_Down:
                row = min(self._list_widget.currentRow() + 1, self._list_widget.count() - 1)
                if row >= 0:
                    self._list_widget.setCurrentRow(row)
                return True
            if key == Qt.Key.Key_Up:
                row = max(self._list_widget.currentRow() - 1, 0)
                self._list_widget.setCurrentRow(row)
                return True
        return super().eventFilter(obj, event)


class SmoothScrollPage(QScrollArea):
    """Scrollable page container with smooth wheel scrolling and hidden scrollbars."""

    def __init__(self, content_widget=None, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
            "QScrollBar:vertical, QScrollBar:horizontal { width: 0px; height: 0px; background: transparent; border: none; }"
            "QScrollBar::handle:vertical, QScrollBar::handle:horizontal { width: 0px; height: 0px; background: transparent; }"
            "QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page { width: 0px; height: 0px; background: transparent; }"
        )
        if content_widget is not None:
            self.setWidget(content_widget)

    def wheelEvent(self, event):
        bar = self.verticalScrollBar()
        if bar is not None and bar.maximum() > 0:
            delta = event.angleDelta().y()
            if delta != 0:
                step = int(-delta * 0.45)
                bar.setValue(bar.value() + step)
                event.accept()
                return
        super().wheelEvent(event)
