import re

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.services.sql_reference_service import DEFAULT_CATEGORIES, SqlReferenceService
from app.ui.theme import (
    BORDER,
    BORDER_STRONG,
    CANVAS,
    CODE_BG,
    CODE_BORDER,
    CODE_TEXT,
    DANGER,
    DANGER_BORDER,
    DANGER_HOVER_BORDER,
    DANGER_SOFT,
    INK,
    INK_2,
    MUTED,
    PIN_BADGE_STYLE,
    PRIMARY,
    PRIMARY_HOVER,
    PRIMARY_SOFT,
    SELECT_BORDER,
    SLATE_50,
    SLATE_100,
    SLATE_400,
    SQL_SYNTAX,
    SUCCESS,
    SURFACE,
    WARNING,
    WARNING_ACCENT,
    WARNING_BORDER_STRONG,
    WARNING_SOFT,
    WHITE,
    _DOWN_ICON,
    badge_style,
    get_category_palette,
    repolish,
)


def _code_font(point_size=10):
    font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    font.setPointSize(point_size)
    return font


class SqlSyntaxHighlighter(QSyntaxHighlighter):
    """Dark-theme SQL syntax highlighter."""

    KEYWORDS = (
        "SELECT", "FROM", "WHERE", "INSERT", "INTO", "VALUES", "UPDATE", "SET",
        "DELETE", "JOIN", "INNER", "LEFT", "RIGHT", "FULL", "OUTER", "CROSS",
        "ON", "AS", "AND", "OR", "NOT", "IN", "EXISTS", "BETWEEN", "LIKE",
        "ILIKE", "IS", "NULL", "TRUE", "FALSE", "CASE", "WHEN", "THEN", "ELSE",
        "END", "GROUP", "BY", "ORDER", "ASC", "DESC", "HAVING", "LIMIT",
        "OFFSET", "DISTINCT", "UNION", "ALL", "INTERSECT", "EXCEPT", "WITH",
        "RECURSIVE", "RETURNING", "BEGIN", "COMMIT", "ROLLBACK", "TRANSACTION",
        "CREATE", "ALTER", "DROP", "TABLE", "VIEW", "INDEX", "IF", "DEFAULT",
        "PRIMARY", "KEY", "FOREIGN", "REFERENCES", "CONFLICT", "DO", "NOTHING",
        "OVER", "PARTITION", "TRUNCATE", "EXPLAIN", "ANALYZE",
    )

    FUNCTIONS = (
        "COUNT", "SUM", "AVG", "MIN", "MAX", "COALESCE", "NULLIF", "CAST",
        "NOW", "CURRENT_DATE", "CURRENT_TIMESTAMP", "DATE_TRUNC", "EXTRACT",
        "LOWER", "UPPER", "TRIM", "LENGTH", "SUBSTRING", "REPLACE", "CONCAT",
        "ROUND", "FLOOR", "CEIL", "ROW_NUMBER", "RANK", "DENSE_RANK",
        "LAG", "LEAD", "STRING_AGG", "ARRAY_AGG", "JSONB_BUILD_OBJECT",
    )

    def __init__(self, document):
        super().__init__(document)
        self._rules = []

        keyword_fmt = QTextCharFormat()
        keyword_fmt.setForeground(QColor(SQL_SYNTAX["keyword"]))
        keyword_fmt.setFontWeight(QFont.Weight.Bold)
        kw_pattern = r"\b(?:" + "|".join(self.KEYWORDS) + r")\b"
        self._rules.append((re.compile(kw_pattern, re.IGNORECASE), keyword_fmt))

        func_fmt = QTextCharFormat()
        func_fmt.setForeground(QColor(SQL_SYNTAX["function"]))
        func_fmt.setFontWeight(QFont.Weight.Bold)
        fn_pattern = r"\b(?:" + "|".join(self.FUNCTIONS) + r")(?=\s*\()"
        self._rules.append((re.compile(fn_pattern, re.IGNORECASE), func_fmt))

        operator_fmt = QTextCharFormat()
        operator_fmt.setForeground(QColor(SQL_SYNTAX["operator"]))
        self._rules.append((re.compile(r"::|<>|!=|<=|>=|[=<>+\-*/]"), operator_fmt))

        number_fmt = QTextCharFormat()
        number_fmt.setForeground(QColor(SQL_SYNTAX["number"]))
        self._rules.append((re.compile(r"\b\d+(?:\.\d+)?\b"), number_fmt))

        string_fmt = QTextCharFormat()
        string_fmt.setForeground(QColor(SQL_SYNTAX["string"]))
        self._rules.append((re.compile(r"'(?:''|[^'])*'"), string_fmt))

        comment_fmt = QTextCharFormat()
        comment_fmt.setForeground(QColor(SQL_SYNTAX["comment"]))
        comment_fmt.setFontItalic(True)
        self._rules.append((re.compile(r"--[^\n]*"), comment_fmt))

        self._block_comment_fmt = comment_fmt
        self._block_start = re.compile(r"/\*")
        self._block_end = re.compile(r"\*/")

    def highlightBlock(self, text):
        for pattern, fmt in self._rules:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), match.end() - match.start(), fmt)

        self.setCurrentBlockState(0)
        start_index = 0
        if self.previousBlockState() != 1:
            match = self._block_start.search(text)
            start_index = match.start() if match else -1

        while start_index >= 0:
            end_match = self._block_end.search(
                text, start_index + 2 if self.previousBlockState() != 1 else start_index
            )
            if end_match:
                length = end_match.end() - start_index
                self.setFormat(start_index, length, self._block_comment_fmt)
                next_match = self._block_start.search(text, end_match.end())
                start_index = next_match.start() if next_match else -1
            else:
                self.setCurrentBlockState(1)
                self.setFormat(start_index, len(text) - start_index, self._block_comment_fmt)
                break


