
from PySide6.QtCore import Qt, QSettings, QThread
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QGridLayout, QLineEdit, QSpinBox, QComboBox,
    QPushButton, QLabel, QTreeWidget, QTreeWidgetItem,
    QTableWidget, QTableWidgetItem, QGroupBox, QFrame, QSizePolicy,
    QMessageBox, QSplitter, QHeaderView, QTabWidget, QScrollArea,
    QFileDialog, QAbstractItemView, QInputDialog, QDialog, QTextEdit, QCheckBox
)

from app.db_service import ConnectionSettings
from app.services.metadata_service import MetadataService, LIVE_ENGINES
from app.dialects import default_registry, get_dialect
from app.excel_service import ExcelService
from app.query_builder_tab import QueryBuilderTab
from app.schema import SchemaCatalog, SchemaImporter
from app.services.history_service import HistoryService
from app.services.template_service import TemplateService
from app.mapping.mapping_service import MappingService
from app.services.connection_service import ConnectionPreferences
from app.sql_reference_tab import SqlReferenceTab
from app.ui.widgets import SearchableComboBox, SmoothScrollPage
from app.ui.workers import FileLoadWorker


class MainWindow(QMainWindow):

    def __init__(self):
        super().__init__()

        self.setWindowTitle("DB Bulk SQL Studio V2.0 — Multi-Database Edition")
        self.resize(1280, 820)

        self.db = MetadataService()
        self.excel = ExcelService()
        self._file_thread = None
        self._file_worker = None
        self._preview_thread = None
        self._preview_worker = None
        self._pending_preview = None
        self._initial_preview = None
        self.schema_catalog = SchemaCatalog()
        self.settings = QSettings("Local", "DB Bulk SQL Studio")

        self.query_builder = QueryBuilderTab(self.db, self.excel, self.schema_catalog)
        self.history = self.query_builder.history
        self.history.store_sql = self.settings.value("history/store_sql", False, type=bool)
        self.history.retention = self.settings.value("history/retention", 200, type=int)
        self.templates = TemplateService(
            __import__("pathlib").Path.home() / ".db_bulk_sql_studio"
        )
        self.connection_preferences = ConnectionPreferences()

        self._build_ui()

    # -------------------------------------------------
    # MAIN UI
    # -------------------------------------------------

    def _build_ui(self):

        central = QWidget()
        central.setObjectName("appCentral")
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setMovable(False)

        self._build_database_tab()
        self._build_excel_tab()
        self._build_history_tab()
        self._build_templates_tab()
        self.tabs.addTab(self.query_builder, "Query Builder")

        self.tabs.addTab(SmoothScrollPage(self.database_tab), "Database Explorer")
        self.tabs.addTab(SmoothScrollPage(self.excel_tab), "Excel Preview")
        self.tabs.addTab(self.history_tab, "Query History")
        self.tabs.addTab(SmoothScrollPage(self.templates_tab), "Task Templates")
        self.sql_reference_tab = SqlReferenceTab()
        self.tabs.addTab(self.sql_reference_tab, "SQL Reference")
        self.tabs.currentChanged.connect(
            lambda index: self.refresh_history()
            if self.tabs.widget(index) is self.history_tab else None
        )

        root.addWidget(self.tabs)

        self.setCentralWidget(central)

    # -------------------------------------------------
    # DATABASE TAB
    # -------------------------------------------------

    def _build_database_tab(self):

        self.database_tab = QWidget()
        root = QVBoxLayout(self.database_tab)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        connection_box = QFrame()
        connection_box.setProperty("card", True)
        conn_outer = QVBoxLayout(connection_box)
        conn_outer.setContentsMargins(16, 12, 16, 12)
        conn_outer.setSpacing(10)

        conn_header = QHBoxLayout()
        conn_header.setContentsMargins(0, 0, 0, 0)
        conn_header.setSpacing(12)
        conn_title = QLabel("Live Connection — Metadata Access")
        conn_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #0F172A;")
        self.live_engine_combo = SearchableComboBox()
        for engine in LIVE_ENGINES:
            self.live_engine_combo.addItem(get_dialect(engine).display_name, engine)
        self.live_engine_combo.currentIndexChanged.connect(self.on_live_engine_changed)
        self.status = QLabel("Not connected")
        self.status.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.status.setWordWrap(True)
        self.status.setStyleSheet(
            "background: #F8FAFC; color: #475569; border: 1px solid #E2E8F0; "
            "border-radius: 6px; padding: 4px 10px; font-size: 12px; font-weight: 600;"
        )
        conn_header.addWidget(conn_title)
        conn_header.addWidget(self.live_engine_combo)
        conn_header.addStretch(1)
        conn_header.addWidget(self.status)
        conn_outer.addLayout(conn_header)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)

        self.host = QLineEdit("localhost")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(5432)
        self.port.setMinimumWidth(110)

        self.dbname = QLineEdit()
        self.dbname.setPlaceholderText("Database name; SQLite: path to an existing .db file")
        self.username = QLineEdit()
        self.username.setPlaceholderText("Username")
        self.password = QLineEdit()
        self.password.setPlaceholderText("Password")
        self.password.setEchoMode(QLineEdit.Password)

        self.sslmode = SearchableComboBox()
        self.sslmode.addItems([
            "prefer",
            "require",
            "verify-ca",
            "verify-full",
            "disable"
        ])
        self.sslmode.setMinimumWidth(120)

        def _lbl(text):
            lbl = QLabel(text)
            lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #475569;")
            return lbl

        grid.addWidget(_lbl("Host"), 0, 0)
        grid.addWidget(self.host, 0, 1)
        grid.addWidget(_lbl("Port"), 0, 2)
        grid.addWidget(self.port, 0, 3)
        grid.addWidget(_lbl("Database"), 0, 4)
        grid.addWidget(self.dbname, 0, 5)
        grid.addWidget(_lbl("SSL mode"), 0, 6)
        grid.addWidget(self.sslmode, 0, 7)

        grid.addWidget(_lbl("Username"), 1, 0)
        grid.addWidget(self.username, 1, 1)
        grid.addWidget(_lbl("Password"), 1, 2)
        grid.addWidget(self.password, 1, 3)

        actions_row = QHBoxLayout()
        actions_row.setContentsMargins(0, 0, 0, 0)
        actions_row.setSpacing(8)
        self.save_connection_btn = QPushButton("Save")
        self.load_connection_btn = QPushButton("Load Saved")
        self.clear_connection_btn = QPushButton("Clear Saved")
        self.connect_btn = QPushButton("Connect and discover")
        self.connect_btn.setProperty("primary", True)
        self.save_connection_btn.clicked.connect(self.save_connection_preferences)
        self.load_connection_btn.clicked.connect(self.load_connection_preferences)
        self.clear_connection_btn.clicked.connect(self.clear_connection_preferences)
        self.connect_btn.clicked.connect(self.connect_database)
        actions_row.addWidget(self.save_connection_btn)
        actions_row.addWidget(self.load_connection_btn)
        actions_row.addWidget(self.clear_connection_btn)
        actions_row.addStretch(1)
        actions_row.addWidget(self.connect_btn)
        grid.addLayout(actions_row, 1, 4, 1, 4)

        grid.setColumnStretch(1, 2)
        grid.setColumnStretch(5, 2)
        conn_outer.addLayout(grid)

        # Multi-Database Schema Import & Refresh Bar
        import_box = QFrame()
        import_box.setProperty("card", True)
        import_row = QHBoxLayout(import_box)
        import_row.setContentsMargins(16, 10, 16, 10)
        import_row.setSpacing(10)
        imp_lbl = QLabel("Multi-Database Schema Import (Offline / Metadata Files)")
        imp_lbl.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        self.explorer_engine_combo = SearchableComboBox()
        self.explorer_engine_combo.setMinimumWidth(185)
        self.explorer_engine_combo.addItem("-- Select Engine --", "")
        for dialect in default_registry.list_dialects():
            self.explorer_engine_combo.addItem(dialect.display_name, dialect.engine_id)
        self.explorer_engine_combo.currentIndexChanged.connect(
            lambda: self.query_builder.set_engine(str(self.explorer_engine_combo.currentData() or ""))
        )
        self.import_schema_btn = QPushButton("Import Schema (CSV / XLSX / JSON)")
        self.import_schema_btn.setProperty("primary", True)
        self.import_schema_btn.clicked.connect(self.import_schema_file)
        self.refresh_schema_btn = QPushButton("Refresh Schema")
        self.refresh_schema_btn.clicked.connect(self.refresh_schema_explorer)
        import_row.addWidget(imp_lbl)
        import_row.addStretch(1)
        import_row.addWidget(self.explorer_engine_combo)
        import_row.addWidget(self.import_schema_btn)
        import_row.addWidget(self.refresh_schema_btn)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(10)
        splitter.setChildrenCollapsible(False)

        tree_card = QFrame()
        tree_card.setProperty("card", True)
        tree_card.setMinimumWidth(250)
        tree_layout = QVBoxLayout(tree_card)
        tree_layout.setContentsMargins(12, 12, 12, 12)
        tree_layout.setSpacing(8)
        tree_hdr = QLabel("Database Objects")
        tree_hdr.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        tree_layout.addWidget(tree_hdr)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Schema / Table / View"])
        self.tree.setUniformRowHeights(True)
        self.tree.header().setMinimumSectionSize(120)
        self.tree.itemClicked.connect(self.on_tree_item_clicked)
        tree_layout.addWidget(self.tree, 1)

        columns_card = QFrame()
        columns_card.setProperty("card", True)
        columns_layout = QVBoxLayout(columns_card)
        columns_layout.setContentsMargins(12, 12, 12, 12)
        columns_layout.setSpacing(8)
        columns_hdr = QLabel("Table Columns & Metadata")
        columns_hdr.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        columns_layout.addWidget(columns_hdr)

        self.columns = QTableWidget(0, 7)
        self.columns.setHorizontalHeaderLabels([
            "Column",
            "Position",
            "Data type",
            "Internal type",
            "Nullable",
            "Primary key",
            "Default"
        ])
        self.columns.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.columns.setAlternatingRowColors(True)
        self.columns.setShowGrid(False)
        self.columns.verticalHeader().setDefaultSectionSize(36)
        self.columns.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.columns.verticalHeader().setVisible(False)
        columns_header = self.columns.horizontalHeader()
        columns_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        columns_header.setMinimumSectionSize(88)
        columns_header.setStretchLastSection(True)
        position_header = self.columns.horizontalHeaderItem(1)
        if position_header:
            position_header.setTextAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
        for index in range(self.columns.columnCount()):
            header_item = self.columns.horizontalHeaderItem(index)
            if header_item:
                header_item.setToolTip(header_item.text())
        for column, width in enumerate((190, 75, 145, 115, 85, 95, 230)):
            self.columns.setColumnWidth(column, width)
        columns_layout.addWidget(self.columns, 1)

        splitter.addWidget(tree_card)
        splitter.addWidget(columns_card)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([320, 1020])

        root.addWidget(connection_box)
        root.addWidget(import_box)
        root.addWidget(splitter, 1)
        self.load_connection_preferences()

    def on_live_engine_changed(self, *_args):
        engine = self.live_engine_combo.currentData()
        if not engine:
            return
        dialect = get_dialect(engine)
        self.port.setValue(dialect.default_port or 1)
        sqlite = engine == "sqlite"
        self.port.setSpecialValueText("N/A" if sqlite else "")
        self.host.setEnabled(not sqlite)
        self.port.setEnabled(not sqlite)
        self.username.setEnabled(not sqlite)
        self.password.setEnabled(not sqlite)
        self.sslmode.setEnabled(engine not in ("sqlite", "sqlserver"))
        self.sslmode.setToolTip("SQL Server encryption is configured by the server/driver." if engine == "sqlserver" else "Connection TLS mode")
        if hasattr(self, "explorer_engine_combo"):
            index = self.explorer_engine_combo.findData(engine)
            if index >= 0:
                self.explorer_engine_combo.setCurrentIndex(index)

    def _connection_preference_values(self):
        return {
            "engine_id": self.live_engine_combo.currentData(), "host": self.host.text(), "port": self.port.value(),
            "dbname": self.dbname.text(), "user": self.username.text(),
            "sslmode": self.sslmode.currentText(), "connect_timeout": 8,
        }

    def save_connection_preferences(self):
        try:
            self.connection_preferences.save(self._connection_preference_values())
            QMessageBox.information(self, "Connection saved", "Saved connection details. The password was not saved.")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Save failed", f"Could not save connection details: {exc}")

    def load_connection_preferences(self, show_errors=True):
        try:
            values = self.connection_preferences.load()
            if not values:
                return
            engine = values.get("engine_id", "postgresql")
            index = self.live_engine_combo.findData(engine)
            if index >= 0:
                self.live_engine_combo.setCurrentIndex(index)
            self.host.setText(str(values.get("host", self.host.text())))
            self.port.setValue(int(values.get("port", self.port.value())))
            self.dbname.setText(str(values.get("dbname", self.dbname.text())))
            self.username.setText(str(values.get("user", self.username.text())))
            index = self.sslmode.findText(str(values.get("sslmode", self.sslmode.currentText())))
            if index >= 0:
                self.sslmode.setCurrentIndex(index)
            self.password.clear()
        except (OSError, ValueError, TypeError) as exc:
            if show_errors:
                QMessageBox.warning(self, "Load failed", f"Could not load saved connection details: {exc}")

    def clear_connection_preferences(self):
        try:
            self.connection_preferences.clear()
            QMessageBox.information(self, "Saved connection cleared", "Saved non-sensitive connection details were removed.")
        except OSError as exc:
            QMessageBox.warning(self, "Clear failed", f"Could not clear saved connection details: {exc}")

    def connect_database(self):

        engine_id = self.live_engine_combo.currentData()
        settings = ConnectionSettings(
            host=self.host.text(),
            port=self.port.value(),
            dbname=self.dbname.text(),
            user=self.username.text(),
            password=self.password.text(),
            sslmode=self.sslmode.currentText(),
            engine_id=engine_id,
        )

        if not settings.dbname.strip() or (engine_id != "sqlite" and not all([settings.host.strip(), settings.user.strip()])):
            QMessageBox.warning(self, "Missing details", "SQLite requires a database file path; other engines require host, database and username.")
            return

        self.connect_btn.setEnabled(False)

        self.status.setText(
            "Connecting and reading database metadata..."
        )

        try:

            info = self.db.connect(settings)
            if self.schema_catalog.tables:
                self.schema_catalog.clear()
                self.query_builder.mapping.clear()
                self.query_builder.target_columns.clear()
            self.query_builder.set_engine(engine_id)
            idx = self.explorer_engine_combo.findData(engine_id)
            if idx >= 0:
                self.explorer_engine_combo.setCurrentIndex(idx)
            schemas = self.db.get_schemas()
            self.query_builder.set_schemas(schemas)

            self.tree.clear()
            self.columns.setRowCount(0)

            for schema in schemas:

                schema_item = QTreeWidgetItem([schema])

                schema_item.setData(
                    0,
                    Qt.ItemDataRole.UserRole,
                    ("schema", schema, None)
                )

                self.tree.addTopLevelItem(schema_item)

            self.status.setText(
                f"Connected: {info.get('database_name')} | "
                f"User: {info.get('database_user')} | "
                f"{get_dialect(engine_id).display_name}: {info.get('server_version')} | "
                f"Visible schemas: {len(schemas)}"
            )

            self.password.clear()

        except Exception as exc:

            self.status.setText("Connection failed.")

            QMessageBox.critical(
                self,
                "Database connection failed",
                "Connection failed. Check the host, database, username, password, and SSL settings. Details were omitted to protect credentials."
            )

        finally:

            self.connect_btn.setEnabled(True)

    def import_schema_file(self):
        engine_id = str(self.explorer_engine_combo.currentData() or self.query_builder.selected_engine_id() or "").strip()
        if not engine_id:
            QMessageBox.warning(self, "Database engine required", "Select a target database engine before importing schema metadata.")
            return
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Import Schema Metadata",
            "",
            "Schema Files (*.csv *.xlsx *.json)",
        )
        if not file_path:
            return
        try:
            tables = SchemaImporter.import_file(file_path, engine_id)
            self.schema_catalog.set_engine(engine_id, clear_on_change=True)
            for table in tables:
                self.schema_catalog.add_table(table)
            self.query_builder.set_engine(engine_id)
            self.refresh_schema_explorer()
            dialect = get_dialect(engine_id)
            self.status.setText(
                f"Imported {len(tables)} {dialect.display_name} table(s) from {__import__('pathlib').Path(file_path).name} (unverified file metadata)"
            )
        except Exception as exc:
            QMessageBox.critical(self, "Schema import failed", str(exc))

    def refresh_schema_explorer(self):
        if self.schema_catalog.tables:
            schemas = self.schema_catalog.get_schemas()
            self.tree.clear()
            self.columns.setRowCount(0)
            for schema in schemas:
                schema_item = QTreeWidgetItem([schema])
                schema_item.setData(0, Qt.ItemDataRole.UserRole, ("schema", schema, None))
                self.tree.addTopLevelItem(schema_item)
            self.query_builder.refresh_from_catalog()
            return
        if getattr(self.db, "_conn", None) and not self.db._conn.closed:
            schemas = self.db.get_schemas()
            self.query_builder.set_schemas(schemas)
            self.tree.clear()
            self.columns.setRowCount(0)
            for schema in schemas:
                schema_item = QTreeWidgetItem([schema])
                schema_item.setData(0, Qt.ItemDataRole.UserRole, ("schema", schema, None))
                self.tree.addTopLevelItem(schema_item)

    def on_tree_item_clicked(self, item, column):

        data = item.data(
            0,
            Qt.ItemDataRole.UserRole
        )

        if not data:
            return

        kind, schema, table = data

        try:

            if kind == "schema":

                item.takeChildren()
                tables = self.schema_catalog.get_tables(schema) or (
                    self.db.get_tables(schema)
                    if getattr(self.db, "_conn", None) and not self.db._conn.closed
                    else []
                )
                for obj in tables:

                    child = QTreeWidgetItem([
                        f"{obj['table_name']} ({obj['table_type']})"
                    ])

                    child.setData(
                        0,
                        Qt.ItemDataRole.UserRole,
                        ("table", schema, obj["table_name"])
                    )

                    item.addChild(child)

                item.setExpanded(True)

            elif kind == "table":

                rows = self.schema_catalog.get_columns(schema, table) or (
                    self.db.get_columns(schema, table)
                    if getattr(self.db, "_conn", None) and not self.db._conn.closed
                    else []
                )

                self.columns.setRowCount(len(rows))

                for r, row in enumerate(rows):

                    values = [
                        row["column_name"],
                        row["ordinal_position"],
                        row["data_type"],
                        row["udt_name"],
                        row["is_nullable"],
                        row["is_primary_key"],
                        row["column_default"] or ""
                    ]

                    for c, value in enumerate(values):
                        cell = QTableWidgetItem(str(value))
                        if c == 1:
                            cell.setTextAlignment(
                                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                            )
                        if c == 6 and value:
                            cell.setToolTip(str(value))
                        self.columns.setItem(r, c, cell)

                self.status.setText(
                    f"{schema}.{table} — "
                    f"{len(rows)} visible columns"
                )

        except Exception as exc:

            QMessageBox.critical(
                self,
                "Metadata read failed",
                str(exc)
            )

    # -------------------------------------------------
    # EXCEL TAB
    # -------------------------------------------------

    def _build_excel_tab(self):

        self.excel_tab = QWidget()
        root = QVBoxLayout(self.excel_tab)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        file_box = QFrame()
        file_box.setProperty("card", True)
        file_layout = QVBoxLayout(file_box)
        file_layout.setContentsMargins(16, 14, 16, 14)
        file_layout.setSpacing(10)

        file_row = QHBoxLayout()
        file_row.setContentsMargins(0, 0, 0, 0)
        file_row.setSpacing(10)

        excel_title = QLabel("Excel Workbook")
        excel_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #0F172A;")
        self.file_path_label = QLabel("No Excel file selected")
        self.file_path_label.setWordWrap(True)
        self.file_path_label.setStyleSheet(
            "background: #F8FAFC; color: #475569; border: 1px solid #E2E8F0; "
            "border-radius: 6px; padding: 6px 10px; font-size: 12px;"
        )

        self.browse_btn = QPushButton("Select Excel / TSV / CSV")
        self.browse_btn.setProperty("primary", True)
        self.browse_btn.clicked.connect(self.select_excel_file)

        self.paste_tsv_btn = QPushButton("Paste Clipboard (WPS / TSV)")
        self.paste_tsv_btn.clicked.connect(self.paste_clipboard_data)

        self.clear_excel_btn = QPushButton("Clear")
        self.clear_excel_btn.setProperty("danger", True)
        self.clear_excel_btn.clicked.connect(self.clear_excel)

        file_row.addWidget(excel_title)
        file_row.addWidget(self.file_path_label, 1)
        file_row.addWidget(self.browse_btn)
        file_row.addWidget(self.paste_tsv_btn)
        file_row.addWidget(self.clear_excel_btn)
        file_layout.addLayout(file_row)

        sheet_row = QHBoxLayout()
        sheet_row.setContentsMargins(0, 0, 0, 0)
        sheet_row.setSpacing(10)

        ws_lbl = QLabel("Worksheet")
        ws_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #475569;")
        sheet_row.addWidget(ws_lbl)

        self.sheet_combo = SearchableComboBox()
        self.sheet_combo.setEnabled(False)
        self.sheet_combo.currentTextChanged.connect(self.preview_selected_sheet)
        sheet_row.addWidget(self.sheet_combo, 1)

        limit_lbl = QLabel("Preview limit")
        limit_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #475569;")
        sheet_row.addWidget(limit_lbl)

        self.preview_limit = QSpinBox()
        self.preview_limit.setRange(1, 10000)
        self.preview_limit.setValue(100)
        self.preview_limit.setMinimumWidth(115)
        self.preview_limit.valueChanged.connect(self.preview_selected_sheet)
        sheet_row.addWidget(self.preview_limit)

        self.refresh_preview_btn = QPushButton("Refresh preview")
        self.refresh_preview_btn.clicked.connect(self.preview_selected_sheet)
        sheet_row.addWidget(self.refresh_preview_btn)
        self.csv_encoding_combo = SearchableComboBox()
        for label, value in (("UTF-8", "utf-8-sig"), ("Windows-1252", "cp1252"), ("Latin-1", "latin-1")):
            self.csv_encoding_combo.addItem(label, value)
        self.csv_delimiter_combo = SearchableComboBox()
        for label, value in (("Auto delimiter", ""), ("Comma", ","), ("Tab", "\t"), ("Semicolon", ";"), ("Pipe", "|")):
            self.csv_delimiter_combo.addItem(label, value)
        sheet_row.addWidget(self.csv_encoding_combo)
        sheet_row.addWidget(self.csv_delimiter_combo)
        file_layout.addLayout(sheet_row)

        info_bar = QFrame()
        info_bar.setStyleSheet(
            "background: #EFF6FF; border: 1px solid #BFDBFE; border-radius: 6px;"
        )
        info_layout = QHBoxLayout(info_bar)
        info_layout.setContentsMargins(12, 8, 12, 8)
        self.excel_info = QLabel("Select an Excel workbook to begin.")
        self.excel_info.setWordWrap(True)
        self.excel_info.setStyleSheet("color: #1E40AF; font-size: 12px; font-weight: 600;")
        self.excel_info.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        info_layout.addWidget(self.excel_info)

        table_card = QFrame()
        table_card.setProperty("card", True)
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(12, 12, 12, 12)
        self.excel_table = QTableWidget()
        self.excel_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.excel_table.setAlternatingRowColors(True)
        self.excel_table.setShowGrid(False)
        self.excel_table.verticalHeader().setDefaultSectionSize(36)
        self.excel_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.excel_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.excel_table.horizontalHeader().setStretchLastSection(True)
        self.excel_table.horizontalHeader().setMinimumSectionSize(88)
        self.excel_table.verticalHeader().setVisible(False)
        table_layout.addWidget(self.excel_table)

        root.addWidget(file_box)
        root.addWidget(info_bar)
        root.addWidget(table_card, 1)

    def select_excel_file(self):
        if self.query_builder._generation_thread is not None:
            QMessageBox.information(self, "Generation in progress", "Wait for or cancel SQL generation before changing the workbook.")
            return
        if self._file_thread is not None:
            return
        file_path, _ = QFileDialog.getOpenFileName(self, "Select Excel, TSV, or CSV file", "", "Spreadsheet / Delimited (*.xlsx *.tsv *.csv)")
        if not file_path:
            return
        self._file_thread = QThread(self)
        self._file_worker = FileLoadWorker(ExcelService(), file_path, self.preview_limit.value(), self.csv_encoding_combo.currentData(), self.csv_delimiter_combo.currentData() or None)
        self._file_worker.moveToThread(self._file_thread)
        self._file_thread.started.connect(self._file_worker.run)
        self._file_worker.finished.connect(self._on_file_loaded)
        self._file_worker.failed.connect(self._on_file_failed)
        self._file_worker.finished.connect(self._file_thread.quit, Qt.ConnectionType.DirectConnection)
        self._file_worker.failed.connect(self._file_thread.quit, Qt.ConnectionType.DirectConnection)
        self._file_thread.finished.connect(self._file_worker.deleteLater, Qt.ConnectionType.DirectConnection)
        self._file_thread.finished.connect(self._file_thread.deleteLater)
        self._file_thread.finished.connect(self._clear_file_thread)
        self.browse_btn.setEnabled(False)
        self.file_path_label.setText("Loading spreadsheet...")
        self._file_thread.start()

    def _clear_file_thread(self):
        self._file_thread = None
        self._file_worker = None
        self.browse_btn.setEnabled(True)

    def _on_file_failed(self, message):
        self.file_path_label.setText(str(self.excel.file_path) if self.excel.file_path else "No Excel file selected")
        QMessageBox.critical(self, "Excel file error", message)

    def _on_file_loaded(self, service, file_path, preview):
        self.excel.close()
        self.excel = service
        self.query_builder.excel = service
        self._initial_preview = preview
        self.query_builder.refresh_workbook()
        self.file_path_label.setText(file_path)
        sheet_names = service.get_sheet_names()
        self.sheet_combo.blockSignals(True)
        self.sheet_combo.clear()
        self.sheet_combo.addItems(sheet_names)
        self.sheet_combo.setEnabled(bool(sheet_names))
        self.sheet_combo.blockSignals(False)
        if sheet_names:
            self.preview_selected_sheet(self.sheet_combo.currentText())
        else:
            self.excel_table.clear()
            self.excel_table.setRowCount(0)
            self.excel_table.setColumnCount(0)
            self.excel_info.setText("The workbook does not contain worksheets.")

    def preview_selected_sheet(self, *args):

        if not self.excel.is_loaded:
            return

        sheet_name = self.sheet_combo.currentText()

        if not sheet_name:
            return

        try:

            if self._initial_preview and self._initial_preview.get("sheet_name") == sheet_name and self._initial_preview.get("limit", self.preview_limit.value()) == self.preview_limit.value():
                result = self._initial_preview
                self._initial_preview = None
            elif self.excel.file_path and self.excel.workbook is not None:
                self._queue_sheet_preview(sheet_name)
                return
            else:
                result = self.excel.preview_sheet(sheet_name, self.preview_limit.value())

            headers = result["headers"]
            rows = result["rows"]

            self.excel_table.clear()
            self.excel_table.setColumnCount(len(headers))
            self.excel_table.setRowCount(len(rows))

            self.excel_table.setHorizontalHeaderLabels(
                headers
            )
            for column_index, header in enumerate(headers):
                self.excel_table.setColumnWidth(
                    column_index, max(110, min(220, len(header) * 8 + 28))
                )
                header_item = self.excel_table.horizontalHeaderItem(column_index)
                if header_item:
                    header_item.setToolTip(header)

            for row_index, row in enumerate(rows):

                for column_index, value in enumerate(row):

                    display_value = (
                        "" if value is None else str(value)
                    )

                    cell = QTableWidgetItem(display_value)
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        cell.setTextAlignment(
                            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                        )

                    self.excel_table.setItem(
                        row_index,
                        column_index,
                        cell
                    )
                    cell.setToolTip(display_value)

            self.excel_info.setText(
                f"Worksheet: {sheet_name} | "
                f"Total data rows: {result['total_data_rows']} | "
                f"Rows displayed: {result['preview_rows']} | "
                f"Columns: {len(headers)}"
            )

        except Exception as exc:

            QMessageBox.critical(
                self,
                "Excel preview failed",
                str(exc)
            )

    def _queue_sheet_preview(self, sheet):
        request = (str(self.excel.file_path), sheet, self.preview_limit.value())
        if self._preview_thread is not None:
            if self._preview_worker and (self._preview_worker.path, self._preview_worker.sheet, self._preview_worker.limit) != request:
                self._pending_preview = request
            return
        self._pending_preview = None
        self._preview_thread = QThread(self)
        self._preview_worker = SheetPreviewWorker(*request)
        self._preview_worker.moveToThread(self._preview_thread)
        self._preview_thread.started.connect(self._preview_worker.run)
        self._preview_worker.finished.connect(self._on_sheet_preview)
        self._preview_worker.failed.connect(self._on_sheet_preview_failed)
        self._preview_worker.finished.connect(self._preview_thread.quit, Qt.ConnectionType.DirectConnection)
        self._preview_worker.failed.connect(self._preview_thread.quit, Qt.ConnectionType.DirectConnection)
        self._preview_thread.finished.connect(self._preview_worker.deleteLater, Qt.ConnectionType.DirectConnection)
        self._preview_thread.finished.connect(self._preview_thread.deleteLater)
        self._preview_thread.finished.connect(self._clear_preview_thread)
        self.excel_info.setText(f"Loading preview for {sheet}...")
        self._preview_thread.start()

    def _clear_preview_thread(self):
        self._preview_thread = None
        self._preview_worker = None
        if self._pending_preview and self.excel.file_path and str(self.excel.file_path) == self._pending_preview[0] and self.sheet_combo.currentText() == self._pending_preview[1]:
            self.preview_selected_sheet()
        self._pending_preview = None

    def _on_sheet_preview(self, path, preview):
        if not self.excel.file_path or str(self.excel.file_path) != path or preview.get("sheet_name") != self.sheet_combo.currentText():
            return
        if self._pending_preview:
            return
        self._initial_preview = preview
        self.preview_selected_sheet()

    def _on_sheet_preview_failed(self, message):
        if self.excel.file_path and self._preview_worker and str(self.excel.file_path) == self._preview_worker.path:
            QMessageBox.critical(self, "Excel preview failed", message)

    def paste_clipboard_data(self):
        if self.query_builder._generation_thread is not None or self._file_thread is not None:
            QMessageBox.information(self, "Workbook busy", "Wait for the current workbook operation before changing it.")
            return
        from PySide6.QtWidgets import QApplication
        text = QApplication.clipboard().text()
        if not text or not text.strip():
            QMessageBox.information(self, "Clipboard empty", "Copy table rows from WPS Office or Excel first.")
            return
        try:
            sheet_names = self.excel.load_delimited_text(text, sheet_name="Clipboard")
            self._pending_preview = None
            self._initial_preview = None
            self.query_builder.refresh_workbook()
            self.file_path_label.setText("Clipboard (WPS / TSV)")
            self.sheet_combo.blockSignals(True)
            self.sheet_combo.clear()
            self.sheet_combo.addItems(sheet_names)
            self.sheet_combo.setEnabled(bool(sheet_names))
            self.sheet_combo.blockSignals(False)
            if sheet_names:
                self.preview_selected_sheet(self.sheet_combo.currentText())
        except Exception as exc:
            QMessageBox.critical(self, "Clipboard parse failed", str(exc))

    def clear_excel(self):
        if self.query_builder._generation_thread is not None or self._file_thread is not None:
            QMessageBox.information(self, "Workbook busy", "Wait for the current workbook operation before clearing it.")
            return

        self._pending_preview = None
        self._initial_preview = None
        self.excel.close()

        self.file_path_label.setText(
            "No Excel file selected"
        )

        self.sheet_combo.blockSignals(True)
        self.sheet_combo.clear()
        self.sheet_combo.setEnabled(False)
        self.sheet_combo.blockSignals(False)

        self.excel_table.clear()
        self.excel_table.setRowCount(0)
        self.excel_table.setColumnCount(0)

        self.excel_info.setText(
            "Select an Excel workbook to begin."
        )

        self.query_builder.clear_workbook()

    def _build_history_tab(self):
        self.history_tab = QWidget()
        self._history_entries = []
        self._history_visible_limit = 5

        root = QVBoxLayout(self.history_tab)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # Header card
        header_card = QFrame()
        header_card.setProperty("card", True)
        header_layout = QHBoxLayout(header_card)
        header_layout.setContentsMargins(16, 14, 16, 14)
        header_layout.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(4)
        title_lbl = QLabel("Query Activity Timeline")
        title_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #0F172A;")
        sub_lbl = QLabel("Recent SQL generation activity. Showing the last 5 runs by default.")
        sub_lbl.setStyleSheet("font-size: 12px; color: #64748B;")
        title_col.addWidget(title_lbl)
        title_col.addWidget(sub_lbl)
        header_layout.addLayout(title_col, 1)

        pill_style = (
            "background: #F8FAFC; color: #334155; border: 1px solid #E2E8F0; "
            "border-radius: 6px; padding: 5px 10px; font-size: 12px; font-weight: 600;"
        )
        self.history_total_lbl = QLabel("0 Runs")
        self.history_total_lbl.setStyleSheet(pill_style)
        self.history_success_lbl = QLabel("0 Generated")
        self.history_success_lbl.setStyleSheet(
            "background: #ECFDF5; color: #047857; border: 1px solid #A7F3D0; "
            "border-radius: 6px; padding: 5px 10px; font-size: 12px; font-weight: 600;"
        )
        self.history_blocked_lbl = QLabel("0 Blocked")
        self.history_blocked_lbl.setStyleSheet(
            "background: #FEF2F2; color: #B91C1C; border: 1px solid #FECACA; "
            "border-radius: 6px; padding: 5px 10px; font-size: 12px; font-weight: 600;"
        )

        refresh_btn = QPushButton("Refresh history")
        refresh_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        refresh_btn.clicked.connect(self.refresh_history)

        header_layout.addWidget(self.history_total_lbl)
        header_layout.addWidget(self.history_success_lbl)
        header_layout.addWidget(self.history_blocked_lbl)
        header_layout.addWidget(refresh_btn)
        root.addWidget(header_card)

        privacy_card = QFrame()
        privacy_card.setProperty("card", True)
        privacy_layout = QHBoxLayout(privacy_card)
        privacy_layout.setContentsMargins(14, 10, 14, 10)
        self.history_store_sql = QCheckBox("Store generated SQL (may contain spreadsheet values)")
        self.history_store_sql.setChecked(self.history.store_sql)
        self.history_store_sql.toggled.connect(self.on_history_store_changed)
        self.history_retention = QSpinBox()
        self.history_retention.setRange(1, 1000)
        self.history_retention.setValue(self.history.retention)
        self.history_retention.valueChanged.connect(self.on_history_retention_changed)
        redact_btn = QPushButton("Redact saved SQL")
        redact_btn.clicked.connect(self.redact_history_sql)
        clear_btn = QPushButton("Clear history")
        clear_btn.clicked.connect(self.clear_history)
        privacy_layout.addWidget(self.history_store_sql)
        privacy_layout.addWidget(QLabel("Keep entries"))
        privacy_layout.addWidget(self.history_retention)
        privacy_layout.addStretch(1)
        privacy_layout.addWidget(redact_btn)
        privacy_layout.addWidget(clear_btn)
        root.addWidget(privacy_card)

        # Filter bar
        filter_card = QFrame()
        filter_card.setProperty("card", True)
        filter_layout = QHBoxLayout(filter_card)
        filter_layout.setContentsMargins(14, 10, 14, 10)
        filter_layout.setSpacing(10)

        self.history_search = QLineEdit()
        self.history_search.setPlaceholderText("Filter by operation, target table, status, or SQL reference...")
        self.history_search.setClearButtonEnabled(True)
        self.history_search.textChanged.connect(self._on_history_filter_changed)

        self.history_status_filter = SearchableComboBox()
        self.history_status_filter.addItems(["All statuses", "generated", "blocked"])
        self.history_status_filter.setMinimumWidth(140)
        self.history_status_filter.currentTextChanged.connect(self._on_history_filter_changed)

        filter_layout.addWidget(self.history_search, 1)
        filter_layout.addWidget(self.history_status_filter)
        self.history_compare_a = SearchableComboBox()
        self.history_compare_b = SearchableComboBox()
        self.history_compare_a.setMinimumWidth(170)
        self.history_compare_b.setMinimumWidth(170)
        compare_btn = QPushButton("Compare runs")
        compare_btn.clicked.connect(self.compare_history)
        filter_layout.addWidget(QLabel("Compare"))
        filter_layout.addWidget(self.history_compare_a)
        filter_layout.addWidget(self.history_compare_b)
        filter_layout.addWidget(compare_btn)
        root.addWidget(filter_card)

        # Activity timeline scroll container
        timeline_card = QFrame()
        timeline_card.setProperty("card", True)
        timeline_card_layout = QVBoxLayout(timeline_card)
        timeline_card_layout.setContentsMargins(14, 14, 14, 14)
        timeline_card_layout.setSpacing(10)

        self.history_scroll = SmoothScrollPage()
        self.history_timeline_container = QWidget()
        self.history_timeline_layout = QVBoxLayout(self.history_timeline_container)
        self.history_timeline_layout.setContentsMargins(4, 4, 8, 4)
        self.history_timeline_layout.setSpacing(0)
        self.history_timeline_layout.addStretch(1)

        self.history_scroll.setWidget(self.history_timeline_container)
        timeline_card_layout.addWidget(self.history_scroll, 1)

        footer_row = QHBoxLayout()
        footer_row.setContentsMargins(0, 0, 0, 0)
        self.history_showing_lbl = QLabel("")
        self.history_showing_lbl.setStyleSheet("font-size: 12px; color: #64748B; font-weight: 500;")
        self.history_see_more_btn = QPushButton("See more")
        self.history_see_more_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.history_see_more_btn.clicked.connect(self._see_more_history)
        self.history_see_more_btn.setVisible(False)
        footer_row.addWidget(self.history_showing_lbl)
        footer_row.addStretch(1)
        footer_row.addWidget(self.history_see_more_btn)
        timeline_card_layout.addLayout(footer_row)

        root.addWidget(timeline_card, 1)
        self.refresh_history()

    def on_history_store_changed(self, enabled):
        self.history.store_sql = enabled
        self.settings.setValue("history/store_sql", enabled)

    def on_history_retention_changed(self, value):
        self.history.retention = value
        self.history.apply_retention()
        self.settings.setValue("history/retention", value)
        self.refresh_history()

    def redact_history_sql(self):
        answer = QMessageBox.question(self, "Redact saved SQL", "Remove SQL text from all saved history entries? Activity metadata will remain.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Yes:
            self.history.redact_sql()
            self.refresh_history()

    def clear_history(self):
        answer = QMessageBox.question(self, "Clear history", "Delete all local query history?", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel)
        if answer == QMessageBox.StandardButton.Yes:
            self.history.clear()
            self.refresh_history()

    def compare_history(self):
        import difflib
        import json
        a = self.history_compare_a.currentData()
        b = self.history_compare_b.currentData()
        if a is None or b is None or a < 0 or b < 0 or a == b:
            QMessageBox.information(self, "Select two runs", "Choose two different history entries to compare.")
            return
        first, second = self._history_entries[a], self._history_entries[b]
        sections = []
        if first.get("mapping_snapshot") or second.get("mapping_snapshot"):
            left = json.dumps(first.get("mapping_snapshot", {}), indent=2, sort_keys=True).splitlines()
            right = json.dumps(second.get("mapping_snapshot", {}), indent=2, sort_keys=True).splitlines()
            diff = list(difflib.unified_diff(left, right, fromfile="Run A mapping", tofile="Run B mapping", lineterm=""))
            sections.append("\n".join(diff) if diff else "Mappings are identical.")
        if first.get("sql_text") and second.get("sql_text"):
            diff = list(difflib.unified_diff(first["sql_text"].splitlines(), second["sql_text"].splitlines(), fromfile="Run A SQL", tofile="Run B SQL", lineterm=""))
            sections.append("\n".join(diff) if diff else "SQL is identical.")
        elif first.get("sql_text") or second.get("sql_text"):
            sections.append("SQL comparison unavailable: one run did not store SQL text.")
        dialog = QDialog(self)
        dialog.setWindowTitle("Compare query runs")
        dialog.resize(850, 600)
        layout = QVBoxLayout(dialog)
        editor = QTextEdit()
        editor.setReadOnly(True)
        editor.setPlainText("\n\n".join(sections) or "No comparable data.")
        editor.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(editor)
        close = QPushButton("Close")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def _on_history_filter_changed(self):
        self._history_visible_limit = 5
        self._render_history_timeline()

    def _see_more_history(self):
        self._history_visible_limit += 5
        self._render_history_timeline()

    def refresh_history(self):
        self._history_entries = self.history.list_entries()
        self.history_compare_a.clear()
        self.history_compare_b.clear()
        self.history_compare_a.addItem("-- Select run --", -1)
        self.history_compare_b.addItem("-- Select run --", -1)
        for index, entry in enumerate(self._history_entries):
            if not entry.get("sql_text") and not entry.get("mapping_snapshot"):
                continue
            label = f"{entry.get('date_time', '')} | {entry.get('operation', '')} | {entry.get('sql_reference') or 'metadata'}"
            self.history_compare_a.addItem(label, index)
            self.history_compare_b.addItem(label, index)
        self._history_visible_limit = 5
        generated_count = sum(1 for e in self._history_entries if e.get("status") == "generated")
        blocked_count = sum(1 for e in self._history_entries if e.get("status") == "blocked")
        self.history_total_lbl.setText(f"{len(self._history_entries)} Runs")
        self.history_success_lbl.setText(f"{generated_count} Generated")
        self.history_blocked_lbl.setText(f"{blocked_count} Blocked")
        self._render_history_timeline()

    def _render_history_timeline(self):
        while self.history_timeline_layout.count():
            item = self.history_timeline_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

        needle = self.history_search.text().strip().casefold()
        status_filter = self.history_status_filter.currentText().strip().casefold()

        filtered = []
        for entry in self._history_entries:
            status_val = str(entry.get("status", "")).strip()
            if status_filter != "all statuses" and status_val.casefold() != status_filter:
                continue
            if needle:
                haystack = " ".join([
                    str(entry.get("date_time", "")),
                    str(entry.get("operation", "")),
                    ", ".join(entry.get("target_tables", [])),
                    status_val,
                    str(entry.get("sql_reference", "")),
                ]).casefold()
                if needle not in haystack:
                    continue
            filtered.append(entry)

        if not filtered:
            empty_lbl = QLabel(
                "No query activity recorded yet."
                if not self._history_entries
                else "No timeline entries match your current filter."
            )
            empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty_lbl.setStyleSheet("color: #64748B; font-size: 13px; padding: 36px;")
            self.history_timeline_layout.addWidget(empty_lbl)
            self.history_timeline_layout.addStretch(1)
            self.history_showing_lbl.setText("0 entries")
            self.history_see_more_btn.setVisible(False)
            return

        visible = filtered[:self._history_visible_limit]
        remaining = len(filtered) - len(visible)

        for idx, entry in enumerate(visible):
            is_last = idx == len(visible) - 1
            self.history_timeline_layout.addWidget(self._build_timeline_item(entry, is_last))

        self.history_timeline_layout.addStretch(1)
        self.history_showing_lbl.setText(f"Showing {len(visible)} of {len(filtered)} runs")
        if remaining > 0:
            self.history_see_more_btn.setText(f"See more ({remaining} remaining)")
            self.history_see_more_btn.setVisible(True)
        else:
            self.history_see_more_btn.setVisible(False)

    def _build_timeline_item(self, entry, is_last):
        status_val = str(entry.get("status", "")).lower()
        is_generated = status_val == "generated"
        dot_color = "#059669" if is_generated else "#DC2626"
        status_bg = "#ECFDF5" if is_generated else "#FEF2F2"
        status_fg = "#047857" if is_generated else "#B91C1C"
        status_border = "#A7F3D0" if is_generated else "#FECACA"

        row_widget = QWidget()
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(4, 0, 4, 0)
        row_layout.setSpacing(14)

        # Left timeline rail (dot + vertical line)
        rail = QWidget()
        rail.setFixedWidth(20)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(0, 14, 0, 0)
        rail_layout.setSpacing(0)

        dot = QFrame()
        dot.setFixedSize(12, 12)
        dot.setStyleSheet(
            f"background: {dot_color}; border: 2px solid #FFFFFF; border-radius: 6px;"
        )
        rail_layout.addWidget(dot, 0, Qt.AlignmentFlag.AlignHCenter)

        if not is_last:
            line = QFrame()
            line.setFixedWidth(2)
            line.setStyleSheet("background: #E2E8F0; border: none;")
            rail_layout.addWidget(line, 1, Qt.AlignmentFlag.AlignHCenter)
        else:
            rail_layout.addStretch(1)

        row_layout.addWidget(rail)

        # Right timeline card
        card = QFrame()
        card.setStyleSheet(
            "QFrame { background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; } "
            "QFrame:hover { border-color: #CBD5E1; background: #FFFFFF; }"
        )
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(14, 10, 14, 10)
        card_layout.setSpacing(6)

        top_row = QHBoxLayout()
        top_row.setSpacing(8)

        op_badge = QLabel(str(entry.get("operation", "SQL")).upper())
        op_badge.setStyleSheet(
            "background: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE; "
            "border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
        )
        status_badge = QLabel(status_val.upper() or "UNKNOWN")
        status_badge.setStyleSheet(
            f"background: {status_bg}; color: {status_fg}; border: 1px solid {status_border}; "
            "border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: 700;"
        )
        targets_text = ", ".join(entry.get("target_tables", [])) or "No target tables"
        targets_lbl = QLabel(targets_text)
        targets_lbl.setStyleSheet("font-size: 13px; font-weight: 600; color: #0F172A; border: none; background: transparent;")
        targets_lbl.setWordWrap(True)

        rows_lbl = QLabel(f"{entry.get('row_count', 0)} rows")
        rows_lbl.setStyleSheet(
            "background: #FFFFFF; color: #475569; border: 1px solid #E2E8F0; "
            "border-radius: 4px; padding: 2px 8px; font-size: 11px; font-weight: 600;"
        )

        time_lbl = QLabel(str(entry.get("date_time", "")))
        time_lbl.setStyleSheet("font-size: 11.5px; color: #64748B; border: none; background: transparent;")

        top_row.addWidget(op_badge)
        top_row.addWidget(status_badge)
        top_row.addWidget(targets_lbl, 1)
        top_row.addWidget(rows_lbl)
        top_row.addWidget(time_lbl)
        card_layout.addLayout(top_row)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)
        ref_text = entry.get("sql_reference", "") or ("Not generated (blocked)" if not is_generated else "—")
        ref_lbl = QLabel(f"SQL Reference: {ref_text}")
        ref_lbl.setStyleSheet("font-size: 12px; color: #475569; border: none; background: transparent;")
        bottom_row.addWidget(ref_lbl, 1)

        if entry.get("sql_text"):
            view_btn = QPushButton("View SQL")
            view_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            view_btn.clicked.connect(lambda _checked=False, e=entry: self._open_history_entry_dialog(e))
            bottom_row.addWidget(view_btn)

        card_layout.addLayout(bottom_row)

        card_wrapper = QVBoxLayout()
        card_wrapper.setContentsMargins(0, 0, 0, 10)
        card_wrapper.addWidget(card)
        row_layout.addLayout(card_wrapper, 1)
        return row_widget

    def _open_history_entry_dialog(self, entry):
        if not entry or not entry.get("sql_text"):
            QMessageBox.information(self, "SQL reference", "This older history entry has no saved SQL preview.")
            return
        ref = entry.get("sql_reference", "History Entry")
        dialog = QDialog(self)
        dialog.setObjectName("SqlHistoryDialog")
        dialog.setWindowTitle(f"SQL Reference: {ref}")
        available = self.screen().availableGeometry()
        dialog.resize(min(850, int(available.width() * 0.85)), min(600, int(available.height() * 0.85)))
        dialog.setMinimumSize(min(500, available.width()), min(350, available.height()))
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(16)
        editor = QTextEdit()
        editor.setObjectName("sqlHistoryCodeView")
        editor.setReadOnly(True)
        editor.setPlainText(entry["sql_text"])
        editor.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        layout.addWidget(editor)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(4, 4, 4, 4)
        buttons.setSpacing(8)
        copy = QPushButton("Copy SQL")
        close = QPushButton("Close")
        copy.setProperty("primary", True)
        copy.clicked.connect(lambda: __import__("PySide6.QtWidgets", fromlist=["QApplication"]).QApplication.clipboard().setText(editor.toPlainText()))
        close.clicked.connect(dialog.accept)
        buttons.addWidget(close)
        buttons.addWidget(copy)
        layout.addLayout(buttons)
        dialog.setTabOrder(editor, close)
        dialog.setTabOrder(close, copy)
        dialog.exec()

    def _build_templates_tab(self):
        self.templates_tab = QWidget()
        root = QVBoxLayout(self.templates_tab)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)
        self.template_table = QTableWidget(0, 5)
        self.template_table.setHorizontalHeaderLabels([
            "Name", "Mode", "Operation", "Workbook", "Version"
        ])
        self.template_table.horizontalHeader().setStretchLastSection(True)
        self.template_table.setAlternatingRowColors(True)
        self.template_table.setShowGrid(False)
        self.template_table.verticalHeader().setDefaultSectionSize(36)
        self.template_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.template_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.template_table.verticalHeader().setVisible(False)
        template_header = self.template_table.horizontalHeader()
        template_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        template_header.setMinimumSectionSize(88)
        for column, width in enumerate((220, 170, 130, 280, 80)):
            self.template_table.setColumnWidth(column, width)
            header_item = self.template_table.horizontalHeaderItem(column)
            if header_item:
                header_item.setToolTip(header_item.text())
        self.template_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        buttons = QHBoxLayout()
        buttons.setContentsMargins(4, 4, 4, 4)
        buttons.setSpacing(8)
        save_btn = QPushButton("Save current task")
        save_btn.setProperty("primary", True)
        delete_btn = QPushButton("Delete selected")
        delete_btn.setProperty("danger", True)
        refresh_btn = QPushButton("Refresh")
        load_btn = QPushButton("Load selected")
        restore_btn = QPushButton("Restore version")
        restore_btn.clicked.connect(self.restore_template_version)
        export_btn = QPushButton("Export JSON")
        import_btn = QPushButton("Import JSON")
        export_btn.clicked.connect(self.export_template)
        import_btn.clicked.connect(self.import_template)
        save_btn.clicked.connect(self.save_template)
        delete_btn.clicked.connect(self.delete_template)
        refresh_btn.clicked.connect(self.refresh_templates)
        load_btn.clicked.connect(self.load_template)
        buttons.addWidget(save_btn)
        buttons.addWidget(load_btn)
        buttons.addWidget(restore_btn)
        buttons.addWidget(export_btn)
        buttons.addWidget(import_btn)
        buttons.addWidget(refresh_btn)
        buttons.addStretch(1)
        buttons.addWidget(delete_btn)
        self.setTabOrder(save_btn, load_btn)
        self.setTabOrder(load_btn, refresh_btn)
        self.setTabOrder(refresh_btn, delete_btn)
        root.addLayout(buttons)
        root.addWidget(self.template_table)
        self.refresh_templates()

    def refresh_templates(self):
        templates = self.templates.list_templates()
        self.template_table.setRowCount(len(templates))
        for row, template in enumerate(templates):
            values = [
                template.get("name", ""),
                template.get("mode", ""),
                template.get("operation", ""),
                template.get("workbook_name", ""),
                template.get("version", 1),
            ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                self.template_table.setItem(row, column, item)

    def save_template(self):
        name, accepted = QInputDialog.getText(
            self, "Save task template", "Template name:"
        )
        if not accepted or not name.strip():
            return
        targets = []
        for target in self.query_builder.mapping.get_targets():
            targets.append({
                "schema": target.schema,
                "table": target.table,
                "worksheet": target.worksheet,
                "column_map": target.column_map,
                "key_columns": target.key_columns,
                "value_sources": target.value_sources,
                "sql_expressions": target.sql_expressions,
                "transformations": target.transformations,
                "insert_column_map": (
                    target.column_map if target.insert_mapping_active
                    else target.insert_column_map
                ),
                "standard_column_map": (
                    target.standard_column_map if target.insert_mapping_active
                    else target.column_map
                ),
                "insert_mapping_initialized": (
                    target.insert_mapping_active or target.insert_mapping_initialized
                ),
            })
        workbook_name = (
            self.excel.file_path.name if self.excel.file_path else ""
        )
        self.templates.save_template(
            name.strip(),
            self.query_builder.mapping.mode,
            targets,
            self.query_builder.operation_combo.currentText(),
            workbook_name,
            engine_id=self.query_builder.selected_engine_id(),
            settings={"environment": self.query_builder.env_combo.currentText(), "expected_rows": self.query_builder.expected_rows_spin.value(),
                      "strict": self.query_builder.strict_checkbox.isChecked(), "require_verified": self.query_builder.require_verified_checkbox.isChecked(),
                      "batch_size": self.query_builder.batch_size_spin.value(), "variant": self.query_builder.export_variant_combo.currentData(),
                      "transaction": self.query_builder.transaction_checkbox.isChecked(), "separate_verification": self.query_builder.separate_verification_checkbox.isChecked(),
                      "check_syntax": self.query_builder.syntax_checkbox.isChecked(),
                      "insert_mode": self.query_builder.insert_mode_combo.currentText(), "insert_select_sql": self.query_builder.insert_select_editor.toPlainText()},
        )
        self.refresh_templates()
        QMessageBox.information(self, "Template saved", name.strip())

    def export_template(self):
        row = self.template_table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "No template selected", "Select a template first.")
            return
        name = self.template_table.item(row, 0).text()
        path, _ = QFileDialog.getSaveFileName(self, "Export template", "", "JSON files (*.json)")
        if not path:
            return
        try:
            self.templates.export_template(name, path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        QMessageBox.information(self, "Template exported", path)

    def import_template(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import template", "", "JSON files (*.json)")
        if not path:
            return
        try:
            name = self.templates.import_template(path)
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Import failed", str(exc))
            return
        self.refresh_templates()
        QMessageBox.information(self, "Template imported", name)

    def restore_template_version(self):
        row = self.template_table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "No template selected", "Select a template first.")
            return
        name = self.template_table.item(row, 0).text()
        template = next((item for item in self.templates.list_templates() if item.get("name") == name), None)
        versions = (template or {}).get("versions", [])
        if not versions:
            QMessageBox.information(self, "No previous versions", "This template has no saved versions yet.")
            return
        choices = [f"Version {item.get('version', '?')} — {item.get('updated_at', '')}" for item in versions]
        selected, accepted = QInputDialog.getItem(self, "Restore template version", "Choose a version to restore as a new version:", choices, 0, False)
        if not accepted:
            return
        try:
            restored = self.templates.restore_version(name, versions[choices.index(selected)].get("version"))
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Restore failed", str(exc))
            return
        self.refresh_templates()
        QMessageBox.information(self, "Version restored", f"{name}: version {restored.get('version')} is now current.")

    def delete_template(self):
        row = self.template_table.currentRow()
        if row < 0:
            return
        name = self.template_table.item(row, 0).text()
        self.templates.delete_template(name)
        self.refresh_templates()

    def load_template(self):
        if self.query_builder._generation_thread is not None:
            QMessageBox.information(self, "Generation in progress", "Wait for or cancel SQL generation before loading a template.")
            return
        row = self.template_table.currentRow()
        if row < 0:
            QMessageBox.warning(self, "No template selected", "Select a template first.")
            return
        name = self.template_table.item(row, 0).text()
        template = next(
            (item for item in self.templates.list_templates() if item.get("name") == name),
            None
        )
        if not template:
            return
        has_live = bool(getattr(self.db, "_conn", None) and not self.db._conn.closed)
        if not has_live and not self.schema_catalog.tables:
            QMessageBox.warning(self, "Schema required", "Connect to a database or import a schema before loading a template.")
            return
        if template.get("engine_id"):
            if self.schema_catalog.tables and self.schema_catalog.engine_id and self.schema_catalog.engine_id != template["engine_id"]:
                QMessageBox.warning(self, "Engine mismatch", "Load schema metadata for the template's database engine before applying it.")
                return
            if has_live and self.db.engine_id != template["engine_id"]:
                QMessageBox.warning(self, "Engine mismatch", "Connect to the template's database engine before applying it.")
                return
            self.query_builder.set_engine(template["engine_id"])
        sheets = self.excel.get_sheet_names() if self.excel.is_loaded else []
        template_operation = template.get("operation")
        for target_data in template.get("targets", []):
            schema = target_data.get("schema") or (get_dialect(template["engine_id"]).default_schema if template.get("engine_id") else "") or ""
            table = target_data["table"]
            key = f"{schema}.{table}"
            try:
                columns = self.schema_catalog.get_columns(schema, table) or (
                    self.db.get_columns(schema, table) if has_live else []
                )
                if not columns:
                    raise ValueError("Table not found in active schema.")
            except Exception as exc:
                QMessageBox.warning(self, "Template validation failed", f"{key}: {exc}")
                continue
            target = self.query_builder.mapping.add_target(schema, table)
            self.query_builder.target_columns[key] = columns
            target.worksheet = (
                target_data.get("worksheet")
                if target_data.get("worksheet") in sheets
                else None
            )
            valid_names = {column["column_name"] for column in columns}
            saved_column_map = {
                db_col: excel_col
                for db_col, excel_col in target_data.get("column_map", {}).items()
                if db_col in valid_names
            }
            target.insert_column_map = {
                db_col: excel_col
                for db_col, excel_col in target_data.get("insert_column_map", {}).items()
                if db_col in valid_names
            }
            target.standard_column_map = {
                db_col: excel_col
                for db_col, excel_col in target_data.get("standard_column_map", {}).items()
                if db_col in valid_names
            }
            target.insert_mapping_initialized = bool(
                target_data.get("insert_mapping_initialized", bool(target.insert_column_map))
            )
            if template_operation == "INSERT":
                if not target.insert_mapping_initialized:
                    target.insert_column_map = dict(saved_column_map)
                target.insert_mapping_initialized = True
                target.column_map = dict(target.standard_column_map)
                target.insert_mapping_active = False
            else:
                target.column_map = saved_column_map
            target.key_columns = [
                db_col for db_col in target_data.get("key_columns", [])
                if db_col in valid_names
            ]
            target.value_sources = {
                col: value for col, value in target_data.get("value_sources", {}).items()
                if col in valid_names and value in ("EXCEL", "EXPRESSION", "NULL")
            }
            target.sql_expressions = {
                col: value for col, value in target_data.get("sql_expressions", {}).items()
                if col in valid_names and isinstance(value, str)
            }
            target.transformations = {
                col: value for col, value in target_data.get("transformations", {}).items()
                if col in valid_names and value in ("trim", "upper", "lower", "date", "number", "blank_to_null")
            }
        mode = template.get("mode")
        if mode in (MappingService.SEPARATE, MappingService.SHARED):
            self.query_builder.mapping.set_mode(mode)
            index = self.query_builder.mode_combo.findData(mode)
            self.query_builder.mode_combo.setCurrentIndex(index)
        operation = template_operation
        index = self.query_builder.operation_combo.findText(operation)
        if index >= 0:
            if operation == "INSERT":
                for target in self.query_builder.mapping.get_targets():
                    self.query_builder.mapping.set_insert_mapping_mode(target.target_key, True)
            self.query_builder.operation_combo.setCurrentIndex(index)
        settings = template.get("settings", {})
        if settings.get("environment") in ("DEV", "STAGING", "PROD"):
            self.query_builder.env_combo.setCurrentText(settings["environment"])
        if isinstance(settings.get("expected_rows"), int):
            self.query_builder.expected_rows_spin.setValue(settings["expected_rows"])
        self.query_builder.strict_checkbox.setChecked(bool(settings.get("strict", False)))
        self.query_builder.require_verified_checkbox.setChecked(bool(settings.get("require_verified", False)))
        if isinstance(settings.get("batch_size"), int):
            self.query_builder.batch_size_spin.setValue(settings["batch_size"])
        variant_index = self.query_builder.export_variant_combo.findData(settings.get("variant", "bulk"))
        if variant_index >= 0:
            self.query_builder.export_variant_combo.setCurrentIndex(variant_index)
        self.query_builder.transaction_checkbox.setChecked(bool(settings.get("transaction", False)))
        self.query_builder.separate_verification_checkbox.setChecked(bool(settings.get("separate_verification", False)))
        self.query_builder.syntax_checkbox.setChecked(bool(settings.get("check_syntax", True)))
        mode_index = self.query_builder.insert_mode_combo.findText(settings.get("insert_mode", "INSERT VALUES"))
        if mode_index >= 0:
            self.query_builder.insert_mode_combo.setCurrentIndex(mode_index)
        self.query_builder.insert_select_editor.setPlainText(str(settings.get("insert_select_sql", "")))
        self.query_builder.refresh_targets()
        self.query_builder.refresh_mapping_editor()
        QMessageBox.information(self, "Template loaded", "Template mappings were restored. Review any missing worksheet assignments before generating SQL.")

    # -------------------------------------------------
    # APPLICATION CLEANUP
    # -------------------------------------------------

    def closeEvent(self, event):

        self.query_builder.stop_generation()
        if self._file_thread:
            self._file_thread.wait()
        if self._preview_thread:
            self._preview_thread.wait()
        self.db.close()
        self.excel.close()

        event.accept()
