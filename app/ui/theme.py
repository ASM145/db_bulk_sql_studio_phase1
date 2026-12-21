from __future__ import annotations

from pathlib import Path

_ICONS_DIR = Path(__file__).resolve().parent / "icons"
_UP_ICON = (_ICONS_DIR / "chevron-up.svg").as_posix()
_DOWN_ICON = (_ICONS_DIR / "chevron-down.svg").as_posix()
_CHECK_ICON = (_ICONS_DIR / "check.svg").as_posix()

UI_FONT_FAMILY = '"Segoe UI", "Inter", "Roboto", "Helvetica Neue", Arial, sans-serif'
MONO_FONT_FAMILY = '"Cascadia Code", "JetBrains Mono", "Consolas", monospace'


PRIMARY = "#2563EB"
PRIMARY_HOVER = "#1D4ED8"
PRIMARY_SOFT = "#EFF6FF"
INK = "#0F172A"
INK_2 = "#334155"
MUTED = "#64748B"
BORDER = "#E2E8F0"
BORDER_STRONG = "#CBD5E1"
SURFACE = "#FFFFFF"
CANVAS = "#F1F5F9"
CODE_BG = "#0F172A"
DANGER = "#B91C1C"
DANGER_BORDER = "#FECACA"
DANGER_SOFT = "#FEF2F2"
SUCCESS = "#059669"
WARNING = "#B45309"
WARNING_SOFT = "#FFFBEB"
WARNING_BORDER = "#FDE68A"
NEUTRAL_SOFT = "#F8FAFC"
NEUTRAL_HOVER = "#F1F5F9"
CODE_BORDER = "#1E293B"
CODE_TEXT = "#E2E8F0"
WHITE = "#FFFFFF"
SLATE_50 = "#F8FAFC"
SLATE_100 = "#F1F5F9"
SLATE_400 = "#94A3B8"
SLATE_500 = "#64748B"
SELECT_BORDER = "#BFDBFE"
WARNING_ACCENT = "#D97706"
WARNING_BORDER_STRONG = "#FCD34D"
DANGER_HOVER_BORDER = "#FCA5A5"

SQL_SYNTAX = {
    "keyword": "#7DD3FC",
    "function": "#C4B5FD",
    "operator": "#F9A8D4",
    "number": "#FCD34D",
    "string": "#86EFAC",
    "comment": "#94A3B8",
}

CATEGORY_PALETTES = {
    "SELECT": {"accent": PRIMARY, "bg": PRIMARY_SOFT, "border": "#BFDBFE", "text": PRIMARY_HOVER},
    "INSERT": {"accent": SUCCESS, "bg": "#ECFDF5", "border": "#A7F3D0", "text": "#047857"},
    "UPDATE": {"accent": "#D97706", "bg": WARNING_SOFT, "border": WARNING_BORDER, "text": WARNING},
    "DELETE": {"accent": "#DC2626", "bg": DANGER_SOFT, "border": DANGER_BORDER, "text": DANGER},
    "REPORTING": {"accent": "#7C3AED", "bg": "#F5F3FF", "border": "#DDD6FE", "text": "#6D28D9"},
    "RECONCILIATION": {"accent": "#0891B2", "bg": "#ECFEFF", "border": "#A5F3FC", "text": "#0E7490"},
    "MAINTENANCE": {"accent": "#DB2777", "bg": "#FDF2F8", "border": "#FBCFE8", "text": "#BE185D"},
    "DDL": {"accent": "#0D9488", "bg": "#F0FDFA", "border": "#99F6E4", "text": "#0F766E"},
    "TRANSACTIONS": {"accent": "#4F46E5", "bg": "#EEF2FF", "border": "#C7D2FE", "text": "#4338CA"},
}
FALLBACK_PALETTES = (
    {"accent": "#0284C7", "bg": "#F0F9FF", "border": "#BAE6FD", "text": "#0369A1"},
    {"accent": "#9333EA", "bg": "#FAF5FF", "border": "#E9D5FF", "text": "#7E22CE"},
    {"accent": "#EA580C", "bg": "#FFF7ED", "border": "#FED7AA", "text": "#C2410C"},
    {"accent": "#16A34A", "bg": "#F0FDF4", "border": "#BBF7D0", "text": "#15803D"},
    {"accent": "#C026D3", "bg": "#FDF4FF", "border": "#F5D0FE", "text": "#A21CAF"},
)


def get_category_palette(category):
    key = str(category or "").strip().upper()
    if key in CATEGORY_PALETTES:
        return CATEGORY_PALETTES[key]
    digest = sum(ord(char) for char in key)
    return FALLBACK_PALETTES[digest % len(FALLBACK_PALETTES)]