class QueryListItemWidget(QFrame):
    """Compact card row inside the SQL Reference list."""

    def __init__(self, query_data, parent=None):
        super().__init__(parent)
        self.query_data = query_data
        palette = get_category_palette(query_data.get("category"))
        self._accent = palette["accent"]
        self._selected = False

        self.setObjectName("queryCard")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 12, 0)
        outer.setSpacing(0)

        stripe = QFrame()
        stripe.setFixedWidth(4)
        stripe.setStyleSheet(
            f"background: {self._accent}; border: none; "
            "border-top-left-radius: 6px; border-bottom-left-radius: 6px;"
        )
        outer.addWidget(stripe)

        content = QVBoxLayout()
        content.setContentsMargins(12, 10, 0, 10)
        content.setSpacing(4)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        badge = QLabel(query_data.get("category", "GENERAL").upper())
        badge.setStyleSheet(badge_style(palette))
        top_row.addWidget(badge)

        if query_data.get("pinned"):
            pin_badge = QLabel("★ DAILY")
            pin_badge.setStyleSheet(PIN_BADGE_STYLE)
            top_row.addWidget(pin_badge)

        top_row.addStretch(1)
        content.addLayout(top_row)

        title_lbl = QLabel(query_data.get("title", "Untitled"))
        title_lbl.setStyleSheet(
            f"color: {INK}; font-size: 13px; font-weight: 600; background: transparent; border: none;"
        )
        content.addWidget(title_lbl)

        subtitle_text = (query_data.get("description") or "").strip()
        if not subtitle_text:
            subtitle_text = " ".join(query_data.get("sql", "").split())
        if len(subtitle_text) > 64:
            subtitle_text = subtitle_text[:61] + "..."
        sub_lbl = QLabel(subtitle_text)
        sub_lbl.setStyleSheet(
            f"color: {MUTED}; font-size: 11px; background: transparent; border: none;"
        )
        content.addWidget(sub_lbl)

        outer.addLayout(content, 1)
        self.set_selected(False)

    def set_selected(self, selected):
        self._selected = selected
        if selected:
            self.setStyleSheet(
                f"QFrame#queryCard {{ background: {PRIMARY_SOFT}; "
                f"border: 1px solid {PRIMARY}; border-radius: 6px; }}"
            )
        else:
            self.setStyleSheet(
                f"QFrame#queryCard {{ background: {SURFACE}; "
                f"border: 1px solid {BORDER}; border-radius: 6px; }}"
                f"QFrame#queryCard:hover {{ background: {SLATE_50}; border: 1px solid {BORDER_STRONG}; }}"
            )


class QueryEditorDialog(QDialog):
    """Dialog to add or edit a daily SQL query."""

    def __init__(self, parent=None, query_data=None, extra_categories=()):
        super().__init__(parent)
        self.setObjectName("SqlQueryEditorDialog")
        self._editing = query_data is not None
        self.setWindowTitle("Edit Daily SQL Query" if self._editing else "Add Daily SQL Query")
        self.resize(720, 580)
        self.setMinimumSize(560, 460)

        self.setStyleSheet(f"""
            QDialog#SqlQueryEditorDialog {{
                background: {CANVAS};
            }}
            QDialog#SqlQueryEditorDialog QFrame#dialogHeader,
            QDialog#SqlQueryEditorDialog QFrame#dialogBody {{
                background: {SURFACE};
                border: 1px solid {BORDER};
                border-radius: 8px;
            }}
            QDialog#SqlQueryEditorDialog QLabel#dialogTitle {{
                color: {INK};
                font-size: 16px;
                font-weight: 700;
                background: transparent;
            }}
            QDialog#SqlQueryEditorDialog QLabel#dialogSubtitle {{
                color: {MUTED};
                font-size: 12px;
                background: transparent;
            }}
            QDialog#SqlQueryEditorDialog QLabel#editorLabel {{
                color: {INK_2};
                font-size: 11px;
                font-weight: 600;
                background: transparent;
            }}
            QDialog#SqlQueryEditorDialog QLineEdit,
            QDialog#SqlQueryEditorDialog QComboBox {{
                background: {SURFACE};
                color: {INK};
                border: 1px solid {BORDER_STRONG};
                border-radius: 6px;
                padding: 4px 10px;
                min-height: 34px;
                font-size: 13px;
            }}
            QDialog#SqlQueryEditorDialog QComboBox QLineEdit {{
                border: none;
                padding: 0px;
                margin: 0px;
                min-height: 0px;
                background: transparent;
            }}
            QDialog#SqlQueryEditorDialog QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: center right;
                width: 30px;
                border-left: 1px solid {BORDER};
                border-top-right-radius: 6px;
                border-bottom-right-radius: 6px;
                background: {SLATE_50};
            }}
            QDialog#SqlQueryEditorDialog QComboBox::drop-down:hover {{
                background: {PRIMARY_SOFT};
            }}
            QDialog#SqlQueryEditorDialog QComboBox::down-arrow {{
                image: url({_DOWN_ICON});
                width: 12px;
                height: 12px;
            }}
            QDialog#SqlQueryEditorDialog QComboBox:on {{
                border: 1px solid {PRIMARY};
            }}
            QDialog#SqlQueryEditorDialog QComboBox QAbstractItemView {{
                background: {SURFACE};
                color: {INK};
                border: 1px solid {BORDER_STRONG};
                selection-background-color: {PRIMARY_SOFT};
                selection-color: {PRIMARY_HOVER};
                padding: 4px;
                outline: none;
            }}
            QDialog#SqlQueryEditorDialog QComboBox QAbstractItemView::item {{
                min-height: 28px;
                padding: 0px 10px;
                border-radius: 4px;
            }}
            QDialog#SqlQueryEditorDialog QComboBox QAbstractItemView::item:hover {{
                background: {SLATE_100};
                color: {INK};
            }}
            QDialog#SqlQueryEditorDialog QComboBox QAbstractItemView::item:selected {{
                background: {PRIMARY_SOFT};
                color: {PRIMARY_HOVER};
            }}
            QDialog#SqlQueryEditorDialog QLineEdit:focus,
            QDialog#SqlQueryEditorDialog QComboBox:focus {{
                border: 1px solid {PRIMARY};
            }}
            QDialog#SqlQueryEditorDialog QComboBox QLineEdit:focus {{
                border: none;
            }}
            QDialog#SqlQueryEditorDialog QTextEdit#sqlEditorInput {{
                background: {CODE_BG};
                color: {CODE_TEXT};
                border: 1px solid {CODE_BORDER};
                border-radius: 6px;
                padding: 10px;
                selection-background-color: {PRIMARY};
            }}
            QDialog#SqlQueryEditorDialog QTextEdit#sqlEditorInput:focus {{
                border: 1px solid {PRIMARY};
            }}
            QDialog#SqlQueryEditorDialog QCheckBox {{
                color: {INK_2};
                font-size: 12px;
                font-weight: 600;
                spacing: 8px;
                background: transparent;
            }}
            QDialog#SqlQueryEditorDialog QPushButton {{
                min-height: 34px;
                padding: 0px 18px;
                border-radius: 6px;
                font-size: 13px;
                font-weight: 600;
            }}
            QDialog#SqlQueryEditorDialog QPushButton#cancelEditorBtn {{
                background: {SURFACE};
                color: {INK_2};
                border: 1px solid {BORDER_STRONG};
            }}
            QDialog#SqlQueryEditorDialog QPushButton#cancelEditorBtn:hover {{
                background: {SLATE_50};
            }}
            QDialog#SqlQueryEditorDialog QPushButton#saveEditorBtn {{
                background: {PRIMARY};
                color: {WHITE};
                border: 1px solid {PRIMARY};
            }}
            QDialog#SqlQueryEditorDialog QPushButton#saveEditorBtn:hover {{
                background: {PRIMARY_HOVER};
            }}
        """)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        header = QFrame()
        header.setObjectName("dialogHeader")
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(18, 14, 18, 14)
        header_layout.setSpacing(2)
        header_title = QLabel("Edit Daily SQL Query" if self._editing else "New Daily SQL Query")
        header_title.setObjectName("dialogTitle")
        header_sub = QLabel("Store frequently used queries with a category for quick lookup.")
        header_sub.setObjectName("dialogSubtitle")
        header_layout.addWidget(header_title)
        header_layout.addWidget(header_sub)
        root.addWidget(header)

        body = QFrame()
        body.setObjectName("dialogBody")
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(18, 16, 18, 16)
        body_layout.setSpacing(12)

        row_top = QHBoxLayout()
        row_top.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(6)
        lbl_title = QLabel("Query title *")
        lbl_title.setObjectName("editorLabel")
        self.title_input = QLineEdit()
        self.title_input.setPlaceholderText("e.g., Daily Pending Orders Check")
        title_col.addWidget(lbl_title)
        title_col.addWidget(self.title_input)
        row_top.addLayout(title_col, 2)

        cat_col = QVBoxLayout()
        cat_col.setSpacing(6)
        lbl_cat = QLabel("Category")
        lbl_cat.setObjectName("editorLabel")
        self.category_input = QComboBox()
        self.category_input.setEditable(True)
        cat_completer = self.category_input.completer()
        if cat_completer is not None:
            cat_completer.setFilterMode(Qt.MatchFlag.MatchContains)
            cat_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        seen = {}
        for cat in list(DEFAULT_CATEGORIES) + list(extra_categories):
            clean = str(cat).strip()
            if clean and clean.casefold() not in seen:
                seen[clean.casefold()] = clean
                self.category_input.addItem(clean)
        cat_col.addWidget(lbl_cat)
        cat_col.addWidget(self.category_input)
        row_top.addLayout(cat_col, 1)
        body_layout.addLayout(row_top)

        desc_col = QVBoxLayout()
        desc_col.setSpacing(6)
        desc_lbl = QLabel("Notes")
        desc_lbl.setObjectName("editorLabel")
        self.description_input = QLineEdit()
        self.description_input.setPlaceholderText("Short note on when or why you run this query")
        desc_col.addWidget(desc_lbl)
        desc_col.addWidget(self.description_input)
        body_layout.addLayout(desc_col)

        sql_col = QVBoxLayout()
        sql_col.setSpacing(6)
        sql_lbl = QLabel("SQL query *")
        sql_lbl.setObjectName("editorLabel")
        self.sql_input = QTextEdit()
        self.sql_input.setObjectName("sqlEditorInput")
        self.sql_input.setFont(_code_font(10))
        self.sql_input.setAcceptRichText(False)
        self.sql_input.setPlaceholderText("SELECT *\nFROM public.your_table\nWHERE updated_at >= CURRENT_DATE;")
        self._highlighter = SqlSyntaxHighlighter(self.sql_input.document())
        sql_col.addWidget(sql_lbl)
        sql_col.addWidget(self.sql_input, 1)
        body_layout.addLayout(sql_col, 1)

        self.pin_checkbox = QCheckBox("Pin as daily favorite")
        body_layout.addWidget(self.pin_checkbox)

        root.addWidget(body, 1)

        footer = QHBoxLayout()
        footer.setSpacing(10)
        footer.addStretch(1)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setObjectName("cancelEditorBtn")
        cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_btn.clicked.connect(self.reject)

        save_btn = QPushButton("Save Changes" if self._editing else "Save Query")
        save_btn.setObjectName("saveEditorBtn")
        save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._on_save)

        footer.addWidget(cancel_btn)
        footer.addWidget(save_btn)
        root.addLayout(footer)

        if query_data:
            self.title_input.setText(query_data.get("title", ""))
            cat = query_data.get("category", "SELECT")
            idx = self.category_input.findText(cat, Qt.MatchFlag.MatchFixedString)
            if idx >= 0:
                self.category_input.setCurrentIndex(idx)
            else:
                self.category_input.setCurrentText(cat)
            self.description_input.setText(query_data.get("description", ""))
            self.sql_input.setPlainText(query_data.get("sql", ""))
            self.pin_checkbox.setChecked(bool(query_data.get("pinned", False)))

    def _on_save(self):
        if not self.title_input.text().strip():
            QMessageBox.warning(self, "Title required", "Please enter a title for your daily SQL query.")
            self.title_input.setFocus()
            return
        if not self.sql_input.toPlainText().strip():
            QMessageBox.warning(self, "SQL required", "Please enter the SQL query text.")
            self.sql_input.setFocus()
            return
        self.accept()

    def values(self):
        return {
            "title": self.title_input.text().strip(),
            "category": self.category_input.currentText().strip() or "GENERAL",
            "description": self.description_input.text().strip(),
            "sql": self.sql_input.toPlainText().rstrip(),
            "pinned": self.pin_checkbox.isChecked(),
        }