def badge_style(palette, font_size=10):
    return (
        f"background: {palette['bg']}; color: {palette['text']}; "
        f"border: 1px solid {palette['border']}; border-radius: 4px; "
        f"padding: 2px 8px; font-size: {font_size}px; font-weight: 700; "
        "letter-spacing: 0.4px;"
    )


PIN_BADGE_STYLE = badge_style(CATEGORY_PALETTES["UPDATE"], 10)


def repolish(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def build_global_stylesheet():
    category_rules = []
    for name, palette in CATEGORY_PALETTES.items():
        category_rules.append(
            f'QFrame#detailAccentBar[category="{name}"] '
            f'{{ background: {palette["accent"]}; color: {WHITE}; }}'
        )
    return f"""
        * {{
            color: {INK};
            font-family: {UI_FONT_FAMILY};
            font-size: 13px;
        }}
        QWidget {{ background: transparent; color: {INK}; }}
        QMainWindow, QDialog {{ background: {CANVAS}; color: {INK}; }}
        QWidget#appCentral {{ background: {CANVAS}; color: {INK}; }}
        QLabel {{ background: transparent; color: {INK}; }}
        QLabel[role="muted"] {{ color: {MUTED}; }}
        QCheckBox, QRadioButton {{ color: {INK_2}; spacing: 8px; background: transparent; }}
        QCheckBox:disabled, QRadioButton:disabled {{ color: {INK_2}; background: transparent; }}
        QToolTip {{
            background: {SURFACE}; color: {INK}; border: 1px solid {BORDER_STRONG};
            padding: 8px;
        }}
        QMenu, QMenuBar {{
            background: {SURFACE}; color: {INK}; border: 1px solid {BORDER_STRONG};
        }}
        QMenu {{ padding: 4px; }}
        QMenu::item {{ background: transparent; color: {INK}; padding: 8px 24px 8px 12px; border-radius: 4px; }}
        QMenu::item:selected {{ background: {PRIMARY_SOFT}; color: {PRIMARY_HOVER}; }}
        QMenuBar::item {{ background: transparent; color: {INK_2}; padding: 8px 12px; }}
        QMenuBar::item:selected {{ background: {PRIMARY_SOFT}; color: {PRIMARY_HOVER}; }}
        QGroupBox {{
            background: {SURFACE}; color: {INK};
            border: 1px solid {BORDER}; border-radius: 8px;
            margin-top: 16px; padding: 16px;
            font-weight: 600;
        }}
        QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 4px 8px; color: {INK_2}; background: {SURFACE}; }}
        QPushButton {{
            background: {SURFACE}; color: {INK_2}; border: 1px solid {BORDER_STRONG};
            border-radius: 6px; min-height: 32px; min-width: 64px; padding: 0 14px;
            font-size: 13px; font-weight: 600;
        }}
        QPushButton:hover {{ background: {NEUTRAL_SOFT}; color: {INK_2}; border-color: {BORDER_STRONG}; }}
        QPushButton:pressed {{ background: {PRIMARY_SOFT}; color: {PRIMARY_HOVER}; border-color: {PRIMARY}; }}
        QPushButton:focus {{ background: {SURFACE}; color: {INK_2}; border: 2px solid {PRIMARY}; }}
        QPushButton:disabled {{ color: {INK_2}; background: {CANVAS}; border-color: {BORDER}; }}
        QPushButton[primary="true"] {{ background: {PRIMARY}; color: {SURFACE}; border-color: {PRIMARY}; }}
        QPushButton[primary="true"]:hover {{ background: {PRIMARY_HOVER}; color: {SURFACE}; border-color: {PRIMARY_HOVER}; }}
        QPushButton[primary="true"]:focus {{ background: {PRIMARY}; color: {SURFACE}; border: 2px solid {PRIMARY_HOVER}; }}
        QPushButton[primary="true"]:disabled {{ background: {CANVAS}; color: {INK_2}; border-color: {BORDER}; }}
        QPushButton[danger="true"] {{ background: {SURFACE}; color: {DANGER}; border-color: {DANGER_BORDER}; }}
        QPushButton[danger="true"]:hover {{ background: {DANGER_SOFT}; color: {DANGER}; border-color: {DANGER_BORDER}; }}
        QPushButton[copied="true"] {{ background: {SUCCESS}; color: {INK}; border-color: {SUCCESS}; }}
        QPushButton[pinned="true"] {{ background: {WARNING_SOFT}; color: {WARNING}; border-color: {WARNING_BORDER}; }}
        QLineEdit, QSpinBox, QDateEdit, QTimeEdit, QDateTimeEdit, QComboBox {{
            color: {INK}; background: {SURFACE}; border: 1px solid {BORDER_STRONG};
            border-radius: 6px; min-height: 34px; padding: 4px 12px;
            selection-background-color: {PRIMARY}; selection-color: {SURFACE};
        }}
        QLineEdit:focus, QSpinBox:focus, QDateEdit:focus, QTimeEdit:focus,
        QDateTimeEdit:focus, QComboBox:focus {{ background: {SURFACE}; color: {INK}; border: 1px solid {PRIMARY}; }}
        QLineEdit:disabled, QSpinBox:disabled, QDateEdit:disabled, QTimeEdit:disabled,
        QDateTimeEdit:disabled, QComboBox:disabled {{ background: {SLATE_100}; color: {INK_2}; border-color: {BORDER}; }}
        QLineEdit {{ placeholder-text-color: {MUTED}; }}
        QComboBox {{ padding: 4px 12px; min-height: 34px; }}
        QComboBox QLineEdit {{ color: {INK}; border: none; padding: 4px; margin: 4px; min-height: 0; background: transparent; }}
        QComboBox::drop-down {{ width: 32px; border: none; background: transparent; }}
        QComboBox::down-arrow {{
            image: url({_DOWN_ICON});
            width: 12px;
            height: 12px;
        }}
        QSpinBox {{
            padding: 4px 30px 4px 12px;
        }}
        QSpinBox::up-button {{
            subcontrol-origin: border;
            subcontrol-position: top right;
            width: 26px;
            border-left: 1px solid {BORDER};
            border-bottom: 1px solid {BORDER};
            border-top-right-radius: 6px;
            background: {SLATE_50};
        }}
        QSpinBox::up-button:hover {{
            background: {PRIMARY_SOFT};
        }}
        QSpinBox::up-button:pressed {{
            background: {SELECT_BORDER};
        }}
        QSpinBox::down-button {{
            subcontrol-origin: border;
            subcontrol-position: bottom right;
            width: 26px;
            border-left: 1px solid {BORDER};
            border-bottom-right-radius: 6px;
            background: {SLATE_50};
        }}
        QSpinBox::down-button:hover {{
            background: {PRIMARY_SOFT};
        }}
        QSpinBox::down-button:pressed {{
            background: {SELECT_BORDER};
        }}
        QSpinBox::up-arrow {{
            image: url({_UP_ICON});
            width: 11px;
            height: 11px;
        }}
        QSpinBox::down-arrow {{
            image: url({_DOWN_ICON});
            width: 11px;
            height: 11px;
        }}
        QComboBox QAbstractItemView {{
            background: {SURFACE}; color: {INK}; border: 1px solid {BORDER_STRONG};
            padding: 4px; outline: none; selection-background-color: {PRIMARY_SOFT};
            selection-color: {PRIMARY_HOVER};
        }}
        QComboBox QAbstractItemView::item {{ background: {SURFACE}; color: {INK}; min-height: 32px; padding: 4px 12px; border-radius: 4px; }}
        QComboBox QAbstractItemView::item:hover {{ background: {NEUTRAL_HOVER}; color: {INK}; }}
        QComboBox QAbstractItemView::item:selected {{ background: {PRIMARY_SOFT}; color: {PRIMARY_HOVER}; }}
        QTabWidget::pane {{ background: {CANVAS}; color: {INK}; border: none; top: -1px; }}
        QTabBar::tab {{ color: {INK_2}; background: transparent; padding: 8px 16px; border: none; border-bottom: 2px solid transparent; }}
        QTabBar::tab:selected {{ color: {PRIMARY_HOVER}; border-bottom: 2px solid {PRIMARY}; font-weight: 700; }}
        QTabBar::tab:hover:!selected {{ color: {INK_2}; background: {NEUTRAL_SOFT}; }}
        QTableWidget, QTreeWidget, QListWidget, QTableView, QTreeView, QListView {{
            background: {SURFACE}; color: {INK}; border: 1px solid {BORDER};
            border-radius: 6px; gridline-color: transparent;
            selection-background-color: {PRIMARY_SOFT}; selection-color: {PRIMARY_HOVER};
        }}
        QTableWidget::item, QTreeWidget::item, QListWidget::item,
        QTableView::item, QTreeView::item, QListView::item {{ background: {SURFACE}; color: {INK}; min-height: 36px; padding: 4px 8px; border-bottom: 1px solid {BORDER}; }}
        QTableWidget::item:selected, QTreeWidget::item:selected, QListWidget::item:selected,
        QTableView::item:selected, QTreeView::item:selected, QListView::item:selected {{
            background: {PRIMARY_SOFT}; color: {PRIMARY_HOVER};
        }}
        QTableWidget::item:hover, QTreeWidget::item:hover, QListWidget::item:hover,
        QTableView::item:hover, QTreeView::item:hover, QListView::item:hover {{
            background: {NEUTRAL_SOFT}; color: {INK};
        }}
        QHeaderView::section {{
            background: {NEUTRAL_SOFT}; color: {INK_2}; border: none;
            border-bottom: 1px solid {BORDER}; padding: 8px 12px; font-size: 12px; font-weight: 700;
        }}
        QTableCornerButton::section {{ background: {NEUTRAL_SOFT}; color: {INK_2}; border: none; }}
        QTextEdit, QPlainTextEdit {{
            background: {SURFACE}; color: {INK}; border: 1px solid {BORDER};
            border-radius: 6px; padding: 8px; selection-background-color: {PRIMARY};
            selection-color: {SURFACE};
        }}
        QTextEdit#sqlRefCodeView, QTextEdit#sqlEditorInput, QTextEdit#sqlHistoryCodeView,
        QTextEdit#individualSqlOutput, QTextEdit#bulkSqlOutput, QTextEdit#verificationSqlOutput {{
            background: {CODE_BG}; color: {CODE_TEXT}; border: 1px solid {CODE_BORDER};
            border-radius: 6px; padding: 12px; selection-background-color: {PRIMARY};
            selection-color: {SURFACE}; font-family: {MONO_FONT_FAMILY};
        }}
        QPlainTextEdit#sqlExpressionEditor, QTextEdit#sqlExpressionEditor {{
            background: {CODE_BG}; color: {CODE_TEXT}; border: 1px solid {CODE_BORDER};
            border-radius: 6px; padding: 6px 8px; selection-background-color: {PRIMARY};
            selection-color: {SURFACE}; font-family: {MONO_FONT_FAMILY}; font-size: 12px;
        }}
        QFrame[card="true"] {{ background: {SURFACE}; color: {INK}; border: 1px solid {BORDER}; border-radius: 8px; }}
        QStatusBar {{ background: {SURFACE}; color: {INK_2}; border-top: 1px solid {BORDER}; }}
        QToolButton {{ background: {SURFACE}; color: {INK_2}; border: 1px solid {BORDER_STRONG}; border-radius: 6px; padding: 4px 8px; }}
        QToolButton:hover {{ background: {NEUTRAL_SOFT}; color: {INK}; border-color: {BORDER_STRONG}; }}
        QToolButton:disabled {{ background: {SLATE_100}; color: {INK_2}; border-color: {BORDER}; }}
        QProgressBar {{ background: {SLATE_100}; color: {INK}; border: 1px solid {BORDER}; border-radius: 4px; text-align: center; }}
        QProgressBar::chunk {{ background: {PRIMARY}; color: {SURFACE}; border-radius: 3px; }}
        QCalendarWidget QWidget {{ background: {SURFACE}; color: {INK}; }}
        QCalendarWidget QToolButton {{ background: {SURFACE}; color: {INK_2}; }}
        QCalendarWidget QAbstractItemView {{ background: {SURFACE}; color: {INK}; selection-background-color: {PRIMARY}; selection-color: {SURFACE}; }}
        QMessageBox, QInputDialog {{ background: {SURFACE}; color: {INK}; }}
        QMessageBox QLabel, QInputDialog QLabel {{ background: transparent; color: {INK}; }}
        QScrollBar:vertical, QScrollBar:horizontal {{ background: transparent; color: {MUTED}; border: none; width: 8px; height: 8px; margin: 0; }}
        QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {BORDER_STRONG}; color: {INK_2}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
        QScrollBar::handle:hover {{ background: {MUTED}; color: {SURFACE}; }}
        QScrollBar::add-line, QScrollBar::sub-line {{ background: transparent; color: {MUTED}; width: 0; height: 0; border: none; }}
        QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; color: {INK}; }}
        QCheckBox::indicator, QRadioButton::indicator,
        QTreeWidget::indicator, QTreeView::indicator,
        QTableWidget::indicator, QTableView::indicator {{
            width: 16px;
            height: 16px;
            border: 1.5px solid {MUTED};
            border-radius: 4px;
            background: {SURFACE};
            color: {INK};
        }}
        QCheckBox::indicator:hover, QRadioButton::indicator:hover,
        QTreeWidget::indicator:hover, QTreeView::indicator:hover,
        QTableWidget::indicator:hover, QTableView::indicator:hover {{
            border-color: {PRIMARY};
            background: {PRIMARY_SOFT};
        }}
        QCheckBox::indicator:checked, QRadioButton::indicator:checked,
        QTreeWidget::indicator:checked, QTreeView::indicator:checked,
        QTableWidget::indicator:checked, QTableView::indicator:checked {{
            background: {PRIMARY};
            color: {SURFACE};
            border-color: {PRIMARY};
            image: url({_CHECK_ICON});
        }}
        QCheckBox::indicator:disabled, QRadioButton::indicator:disabled,
        QTreeWidget::indicator:disabled, QTreeView::indicator:disabled,
        QTableWidget::indicator:disabled, QTableView::indicator:disabled {{
            background: {SLATE_100};
            color: {MUTED};
            border-color: {BORDER_STRONG};
        }}
        {''.join(category_rules)}
    """