class SqlReferenceTab(QWidget):
    """Daily SQL Reference module."""

    queries_changed = Signal()

    def __init__(self, app_directory=None, parent=None):
        super().__init__(parent)
        self.setObjectName("SqlReferenceModule")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self.service = SqlReferenceService(app_directory)
        self._all_queries = []
        self._filtered = []
        self._active_filter = "ALL"
        self._current_query_id = None
        self._filter_buttons = {}

        self._apply_module_stylesheet()
        self._build_ui()
        self.reload_queries()

    def _apply_module_stylesheet(self):
        self.setStyleSheet(f"""
            QWidget#SqlReferenceModule {{
                background: {CANVAS};
            }}
            QFrame#sqlRefHero, QFrame#sqlRefFilterBar,
            QFrame#sqlRefListCard, QFrame#sqlRefDetailCard {{
                background: {SURFACE};
                border: 1px solid {BORDER};
                border-radius: 8px;
            }}
            QLabel#heroTitle {{
                color: {INK};
                font-size: 18px;
                font-weight: 700;
                background: transparent;
            }}
            QLabel#heroSubtitle {{
                color: {MUTED};
                font-size: 12px;
                background: transparent;
            }}
            QLabel#statPill {{
                background: {SLATE_50};
                color: {INK_2};
                border: 1px solid {BORDER};
                border-radius: 4px;
                padding: 4px 10px;
                font-size: 11px;
                font-weight: 600;
            }}
            QPushButton {{
                min-height: 32px;
                padding: 0px 16px;
                border-radius: 6px;
                font-size: 12.5px;
                font-weight: 600;
            }}
            QPushButton#addQueryHeroBtn, QPushButton#copySqlBtn, QPushButton#emptyCtaBtn {{
                background: {PRIMARY};
                color: {WHITE};
                border: 1px solid {PRIMARY};
            }}
            QPushButton#addQueryHeroBtn:hover, QPushButton#copySqlBtn:hover,
            QPushButton#emptyCtaBtn:hover {{
                background: {PRIMARY_HOVER};
                border: 1px solid {PRIMARY_HOVER};
            }}
            QPushButton#copySqlBtn[copied="true"] {{
                background: {SUCCESS};
                border: 1px solid {SUCCESS};
            }}
            QPushButton#secondaryBtn {{
                background: {SURFACE};
                color: {INK_2};
                border: 1px solid {BORDER_STRONG};
            }}
            QPushButton#secondaryBtn:hover {{
                background: {SLATE_50};
                border: 1px solid {SLATE_400};
            }}
            QPushButton#secondaryBtn[pinned="true"] {{
                background: {WARNING_SOFT};
                color: {WARNING};
                border: 1px solid {WARNING_BORDER_STRONG};
            }}
            QPushButton#deleteQueryBtn {{
                background: {SURFACE};
                color: {DANGER};
                border: 1px solid {DANGER_BORDER};
            }}
            QPushButton#deleteQueryBtn:hover {{
                background: {DANGER_SOFT};
                border: 1px solid {DANGER_HOVER_BORDER};
            }}
            QLineEdit#sqlRefSearch {{
                background: {SLATE_50};
                color: {INK};
                border: 1px solid {BORDER_STRONG};
                border-radius: 6px;
                padding: 0px 12px;
                min-height: 34px;
                font-size: 13px;
            }}
            QLineEdit#sqlRefSearch:focus {{
                background: {SURFACE};
                border: 1px solid {PRIMARY};
            }}
            QScrollArea#chipScroll {{
                background: transparent;
                border: none;
            }}
            QWidget#chipContainer {{
                background: transparent;
            }}
            QLabel#sectionHeader {{
                color: {MUTED};
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 0.8px;
                background: transparent;
            }}
            QLabel#countBadge {{
                background: {SLATE_100};
                color: {INK_2};
                border-radius: 4px;
                padding: 2px 8px;
                font-size: 11px;
                font-weight: 600;
            }}
            QListWidget#sqlRefList {{
                background: transparent;
                border: none;
                outline: none;
            }}
            QListWidget#sqlRefList::item {{
                background: transparent;
                border: none;
                padding: 2px 0px;
            }}
            QListWidget#sqlRefList::item:selected {{
                background: transparent;
            }}
            QLabel#detailTitle {{
                color: {INK};
                font-size: 18px;
                font-weight: 700;
                background: transparent;
            }}
            QLabel#detailUpdated {{
                color: {MUTED};
                font-size: 11px;
                background: transparent;
            }}
            QFrame#detailNotesBox {{
                background: {SLATE_50};
                border: 1px solid {BORDER};
                border-left: 3px solid {PRIMARY};
                border-radius: 6px;
            }}
            QLabel#detailNotesText {{
                color: {INK_2};
                font-size: 12.5px;
                background: transparent;
            }}
            QTextEdit#sqlRefCodeView {{
                background: {CODE_BG};
                color: {CODE_TEXT};
                border: 1px solid {CODE_BORDER};
                border-radius: 6px;
                padding: 12px;
                selection-background-color: {PRIMARY};
            }}
            QFrame#actionDivider {{
                background: {BORDER};
                border: none;
                max-height: 1px;
                min-height: 1px;
            }}
            QSplitter::handle {{
                background: transparent;
            }}
        """)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # 1. Header
        hero = QFrame()
        hero.setObjectName("sqlRefHero")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(20, 14, 20, 14)
        hero_layout.setSpacing(10)

        hero_text = QVBoxLayout()
        hero_text.setSpacing(2)
        hero_title = QLabel("SQL Reference Library")
        hero_title.setObjectName("heroTitle")
        hero_sub = QLabel("Saved daily queries, organized by category with syntax-highlighted preview.")
        hero_sub.setObjectName("heroSubtitle")
        hero_text.addWidget(hero_title)
        hero_text.addWidget(hero_sub)
        hero_layout.addLayout(hero_text, 1)

        self.stat_total_lbl = self._make_stat_pill("0 Queries")
        self.stat_pinned_lbl = self._make_stat_pill("0 Pinned")
        self.stat_cats_lbl = self._make_stat_pill("0 Categories")
        hero_layout.addWidget(self.stat_total_lbl)
        hero_layout.addWidget(self.stat_pinned_lbl)
        hero_layout.addWidget(self.stat_cats_lbl)
        hero_layout.addSpacing(6)

        self.add_btn = QPushButton("+ New Query")
        self.add_btn.setObjectName("addQueryHeroBtn")
        self.add_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.clicked.connect(self.add_query_dialog)
        hero_layout.addWidget(self.add_btn)

        root.addWidget(hero)

        # 2. Search + category chips
        filter_bar = QFrame()
        filter_bar.setObjectName("sqlRefFilterBar")
        filter_layout = QVBoxLayout(filter_bar)
        filter_layout.setContentsMargins(14, 12, 14, 12)
        filter_layout.setSpacing(10)

        self.search = QLineEdit()
        self.search.setObjectName("sqlRefSearch")
        self.search.setPlaceholderText("Search by title, category, notes or SQL...")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filters)
        filter_layout.addWidget(self.search)

        self.chip_scroll = QScrollArea()
        self.chip_scroll.setObjectName("chipScroll")
        self.chip_scroll.setWidgetResizable(True)
        self.chip_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.chip_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chip_scroll.setFixedHeight(32)

        self.chip_container = QWidget()
        self.chip_container.setObjectName("chipContainer")
        self.chip_scroll.viewport().setStyleSheet("background: transparent;")
        self.chip_layout = QHBoxLayout(self.chip_container)
        self.chip_layout.setContentsMargins(0, 0, 0, 0)
        self.chip_layout.setSpacing(6)
        self.chip_layout.addStretch(1)
        self.chip_scroll.setWidget(self.chip_container)
        filter_layout.addWidget(self.chip_scroll)

        root.addWidget(filter_bar)

        # 3. Main split workspace
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(12)
        splitter.setChildrenCollapsible(False)

        # Left list card
        list_card = QFrame()
        list_card.setObjectName("sqlRefListCard")
        list_layout = QVBoxLayout(list_card)
        list_layout.setContentsMargins(14, 14, 14, 14)
        list_layout.setSpacing(10)

        list_header_row = QHBoxLayout()
        list_header_row.setContentsMargins(0, 0, 0, 0)
        list_hdr = QLabel("SAVED QUERIES")
        list_hdr.setObjectName("sectionHeader")
        self.list_count_badge = QLabel("0 shown")
        self.list_count_badge.setObjectName("countBadge")
        list_header_row.addWidget(list_hdr)
        list_header_row.addStretch(1)
        list_header_row.addWidget(self.list_count_badge)
        list_layout.addLayout(list_header_row)

        self.query_list = QListWidget()
        self.query_list.setObjectName("sqlRefList")
        self.query_list.setMinimumWidth(320)
        self.query_list.setSpacing(4)
        self.query_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.query_list.currentRowChanged.connect(self._on_row_changed)
        self.query_list.itemDoubleClicked.connect(lambda _item: self.edit_selected_query())
        list_layout.addWidget(self.query_list, 1)

        # Right detail card
        detail_card = QFrame()
        detail_card.setObjectName("sqlRefDetailCard")
        detail_card_layout = QVBoxLayout(detail_card)
        detail_card_layout.setContentsMargins(0, 0, 0, 0)
        detail_card_layout.setSpacing(0)

        self.detail_accent_bar = QFrame()
        self.detail_accent_bar.setFixedHeight(4)
        detail_card_layout.addWidget(self.detail_accent_bar)

        self.detail_stack = QStackedWidget()
        detail_card_layout.addWidget(self.detail_stack, 1)

        # Empty state page
        empty_page = QWidget()
        empty_layout = QVBoxLayout(empty_page)
        empty_layout.setContentsMargins(40, 40, 40, 40)
        empty_layout.setSpacing(8)
        empty_layout.addStretch(1)

        empty_icon = QLabel("SQL")
        empty_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_icon.setFixedSize(56, 56)
        empty_icon.setStyleSheet(
            f"background: {PRIMARY_SOFT}; color: {PRIMARY}; border: 1px solid {SELECT_BORDER}; "
            "border-radius: 12px; font-size: 15px; font-weight: 800;"
        )
        empty_layout.addWidget(empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self.empty_heading = QLabel("Build your SQL library")
        self.empty_heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_heading.setStyleSheet(
            f"color: {INK}; font-size: 16px; font-weight: 700; background: transparent; margin-top: 6px;"
        )
        empty_layout.addWidget(self.empty_heading)

        self.empty_body = QLabel(
            "Save the queries you run every day, such as health checks, reporting lookups "
            "and maintenance scripts, and find them instantly by category."
        )
        self.empty_body.setWordWrap(True)
        self.empty_body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_body.setFixedWidth(440)
        self.empty_body.setMinimumHeight(56)
        self.empty_body.setStyleSheet(f"color: {MUTED}; font-size: 12.5px; background: transparent;")
        empty_layout.addWidget(self.empty_body, 0, Qt.AlignmentFlag.AlignHCenter)

        self.empty_cta = QPushButton("+ Add Your First Query")
        self.empty_cta.setObjectName("emptyCtaBtn")
        self.empty_cta.setCursor(Qt.CursorShape.PointingHandCursor)
        self.empty_cta.clicked.connect(self._on_empty_cta)
        empty_layout.addSpacing(10)
        empty_layout.addWidget(self.empty_cta, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_layout.addStretch(1)

        # Inspector page
        inspector = QWidget()
        insp_layout = QVBoxLayout(inspector)
        insp_layout.setContentsMargins(20, 18, 20, 16)
        insp_layout.setSpacing(12)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(8)
        self.detail_category_badge = QLabel("SELECT")
        self.detail_pinned_badge = QLabel("★ DAILY")
        self.detail_pinned_badge.setStyleSheet(PIN_BADGE_STYLE)
        self.detail_updated = QLabel("")
        self.detail_updated.setObjectName("detailUpdated")
        meta_row.addWidget(self.detail_category_badge)
        meta_row.addWidget(self.detail_pinned_badge)
        meta_row.addStretch(1)
        meta_row.addWidget(self.detail_updated)
        insp_layout.addLayout(meta_row)

        self.detail_title = QLabel("")
        self.detail_title.setObjectName("detailTitle")
        self.detail_title.setWordWrap(True)
        insp_layout.addWidget(self.detail_title)

        self.detail_notes_box = QFrame()
        self.detail_notes_box.setObjectName("detailNotesBox")
        notes_layout = QHBoxLayout(self.detail_notes_box)
        notes_layout.setContentsMargins(12, 10, 12, 10)
        self.detail_notes_label = QLabel("")
        self.detail_notes_label.setObjectName("detailNotesText")
        self.detail_notes_label.setWordWrap(True)
        notes_layout.addWidget(self.detail_notes_label)
        insp_layout.addWidget(self.detail_notes_box)

        code_hdr = QLabel("SQL")
        code_hdr.setObjectName("sectionHeader")
        insp_layout.addWidget(code_hdr)

        self.sql_view = QTextEdit()
        self.sql_view.setObjectName("sqlRefCodeView")
        self.sql_view.setReadOnly(True)
        self.sql_view.setFont(_code_font(10))
        self._sql_highlighter = SqlSyntaxHighlighter(self.sql_view.document())
        insp_layout.addWidget(self.sql_view, 1)

        divider = QFrame()
        divider.setObjectName("actionDivider")
        insp_layout.addWidget(divider)

        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)

        self.copy_btn = QPushButton("Copy SQL")
        self.copy_btn.setObjectName("copySqlBtn")
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self.copy_sql)

        self.pin_btn = QPushButton("★ Pin Daily")
        self.pin_btn.setObjectName("secondaryBtn")
        self.pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin_btn.clicked.connect(self.toggle_pin_selected)

        self.edit_btn = QPushButton("Edit")
        self.edit_btn.setObjectName("secondaryBtn")
        self.edit_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.edit_btn.clicked.connect(self.edit_selected_query)

        self.dup_btn = QPushButton("Duplicate")
        self.dup_btn.setObjectName("secondaryBtn")
        self.dup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dup_btn.clicked.connect(self.duplicate_selected_query)

        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setObjectName("deleteQueryBtn")
        self.delete_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.delete_btn.clicked.connect(self.delete_selected_query)

        actions_row.addWidget(self.copy_btn)
        actions_row.addWidget(self.pin_btn)
        actions_row.addWidget(self.edit_btn)
        actions_row.addWidget(self.dup_btn)
        actions_row.addStretch(1)
        actions_row.addWidget(self.delete_btn)
        insp_layout.addLayout(actions_row)

        self.detail_stack.addWidget(empty_page)
        self.detail_stack.addWidget(inspector)

        splitter.addWidget(list_card)
        splitter.addWidget(detail_card)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)

        root.addWidget(splitter, 1)

    @staticmethod
    def _make_stat_pill(text):
        lbl = QLabel(text)
        lbl.setObjectName("statPill")
        return lbl

    @staticmethod
    def _repolish(widget):
        repolish(widget)

    def _rebuild_category_chips(self):
        while self.chip_layout.count():
            item = self.chip_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._filter_buttons.clear()

        categories = self.service.categories()
        if self._active_filter not in ("ALL", "DAILY") and self._active_filter not in categories:
            self._active_filter = "ALL"

        chip_specs = [("ALL", "All", PRIMARY), ("DAILY", "★ Daily", WARNING_ACCENT)]
        for cat in categories:
            chip_specs.append((cat, cat.upper(), get_category_palette(cat)["accent"]))

        for key, label, accent in chip_specs:
            btn = QPushButton(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn.setFixedHeight(26)
            if self._active_filter == key:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {accent}; color: {WHITE}; border: 1px solid {accent}; "
                    f"border-radius: 13px; padding: 0px 14px; min-height: 0px; "
                    f"font-size: 11px; font-weight: 700; }}"
                )
            else:
                btn.setStyleSheet(
                    f"QPushButton {{ background: {SURFACE}; color: {INK_2}; border: 1px solid {BORDER_STRONG}; "
                    f"border-radius: 13px; padding: 0px 14px; min-height: 0px; "
                    f"font-size: 11px; font-weight: 600; }}"
                    f"QPushButton:hover {{ border: 1px solid {accent}; color: {accent}; }}"
                )
            btn.clicked.connect(lambda _checked=False, k=key: self.set_category_filter(k))
            self.chip_layout.addWidget(btn)
            self._filter_buttons[key] = btn

        self.chip_layout.addStretch(1)

    def set_category_filter(self, filter_key):
        self._active_filter = filter_key
        self._rebuild_category_chips()
        self.apply_filters()

    def reload_queries(self, select_id=None):
        self._all_queries = self.service.list_queries()
        pinned_count = sum(1 for q in self._all_queries if q.get("pinned"))
        cat_count = len(self.service.categories())

        self.stat_total_lbl.setText(f"{len(self._all_queries)} Queries")
        self.stat_pinned_lbl.setText(f"★ {pinned_count} Pinned")
        self.stat_cats_lbl.setText(f"{cat_count} Categories")

        if select_id is not None:
            self._current_query_id = select_id

        self._rebuild_category_chips()
        self.apply_filters()
        self.queries_changed.emit()

    def apply_filters(self, *_args):
        needle = self.search.text().casefold().strip()
        filtered = []
        for q in self._all_queries:
            if self._active_filter == "DAILY" and not q.get("pinned"):
                continue
            if self._active_filter not in ("ALL", "DAILY") and q.get("category") != self._active_filter:
                continue
            if needle:
                haystack = " ".join([
                    q.get("title", ""),
                    q.get("category", ""),
                    q.get("description", ""),
                    q.get("sql", ""),
                ]).casefold()
                if needle not in haystack:
                    continue
            filtered.append(q)

        self._filtered = filtered
        self.list_count_badge.setText(f"{len(filtered)} shown")

        self.query_list.blockSignals(True)
        self.query_list.clear()
        target_row = -1
        for row, q in enumerate(filtered):
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, q["id"])
            item.setToolTip(f"{q.get('category', '')} · {q.get('title', '')}")
            card = QueryListItemWidget(q)
            hint = card.sizeHint()
            item.setSizeHint(hint.expandedTo(card.minimumSizeHint()))
            self.query_list.addItem(item)
            self.query_list.setItemWidget(item, card)
            if q["id"] == self._current_query_id:
                target_row = row

        if filtered:
            if target_row < 0:
                target_row = 0
            self.query_list.setCurrentRow(target_row)
            self.query_list.blockSignals(False)
            self._on_row_changed(target_row)
        else:
            self.query_list.blockSignals(False)
            self._current_query_id = None
            self._show_empty_state()

    def _show_empty_state(self):
        self.detail_accent_bar.setStyleSheet(
            f"background: {BORDER}; border-top-left-radius: 8px; border-top-right-radius: 8px;"
        )
        if not self._all_queries:
            self.empty_heading.setText("Build your SQL library")
            self.empty_body.setText(
                "Save the queries you run every day, such as health checks, reporting lookups "
                "and maintenance scripts, and find them instantly by category."
            )
            self.empty_cta.setText("+ Add Your First Query")
        else:
            self.empty_heading.setText("No matching queries")
            self.empty_body.setText("No saved queries match your current search text or category filter.")
            self.empty_cta.setText("Clear Search & Filters")
        self.detail_stack.setCurrentIndex(0)

    def _on_empty_cta(self):
        if not self._all_queries:
            self.add_query_dialog()
        else:
            self.search.clear()
            self.set_category_filter("ALL")

    def _on_row_changed(self, row):
        for idx in range(self.query_list.count()):
            item = self.query_list.item(idx)
            widget = self.query_list.itemWidget(item)
            if isinstance(widget, QueryListItemWidget):
                widget.set_selected(idx == row)

        if 0 <= row < len(self._filtered):
            query = self._filtered[row]
            self._current_query_id = query["id"]
            self._render_query_detail(query)
        else:
            self._show_empty_state()

    def _render_query_detail(self, query):
        pal = get_category_palette(query.get("category"))
        self.detail_accent_bar.setStyleSheet(
            f"background: {pal['accent']}; "
            "border-top-left-radius: 8px; border-top-right-radius: 8px;"
        )
        self.detail_category_badge.setText(query.get("category", "GENERAL").upper())
        self.detail_category_badge.setStyleSheet(badge_style(pal, 11))

        is_pinned = bool(query.get("pinned"))
        self.detail_pinned_badge.setVisible(is_pinned)

        updated = query.get("updated_at", "").replace("T", " ")
        self.detail_updated.setText(f"Updated {updated}" if updated else "")

        self.detail_title.setText(query.get("title", ""))

        desc = (query.get("description") or "").strip()
        if desc:
            self.detail_notes_label.setText(desc)
            self.detail_notes_box.setStyleSheet(
                f"QFrame#detailNotesBox {{ background: {SLATE_50}; border: 1px solid {BORDER}; "
                f"border-left: 3px solid {pal['accent']}; border-radius: 6px; }}"
            )
            self.detail_notes_box.setVisible(True)
        else:
            self.detail_notes_box.setVisible(False)

        self.sql_view.setPlainText(query.get("sql", ""))

        self.pin_btn.setText("☆ Unpin" if is_pinned else "★ Pin Daily")
        self.pin_btn.setProperty("pinned", is_pinned)
        self._repolish(self.pin_btn)

        self.detail_stack.setCurrentIndex(1)

    def current_query(self):
        row = self.query_list.currentRow()
        if 0 <= row < len(self._filtered):
            return self._filtered[row]
        return None

    def add_query_dialog(self):
        dialog = QueryEditorDialog(self, extra_categories=self.service.categories())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            vals = dialog.values()
            created = self.service.add_query(**vals)
            self.reload_queries(select_id=created["id"])

    def edit_selected_query(self):
        query = self.current_query()
        if not query:
            return
        dialog = QueryEditorDialog(self, query_data=query, extra_categories=self.service.categories())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            vals = dialog.values()
            updated = self.service.update_query(query["id"], **vals)
            if updated:
                self.reload_queries(select_id=updated["id"])

    def duplicate_selected_query(self):
        query = self.current_query()
        if not query:
            return
        created = self.service.add_query(
            title=f"{query['title']} (Copy)",
            category=query.get("category", "GENERAL"),
            description=query.get("description", ""),
            sql=query.get("sql", ""),
            pinned=False,
        )
        self.reload_queries(select_id=created["id"])

    def toggle_pin_selected(self):
        query = self.current_query()
        if not query:
            return
        updated = self.service.toggle_pin(query["id"])
        if updated:
            self.reload_queries(select_id=updated["id"])

    def delete_selected_query(self):
        query = self.current_query()
        if not query:
            return
        reply = QMessageBox.question(
            self,
            "Delete Daily Query",
            f"Delete '{query['title']}' from your SQL library?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.service.delete_query(query["id"])
            self.reload_queries()

    def copy_sql(self):
        sql_text = self.sql_view.toPlainText()
        if not sql_text:
            return
        QApplication.clipboard().setText(sql_text)
        self.copy_btn.setText("✓ Copied")
        self.copy_btn.setProperty("copied", True)
        self._repolish(self.copy_btn)
        QTimer.singleShot(1400, self._reset_copy_button)

    def _reset_copy_button(self):
        self.copy_btn.setText("Copy SQL")
        self.copy_btn.setProperty("copied", False)
        self._repolish(self.copy_btn)
