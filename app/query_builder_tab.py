from copy import deepcopy
from pathlib import Path
from PySide6.QtCore import Qt, QUrl, QThread
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QTreeWidget, QTreeWidgetItem,
    QTableWidget, QTableWidgetItem, QComboBox, QPushButton, QLabel,
    QGroupBox, QSplitter, QMessageBox, QHeaderView, QAbstractItemView,
    QLineEdit, QTabWidget, QTextEdit, QFileDialog, QCheckBox, QPlainTextEdit,
    QFrame, QSizePolicy, QSpinBox, QInputDialog, QProgressBar,
)

from app.dialects import default_registry, get_dialect
from app.excel_service import ExcelService
from app.mapping.mapping_service import MappingService
from app.query.prompt_builder import PromptBuilder, PromptContext
from app.query.query_models import QueryTarget
from app.query.sql_generator import is_sequence_backed
from app.query.generation_service import GenerationInput, GenerationService
from app.query.options import GenerationOptions, ValidationPolicy
from app.schema.schema_models import SchemaCatalog
from app.services.history_service import HistoryService
from app.services.export_service import ExportService
from app.ui.widgets import SearchableComboBox, SmoothScrollPage
from app.ui.workers import GenerationWorker
from app.sql_reference_tab import SqlSyntaxHighlighter


class QueryBuilderTab(QWidget):
    def __init__(self, db_service, excel_service, schema_catalog: SchemaCatalog | None = None):
        super().__init__()
        self.db = db_service
        self.excel = excel_service
        self.schema_catalog = schema_catalog if schema_catalog is not None else SchemaCatalog()
        self.mapping = MappingService()
        self.target_columns = {}
        self.target_constraints = {}
        self.current_target_key = None
        self._active_engine = ""
        self._loading_mapping_editor = False
        self._last_diagnostics = ""
        self._last_export_dir = Path.home() / ".db_bulk_sql_studio"
        self.history = HistoryService(Path.home() / ".db_bulk_sql_studio", store_sql=False)
        self._last_report = None
        self._generation_thread = None
        self._generation_worker = None
        self._generation_fingerprint = None
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # -------------------------------------------------
        # TOP WORKFLOW TOOLBAR (Engine, Version, Env, Mode, Worksheet, Operation, Risk, Generate)
        # -------------------------------------------------
        toolbar = QFrame()
        toolbar.setProperty("card", True)
        toolbar_outer = QVBoxLayout(toolbar)
        toolbar_outer.setContentsMargins(14, 10, 14, 10)
        toolbar_outer.setSpacing(8)

        toolbar_row1 = QHBoxLayout()
        toolbar_row1.setContentsMargins(0, 0, 0, 0)
        toolbar_row1.setSpacing(10)

        engine_lbl = QLabel("Database Engine")
        engine_lbl.setStyleSheet("font-weight: 600; color: #334155;")
        self.engine_combo = SearchableComboBox()
        self.engine_combo.setMinimumWidth(185)
        self.engine_combo.addItem("-- Select Engine --", "")
        for dialect in default_registry.list_dialects():
            self.engine_combo.addItem(dialect.display_name, dialect.engine_id)
        self.engine_combo.currentIndexChanged.connect(self.on_engine_changed)

        version_lbl = QLabel("Version")
        version_lbl.setStyleSheet("font-weight: 600; color: #334155;")
        self.version_input = QLineEdit()
        self.version_input.setPlaceholderText("Optional (e.g. 16, 8.0)")
        self.version_input.setMaximumWidth(135)
        self.version_input.textChanged.connect(self.update_prompt_preview)

        env_lbl = QLabel("Environment")
        env_lbl.setStyleSheet("font-weight: 600; color: #334155;")
        self.env_combo = SearchableComboBox()
        self.env_combo.setMinimumWidth(100)
        self.env_combo.addItems(["DEV", "STAGING", "PROD"])
        self.env_combo.currentTextChanged.connect(self.update_preview)
        self.env_combo.currentTextChanged.connect(self.update_prompt_preview)

        operation_lbl = QLabel("Operation")
        operation_lbl.setStyleSheet("font-weight: 600; color: #334155;")
        self.operation_combo = SearchableComboBox()
        self.operation_combo.setMinimumWidth(115)
        self.operation_combo.addItems(["UPDATE", "INSERT", "SELECT", "DELETE", "UPSERT"])
        self.operation_combo.currentTextChanged.connect(self.update_mapping_status)
        self.operation_combo.currentTextChanged.connect(self.update_preview)
        self.operation_combo.currentTextChanged.connect(self.on_operation_changed)
        self.operation_combo.currentTextChanged.connect(self.update_operation_ui)

        self.risk_label = QLabel("RISK: LOW")
        self.risk_label.setStyleSheet(
            "background: #F1F5F9; color: #334155; border: 1px solid #CBD5E1; "
            "border-radius: 6px; padding: 5px 10px; font-size: 12px; font-weight: 700;"
        )

        self.generate_btn = QPushButton("Generate SQL")
        self.generate_btn.setProperty("primary", True)
        self.generate_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.generate_btn.clicked.connect(self.generate_sql)

        toolbar_row1.addWidget(engine_lbl)
        toolbar_row1.addWidget(self.engine_combo)
        toolbar_row1.addWidget(version_lbl)
        toolbar_row1.addWidget(self.version_input)
        toolbar_row1.addWidget(env_lbl)
        toolbar_row1.addWidget(self.env_combo)
        toolbar_row1.addWidget(operation_lbl)
        toolbar_row1.addWidget(self.operation_combo)
        toolbar_row1.addStretch(1)
        toolbar_row1.addWidget(self.risk_label)
        toolbar_row1.addWidget(self.generate_btn)

        toolbar_row2 = QHBoxLayout()
        toolbar_row2.setContentsMargins(0, 0, 0, 0)
        toolbar_row2.setSpacing(10)

        mode_lbl = QLabel("Mapping Mode")
        mode_lbl.setStyleSheet("font-weight: 600; color: #334155;")
        self.mode_combo = SearchableComboBox()
        self.mode_combo.setMinimumWidth(220)
        self.mode_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.mode_combo.addItem("Separate worksheet per table", MappingService.SEPARATE)
        self.mode_combo.addItem("Shared worksheet", MappingService.SHARED)
        self.mode_combo.currentIndexChanged.connect(self.change_mapping_mode)

        worksheet_lbl = QLabel("Worksheet")
        worksheet_lbl.setStyleSheet("font-weight: 600; color: #334155;")
        self.worksheet_combo = SearchableComboBox()
        self.worksheet_combo.setMinimumWidth(165)
        self.worksheet_combo.setEnabled(False)
        self.worksheet_combo.currentTextChanged.connect(self.change_worksheet)

        expected_lbl = QLabel("Expected Rows")
        expected_lbl.setStyleSheet("font-weight: 600; color: #334155;")
        self.expected_rows_spin = QSpinBox()
        self.expected_rows_spin.setRange(0, 10000000)
        self.expected_rows_spin.setSpecialValueText("Any")
        self.expected_rows_spin.setToolTip("Optional expected affected row count (0 = Any).")
        self.expected_rows_spin.setMinimumWidth(90)
        self.expected_rows_spin.valueChanged.connect(self.update_prompt_preview)

        self.syntax_checkbox = QCheckBox("Static SQL syntax check")
        self.syntax_checkbox.setChecked(True)
        self.syntax_checkbox.setToolTip("Parse generated SQL locally; parser support varies for uncommon dialect features.")
        self.dialect_badge = QLabel("Engine: Not selected")
        self.dialect_badge.setStyleSheet(
            "background: #FEF3C7; color: #92400E; border: 1px solid #FDE68A; "
            "border-radius: 6px; padding: 4px 10px; font-size: 11.5px; font-weight: 600;"
        )

        toolbar_row2.addWidget(mode_lbl)
        toolbar_row2.addWidget(self.mode_combo, 1)
        toolbar_row2.addWidget(worksheet_lbl)
        toolbar_row2.addWidget(self.worksheet_combo, 1)
        toolbar_row2.addWidget(expected_lbl)
        toolbar_row2.addWidget(self.expected_rows_spin)
        toolbar_row2.addWidget(self.syntax_checkbox)
        toolbar_row2.addStretch(1)
        toolbar_row2.addWidget(self.dialect_badge)

        toolbar_row3 = QHBoxLayout()
        toolbar_row3.setContentsMargins(0, 0, 0, 0)
        toolbar_row3.setSpacing(10)
        self.strict_checkbox = QCheckBox("Strict validation (automatic in PROD)")
        self.strict_checkbox.setToolTip("Block type mismatches and expected row-count mismatches. PROD is strict by default.")
        self.require_verified_checkbox = QCheckBox("Require verified schema")
        self.require_verified_checkbox.setToolTip("Block file-imported or manual schema metadata when enabled.")
        self.batch_size_spin = QSpinBox()
        self.batch_size_spin.setRange(0, 1000000)
        self.batch_size_spin.setSpecialValueText("All rows")
        self.batch_size_spin.setToolTip("Rows per generated batch; 0 generates one batch for all rows.")
        self.export_variant_combo = SearchableComboBox()
        self.export_variant_combo.addItem("Bulk (recommended)", "bulk")
        self.export_variant_combo.addItem("Individual", "individual")
        self.export_variant_combo.addItem("Both (individual commented)", "both")
        self.transaction_checkbox = QCheckBox("Wrap writes in a transaction")
        self.separate_verification_checkbox = QCheckBox("Separate verification SELECTs")
        self.separate_verification_checkbox.setToolTip("Keep verification SELECTs out of the main SQL; export them separately.")
        toolbar_row3.addWidget(self.strict_checkbox)
        toolbar_row3.addWidget(self.require_verified_checkbox)
        toolbar_row3.addWidget(QLabel("Batch size"))
        toolbar_row3.addWidget(self.batch_size_spin)
        toolbar_row3.addWidget(QLabel("Export variant"))
        toolbar_row3.addWidget(self.export_variant_combo)
        toolbar_row3.addWidget(self.transaction_checkbox)
        toolbar_row3.addWidget(self.separate_verification_checkbox)
        self.generation_progress = QProgressBar()
        self.generation_progress.setRange(0, 100)
        self.generation_progress.setVisible(False)
        self.generation_progress.setMaximumWidth(160)
        toolbar_row3.addWidget(self.generation_progress)
        toolbar_row3.addStretch(1)

        toolbar_outer.addLayout(toolbar_row1)
        toolbar_outer.addLayout(toolbar_row2)
        toolbar_outer.addLayout(toolbar_row3)
        root.addWidget(toolbar)

        # -------------------------------------------------
        # MAIN HORIZONTAL SPLITTER (Full Height)
        # -------------------------------------------------
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(10)
        splitter.setChildrenCollapsible(False)

        # LEFT PANE: Available database tables (full vertical height)
        left = QFrame()
        left.setProperty("card", True)
        left.setMinimumWidth(280)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(14, 14, 14, 14)
        left_layout.setSpacing(10)

        left_title = QLabel("Available Database Tables")
        left_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #0F172A;")
        left_sub = QLabel("Expand a schema, check tables, and add them as targets.")
        left_sub.setProperty("role", "muted")
        left_sub.setWordWrap(True)
        left_sub.setStyleSheet("font-size: 12px; color: #64748B;")
        left_layout.addWidget(left_title)
        left_layout.addWidget(left_sub)

        self.table_search = QLineEdit()
        self.table_search.setPlaceholderText("Search schema or table...")
        self.table_search.setClearButtonEnabled(True)
        self.table_search.textChanged.connect(self.filter_database_tree)
        left_layout.addWidget(self.table_search)

        self.database_tree = QTreeWidget()
        self.database_tree.setHeaderLabels(["Schema / Table"])
        self.database_tree.setUniformRowHeights(True)
        self.database_tree.header().setMinimumSectionSize(120)
        self.database_tree.itemExpanded.connect(self.load_schema_tables)
        left_layout.addWidget(self.database_tree, 1)

        sel_row = QHBoxLayout()
        sel_row.setContentsMargins(0, 0, 0, 0)
        sel_row.setSpacing(8)
        self.select_all_btn = QPushButton("Select all")
        self.deselect_all_btn = QPushButton("Deselect all")
        self.select_all_btn.clicked.connect(lambda: self.set_all_checks(Qt.CheckState.Checked))
        self.deselect_all_btn.clicked.connect(lambda: self.set_all_checks(Qt.CheckState.Unchecked))
        sel_row.addWidget(self.select_all_btn, 1)
        sel_row.addWidget(self.deselect_all_btn, 1)
        left_layout.addLayout(sel_row)

        self.add_targets_btn = QPushButton("+ Add Checked Tables")
        self.add_targets_btn.setProperty("primary", True)
        self.add_targets_btn.clicked.connect(self.add_checked_targets)
        left_layout.addWidget(self.add_targets_btn)

        manual_row = QHBoxLayout()
        manual_row.setContentsMargins(0, 0, 0, 0)
        manual_row.setSpacing(8)
        self.manual_table_btn = QPushButton("+ Manual Table")
        self.manual_table_btn.clicked.connect(self.add_manual_table_dialog)
        self.manual_column_btn = QPushButton("+ Manual Column")
        self.manual_column_btn.clicked.connect(self.add_manual_column_dialog)
        manual_row.addWidget(self.manual_table_btn, 1)
        manual_row.addWidget(self.manual_column_btn, 1)
        left_layout.addLayout(manual_row)

        # RIGHT PANE: Clean 2-tab workspace (no nested scrollbars!)
        self.workspace_tabs = QTabWidget()
        self.workspace_tabs.setDocumentMode(True)

        # --- Right Tab 1: Targets & Column Mapping ---
        config_tab = QWidget()
        config_layout = QVBoxLayout(config_tab)
        config_layout.setContentsMargins(4, 8, 4, 4)
        config_layout.setSpacing(12)

        target_box = QFrame()
        target_box.setProperty("card", True)
        target_layout = QVBoxLayout(target_box)
        target_layout.setContentsMargins(14, 12, 14, 12)
        target_layout.setSpacing(8)

        target_hdr = QHBoxLayout()
        target_hdr.setContentsMargins(0, 0, 0, 0)
        target_title = QLabel("Selected Target Tables")
        target_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        remove_btn = QPushButton("Remove selected")
        remove_btn.setProperty("danger", True)
        remove_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        remove_btn.clicked.connect(self.remove_selected_target)
        target_hdr.addWidget(target_title)
        target_hdr.addStretch(1)
        target_hdr.addWidget(remove_btn)
        target_layout.addLayout(target_hdr)

        self.targets_table = QTableWidget(0, 4)
        self.targets_table.setHorizontalHeaderLabels(["Schema", "Table", "Worksheet", "Mapping"])
        self.targets_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.targets_table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.targets_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.targets_table.horizontalHeader().setStretchLastSection(True)
        self.targets_table.setAlternatingRowColors(True)
        self.targets_table.setShowGrid(False)
        self.targets_table.verticalHeader().setDefaultSectionSize(34)
        self.targets_table.verticalHeader().setVisible(False)
        self.targets_table.setMinimumHeight(96)
        self.targets_table.setMaximumHeight(135)
        target_header = self.targets_table.horizontalHeader()
        target_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        target_header.setMinimumSectionSize(88)
        for column, width in enumerate((130, 190, 190, 110)):
            self.targets_table.setColumnWidth(column, width)
            header_item = self.targets_table.horizontalHeaderItem(column)
            if header_item:
                header_item.setToolTip(header_item.text())
        self.targets_table.itemSelectionChanged.connect(self.select_target)
        target_layout.addWidget(self.targets_table)
        config_layout.addWidget(target_box)

        # Optional INSERT mode options (inline in mapping header to avoid vertical squishing)
        self.insert_mode_combo = SearchableComboBox()
        self.insert_mode_combo.setMinimumWidth(175)
        self.insert_mode_combo.addItems(["INSERT VALUES", "INSERT INTO SELECT"])
        self.insert_select_editor = QTextEdit()
        self.insert_select_editor.setObjectName("sqlExpressionEditor")
        self.insert_select_editor.setPlaceholderText("SELECT expression_a, expression_b FROM source_table WHERE ...")
        self.insert_select_editor.setMaximumHeight(68)
        self.insert_select_editor.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.insert_mode_combo.currentTextChanged.connect(self.update_preview)
        self.insert_mode_combo.currentTextChanged.connect(
            lambda _text: self.update_operation_ui(self.operation_combo.currentText())
        )
        self.insert_select_editor.textChanged.connect(self.update_preview)

        insert_options_box = QWidget()
        insert_options_layout = QHBoxLayout(insert_options_box)
        insert_options_layout.setContentsMargins(0, 0, 0, 0)
        insert_options_layout.setSpacing(6)
        insert_lbl = QLabel("INSERT mode")
        insert_lbl.setStyleSheet("font-weight: 600; color: #334155;")
        insert_options_layout.addWidget(insert_lbl)
        insert_options_layout.addWidget(self.insert_mode_combo)
        self.insert_options_box = insert_options_box
        self.insert_options_box.setVisible(False)
        self.insert_select_editor.setVisible(False)

        # Column Mapping Card (expands to fill remaining height!)
        mapping_box = QFrame()
        mapping_box.setProperty("card", True)
        mapping_layout = QVBoxLayout(mapping_box)
        mapping_layout.setContentsMargins(14, 12, 14, 12)
        mapping_layout.setSpacing(8)

        mapping_hdr = QHBoxLayout()
        mapping_hdr.setContentsMargins(0, 0, 0, 0)
        mapping_hdr.setSpacing(8)
        self.mapping_info = QLabel("Column Mapping — Select a target table above")
        self.mapping_info.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        self.mapping_info.setWordWrap(True)
        self.auto_map_btn = QPushButton("Auto-map matching Excel columns")
        self.auto_map_btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.auto_map_btn.clicked.connect(self.auto_map_current_insert_target)
        mapping_hdr.addWidget(self.mapping_info, 1)
        mapping_hdr.addWidget(self.insert_options_box)
        mapping_hdr.addWidget(self.auto_map_btn)
        mapping_layout.addLayout(mapping_hdr)

        self.mapping_help = QLabel("Check WHERE key columns, then enable and map columns to update.")
        self.mapping_help.setWordWrap(False)
        self.mapping_help.setStyleSheet("font-size: 12px; color: #64748B;")
        mapping_layout.addWidget(self.mapping_help)
        mapping_layout.addWidget(self.insert_select_editor)

        self.column_search = QLineEdit()
        self.column_search.setPlaceholderText("Search columns by name or data type...")
        self.column_search.setClearButtonEnabled(True)
        self.column_search.textChanged.connect(self.filter_column_mapping_table)
        mapping_layout.addWidget(self.column_search)

        self.column_mapping_table = QTableWidget(0, 8)
        self.column_mapping_table.setColumnCount(8)
        self.column_mapping_table.setHorizontalHeaderLabels([
            "Database column", "Type", "WHERE key?", "Enable", "Excel header", "Value source", "SQL expression", "Transform"
        ])
        self.column_mapping_table.setMinimumHeight(200)
        self.column_mapping_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.column_mapping_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.column_mapping_table.setAlternatingRowColors(True)
        self.column_mapping_table.setShowGrid(False)
        self.column_mapping_table.verticalHeader().setDefaultSectionSize(46)
        self.column_mapping_table.verticalHeader().setVisible(False)
        mapping_header = self.column_mapping_table.horizontalHeader()
        mapping_header.setMinimumSectionSize(68)
        mapping_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.column_mapping_table.setColumnWidth(1, 95)
        mapping_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.column_mapping_table.setColumnWidth(2, 90)
        mapping_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.column_mapping_table.setColumnWidth(3, 72)
        for column in (0, 4, 5, 6, 7):
            mapping_header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        for column in range(self.column_mapping_table.columnCount()):
            header_item = self.column_mapping_table.horizontalHeaderItem(column)
            if header_item:
                header_item.setToolTip(header_item.text())
        self.column_mapping_table.itemChanged.connect(self.update_key_columns)
        mapping_layout.addWidget(self.column_mapping_table, 1)

        self.mapping_status = QLabel("No mapping configured.")
        self.mapping_status.setWordWrap(True)
        self.mapping_status.setStyleSheet("font-size: 12px; color: #475569; font-weight: 500;")
        mapping_layout.addWidget(self.mapping_status)
        config_layout.addWidget(mapping_box, 1)

        # --- Right Tab 2: Preview & Generated SQL ---
        output_tab = QWidget()
        output_layout = QVBoxLayout(output_tab)
        output_layout.setContentsMargins(4, 8, 4, 4)
        output_layout.setSpacing(12)

        preview_box = QFrame()
        preview_box.setProperty("card", True)
        preview_layout = QVBoxLayout(preview_box)
        preview_layout.setContentsMargins(14, 12, 14, 12)
        preview_layout.setSpacing(8)
        preview_title = QLabel("Configuration Preview & Diagnostics")
        preview_title.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        preview_layout.addWidget(preview_title)
        self.preview_text = QTextEdit()
        self.preview_text.setReadOnly(True)
        self.preview_text.setMaximumHeight(135)
        preview_layout.addWidget(self.preview_text)
        diagnostics_controls = QHBoxLayout()
        self.diagnostics_filter = QLineEdit()
        self.diagnostics_filter.setPlaceholderText("Filter issues by target, worksheet, column, or reason...")
        self.diagnostics_filter.textChanged.connect(self.render_cell_problems)
        self.diagnostics_show_values = QCheckBox("Show cell values")
        self.diagnostics_show_values.toggled.connect(self.render_cell_problems)
        issues_export = QPushButton("Export issues CSV")
        issues_export.clicked.connect(self.export_issues)
        diagnostics_controls.addWidget(self.diagnostics_filter, 1)
        diagnostics_controls.addWidget(self.diagnostics_show_values)
        diagnostics_controls.addWidget(issues_export)
        preview_layout.addLayout(diagnostics_controls)
        self.diagnostics_table = QTableWidget(0, 6)
        self.diagnostics_table.setHorizontalHeaderLabels(["Target", "Worksheet", "Data row", "Column", "Issue", "Value"])
        self.diagnostics_table.setMaximumHeight(140)
        self.diagnostics_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.diagnostics_table.setAlternatingRowColors(True)
        self.diagnostics_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        preview_layout.addWidget(self.diagnostics_table)
        output_layout.addWidget(preview_box)

        sql_box = QFrame()
        sql_box.setProperty("card", True)
        sql_layout = QVBoxLayout(sql_box)
        sql_layout.setContentsMargins(14, 12, 14, 12)
        sql_layout.setSpacing(10)

        self.output_tabs = QTabWidget()
        self.individual_output = QTextEdit()
        self.individual_output.setReadOnly(True)
        self.individual_output.setObjectName("individualSqlOutput")
        self.individual_output.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.bulk_output = QTextEdit()
        self.bulk_output.setReadOnly(True)
        self.bulk_output.setObjectName("bulkSqlOutput")
        self.bulk_output.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.output_tabs.addTab(self.individual_output, "Individual SQL")
        self.output_tabs.addTab(self.bulk_output, "Bulk SQL")
        self.verification_output = QTextEdit()
        self.verification_output.setObjectName("verificationSqlOutput")
        self.verification_output.setReadOnly(True)
        self.verification_output.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.output_tabs.addTab(self.verification_output, "Verification SELECTs")
        self.output_highlighters = [SqlSyntaxHighlighter(editor.document()) for editor in (self.individual_output, self.bulk_output, self.verification_output)]
        sql_layout.addWidget(self.output_tabs, 1)

        output_buttons = QHBoxLayout()
        output_buttons.setContentsMargins(0, 0, 0, 0)
        output_buttons.setSpacing(8)
        copy_individual = QPushButton("Copy individual")
        copy_bulk = QPushButton("Copy bulk")
        copy_diagnostics = QPushButton("Copy diagnostics")
        copy_diagnostics.setToolTip("Copy the last validation findings (no workbook values) for support or review.")
        copy_diagnostics.clicked.connect(self.copy_diagnostics)
        open_folder_btn = QPushButton("Open output folder")
        open_folder_btn.clicked.connect(self.open_output_folder)
        export_btn = QPushButton("Export .sql")
        export_btn.setProperty("primary", True)
        verification_btn = QPushButton("Export verification")
        rollback_btn = QPushButton("Export rollback guide")
        rollback_btn.clicked.connect(self.export_rollback)
        self.output_search = QLineEdit()
        self.output_search.setPlaceholderText("Find in SQL...")
        self.output_search.returnPressed.connect(self.find_in_output)
        find_btn = QPushButton("Find next")
        find_btn.clicked.connect(self.find_in_output)
        copy_individual.clicked.connect(lambda: self.copy_output(self.individual_output))
        copy_bulk.clicked.connect(lambda: self.copy_output(self.bulk_output))
        export_btn.clicked.connect(self.export_sql)
        verification_btn.clicked.connect(self.export_verification)
        output_buttons.addWidget(copy_individual)
        output_buttons.addWidget(copy_bulk)
        output_buttons.addWidget(copy_diagnostics)
        output_buttons.addWidget(verification_btn)
        output_buttons.addWidget(rollback_btn)
        output_buttons.addWidget(self.output_search)
        output_buttons.addWidget(find_btn)
        output_buttons.addStretch(1)
        output_buttons.addWidget(open_folder_btn)
        output_buttons.addWidget(export_btn)
        sql_layout.addLayout(output_buttons)
        output_layout.addWidget(sql_box, 1)

        # --- Right Tab 3: Codex Prompt & Task Context ---
        prompt_tab = QWidget()
        prompt_layout = QVBoxLayout(prompt_tab)
        prompt_layout.setContentsMargins(4, 8, 4, 4)
        prompt_layout.setSpacing(12)

        context_box = QFrame()
        context_box.setProperty("card", True)
        context_layout = QVBoxLayout(context_box)
        context_layout.setContentsMargins(14, 12, 14, 12)
        context_layout.setSpacing(8)
        context_hdr = QLabel("SQL Task & Prompt Details")
        context_hdr.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        context_layout.addWidget(context_hdr)

        self.task_instructions_input = QPlainTextEdit()
        self.task_instructions_input.setPlaceholderText("Describe the SQL task instructions...")
        self.task_instructions_input.setMaximumHeight(64)
        self.set_details_input = QLineEdit()
        self.set_details_input.setPlaceholderText("SET details (optional)")
        self.where_conditions_input = QLineEdit()
        self.where_conditions_input.setPlaceholderText("WHERE conditions / restrictions (optional)")
        self.additional_context_input = QPlainTextEdit()
        self.additional_context_input.setPlaceholderText("Additional context, constraints, or notes...")
        self.additional_context_input.setMaximumHeight(56)

        for widget in (
            self.task_instructions_input,
            self.set_details_input,
            self.where_conditions_input,
            self.additional_context_input,
        ):
            widget.textChanged.connect(self.update_prompt_preview)

        context_layout.addWidget(self.task_instructions_input)
        context_layout.addWidget(self.set_details_input)
        context_layout.addWidget(self.where_conditions_input)
        context_layout.addWidget(self.additional_context_input)
        prompt_layout.addWidget(context_box)

        prompt_preview_box = QFrame()
        prompt_preview_box.setProperty("card", True)
        prompt_preview_layout = QVBoxLayout(prompt_preview_box)
        prompt_preview_layout.setContentsMargins(14, 12, 14, 12)
        prompt_preview_layout.setSpacing(8)
        pp_hdr = QLabel("Codex Prompt Preview (Exact text copied)")
        pp_hdr.setStyleSheet("font-size: 13px; font-weight: 700; color: #0F172A;")
        self.prompt_preview = QTextEdit()
        self.prompt_preview.setReadOnly(True)
        self.prompt_preview.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        prompt_btns = QHBoxLayout()
        refresh_prompt_btn = QPushButton("Refresh prompt")
        refresh_prompt_btn.clicked.connect(self.update_prompt_preview)
        copy_prompt_btn = QPushButton("Copy Codex prompt")
        copy_prompt_btn.setProperty("primary", True)
        copy_prompt_btn.clicked.connect(self.copy_codex_prompt)
        prompt_btns.addWidget(refresh_prompt_btn)
        prompt_btns.addStretch(1)
        prompt_btns.addWidget(copy_prompt_btn)
        prompt_preview_layout.addWidget(pp_hdr)
        prompt_preview_layout.addWidget(self.prompt_preview, 1)
        prompt_preview_layout.addLayout(prompt_btns)
        prompt_layout.addWidget(prompt_preview_box, 1)

        self.workspace_tabs.addTab(SmoothScrollPage(config_tab), "1. Targets && Mapping")
        self.workspace_tabs.addTab(SmoothScrollPage(output_tab), "2. Preview && Generated SQL")
        self.workspace_tabs.addTab(SmoothScrollPage(prompt_tab), "3. Codex Prompt")

        splitter.addWidget(left)
        splitter.addWidget(self.workspace_tabs)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 3)
        splitter.setSizes([340, 1020])
        root.addWidget(splitter, 1)

        self.update_operation_ui(self.operation_combo.currentText())

    def selected_engine_id(self) -> str:
        return str(self.engine_combo.currentData() or "").strip().lower()

    def set_engine(self, engine_id: str) -> None:
        normalized = (engine_id or "").strip().lower()
        idx = self.engine_combo.findData(normalized)
        if idx >= 0:
            self.engine_combo.setCurrentIndex(idx)

    def on_engine_changed(self):
        engine_id = self.selected_engine_id()
        if self._active_engine and self._active_engine != engine_id:
            self.mapping.clear()
            self.target_columns.clear()
            self.target_constraints.clear()
            self.current_target_key = None
            self.database_tree.clear()
            self.individual_output.clear()
            self.bulk_output.clear()
            self.verification_output.clear()
            self.refresh_targets()
            self.refresh_mapping_editor()
            if self.schema_catalog.engine_id and self.schema_catalog.engine_id != engine_id:
                self.schema_catalog.set_engine(engine_id, clear_on_change=True)
        self._active_engine = engine_id
        if not engine_id:
            self.dialect_badge.setText("Engine: Not selected")
            self.dialect_badge.setStyleSheet(
                "background: #FEF3C7; color: #92400E; border: 1px solid #FDE68A; "
                "border-radius: 6px; padding: 4px 10px; font-size: 11.5px; font-weight: 600;"
            )
        else:
            dialect = get_dialect(engine_id)
            self.dialect_badge.setText(
                f"Engine: {dialect.display_name} | Quote: {dialect.quote_identifier('col')}"
            )
            self.dialect_badge.setStyleSheet(
                "background: #EFF6FF; color: #1E40AF; border: 1px solid #BFDBFE; "
                "border-radius: 6px; padding: 4px 10px; font-size: 11.5px; font-weight: 600;"
            )
        self.update_preview()
        self.update_prompt_preview()

    def update_operation_ui(self, operation):
        is_insert = operation == "INSERT"
        self.column_mapping_table.setColumnHidden(2, is_insert)
        self.insert_options_box.setVisible(is_insert)
        self.insert_select_editor.setVisible(
            is_insert and self.insert_mode_combo.currentText() == "INSERT INTO SELECT"
        )
        self.auto_map_btn.setVisible(True)
        engine_name = get_dialect(self.selected_engine_id()).display_name if self.selected_engine_id() else "target database"
        if is_insert:
            if self.insert_mode_combo.currentText() == "INSERT INTO SELECT":
                self.mapping_help.setText("Enable target columns; SELECT expressions must match the database column order shown. Worksheet rows are not used.")
                self.mapping_help.setToolTip("The SELECT statement supplies values; worksheet headers only select target columns. Identity/sequence columns are omitted.")
            else:
                self.mapping_help.setText(f"Auto-maps matching Excel headers. Identity/sequence columns are handled by {engine_name}.")
                self.mapping_help.setToolTip(f"INSERT maps matching Excel headers automatically. Review each enabled mapping. Identity and generated columns are supplied by {engine_name}.")
        elif operation == "UPSERT":
            self.mapping_help.setText(
                "Check conflict/key columns AND enable columns to insert/update."
            )
            self.mapping_help.setToolTip(
                "Select the key columns used to match existing rows, and map all columns to insert or update."
            )
        elif operation == "DELETE":
            self.mapping_help.setText(
                "Check WHERE key columns and map each key to its Excel value (SELECT preview will also be generated)."
            )
            self.mapping_help.setToolTip(
                "DELETE requires at least one WHERE key column. Review the SELECT verification preview before executing."
            )
        elif operation == "UPDATE":
            self.mapping_help.setText(
                "Check WHERE key columns, then enable and map columns to update."
            )
            self.mapping_help.setToolTip(
                "Choose WHERE key columns separately from Enable. Map each key to its Excel value, "
                "then enable the columns to update. Composite keys are supported."
            )
        else:
            self.mapping_help.setText(
                "Check WHERE key columns and map each key to its Excel value."
            )
            self.mapping_help.setToolTip(
                "Select the WHERE key columns and map each key to its Excel value."
            )
        self.update_prompt_preview()

    def auto_map_current_insert_target(self):
        if not self.current_target_key or self.current_target_key not in self.mapping.targets:
            return
        target = self.mapping.get_target(self.current_target_key)
        if not target.worksheet:
            QMessageBox.information(self, "Worksheet required", "Select a worksheet before mapping Excel columns.")
            return
        headers = self._headers_for_sheet(target.worksheet)
        if self.operation_combo.currentText() in ("INSERT", "UPSERT"):
            if self.operation_combo.currentText() == "UPSERT":
                self.suggest_key_mapping(target, headers)
            self.auto_map_insert_columns(target, headers)
        else:
            self.suggest_key_mapping(target, headers)
        self.refresh_targets()
        self.refresh_mapping_editor()

    def set_schemas(self, schemas):
        self.database_tree.clear()
        for schema in schemas:
            item = QTreeWidgetItem([schema])
            item.setData(0, Qt.ItemDataRole.UserRole, ("schema", schema, None))
            item.addChild(QTreeWidgetItem(["Loading tables..."]))
            self.database_tree.addTopLevelItem(item)

    def _has_live_db(self) -> bool:
        connected = bool(getattr(self.db, "_conn", None) and not self.db._conn.closed)
        selected = self.selected_engine_id()
        engine = getattr(self.db, "engine_id", "postgresql")
        return connected and (not selected or engine == selected)

    def _get_tables_for_schema(self, schema: str) -> list[dict]:
        catalog_tables = self.schema_catalog.get_tables(schema)
        if catalog_tables:
            return catalog_tables
        if self._has_live_db():
            return self.db.get_tables(schema)
        return []

    def _get_columns_for_table(self, schema: str, table: str) -> list[dict]:
        catalog_cols = self.schema_catalog.get_columns(schema, table)
        if catalog_cols:
            return catalog_cols
        if self._has_live_db():
            return self.db.get_columns(schema, table)
        return []

    def refresh_from_catalog(self) -> None:
        self.target_constraints.clear()
        schemas = self.schema_catalog.get_schemas()
        self.set_schemas(schemas)
        for i in range(self.database_tree.topLevelItemCount()):
            self.load_schema_tables(self.database_tree.topLevelItem(i))
            self.database_tree.topLevelItem(i).setExpanded(True)

    def load_schema_tables(self, item):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data or data[0] != "schema":
            return
        if item.data(0, Qt.ItemDataRole.UserRole + 1):
            return
        try:
            _, schema, _ = data
            item.takeChildren()
            for obj in self._get_tables_for_schema(schema):
                table_name = obj["table_name"]
                child = QTreeWidgetItem([table_name])
                child.setData(0, Qt.ItemDataRole.UserRole, ("table", schema, table_name))
                child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                child.setCheckState(0, Qt.CheckState.Unchecked)
                item.addChild(child)
            item.setData(0, Qt.ItemDataRole.UserRole + 1, True)
        except Exception as exc:
            QMessageBox.critical(self, "Table discovery failed", str(exc))

    def set_all_checks(self, state):
        for i in range(self.database_tree.topLevelItemCount()):
            schema_item = self.database_tree.topLevelItem(i)
            if not schema_item.isHidden():
                for j in range(schema_item.childCount()):
                    child = schema_item.child(j)
                    data = child.data(0, Qt.ItemDataRole.UserRole)
                    if data and data[0] == "table":
                        child.setCheckState(0, state)

    def filter_database_tree(self, text):
        needle = text.strip().casefold()
        for i in range(self.database_tree.topLevelItemCount()):
            schema_item = self.database_tree.topLevelItem(i)
            schema_match = needle in schema_item.text(0).casefold()
            visible_children = 0
            for j in range(schema_item.childCount()):
                child = schema_item.child(j)
                data = child.data(0, Qt.ItemDataRole.UserRole)
                visible = not data or data[0] != "table" or not needle or schema_match or needle in child.text(0).casefold()
                child.setHidden(not visible)
                visible_children += int(visible)
            schema_item.setHidden(bool(needle) and not schema_match and visible_children == 0)

    def add_checked_targets(self):
        if not self._has_live_db() and not self.schema_catalog.tables:
            QMessageBox.warning(
                self,
                "Schema required",
                "Connect to a database, import a schema file (CSV/XLSX/JSON), or add a manual table first.",
            )
            return
        added = 0
        for i in range(self.database_tree.topLevelItemCount()):
            schema_item = self.database_tree.topLevelItem(i)
            for j in range(schema_item.childCount()):
                child = schema_item.child(j)
                if child.checkState(0) != Qt.CheckState.Checked:
                    continue
                data = child.data(0, Qt.ItemDataRole.UserRole)
                if not data:
                    continue
                _, schema, table = data
                key = f"{schema}.{table}"
                if key in self.mapping.targets:
                    continue
                try:
                    columns = self._get_columns_for_table(schema, table)
                    target = self.mapping.add_target(schema, table)
                    if self.operation_combo.currentText() == "INSERT":
                        self.mapping.set_insert_mapping_mode(target.target_key, True)
                    self.target_columns[key] = columns
                    added += 1
                except Exception as exc:
                    QMessageBox.warning(self, "Unable to add table", f"{key}\n{exc}")
        self.refresh_targets()
        if added:
            target_key = self.mapping.get_targets()[-1].target_key
            for row in range(self.targets_table.rowCount()):
                if self.targets_table.item(row, 0).data(Qt.ItemDataRole.UserRole) == target_key:
                    self.targets_table.setCurrentCell(row, 0)
                    break
        if added == 0:
            QMessageBox.information(self, "No new targets", "Select checked tables that are not already added.")
        self.update_prompt_preview()

    def add_manual_table_dialog(self):
        engine_id = self.selected_engine_id()
        if not engine_id:
            QMessageBox.warning(self, "Engine required", "Select a target database engine first.")
            return
        dialect = get_dialect(engine_id)
        schema_name, ok1 = QInputDialog.getText(
            self, "Add Manual Table", "Schema name:", text=dialect.default_schema or "default"
        )
        if not ok1:
            return
        table_name, ok2 = QInputDialog.getText(self, "Add Manual Table", "Table name:")
        if not ok2 or not table_name.strip():
            return
        try:
            meta = self.schema_catalog.add_manual_table(engine_id, schema_name, table_name)
            self.refresh_from_catalog()
            target = self.mapping.add_target(meta.schema_name, meta.table_name)
            self.target_columns[target.target_key] = self.schema_catalog.get_columns(meta.schema_name, meta.table_name)
            self.refresh_targets()
            self.current_target_key = target.target_key
            self.refresh_mapping_editor()
            self.update_prompt_preview()
        except Exception as exc:
            QMessageBox.warning(self, "Manual table error", str(exc))

    def add_manual_column_dialog(self):
        if not self.current_target_key or self.current_target_key not in self.mapping.targets:
            QMessageBox.warning(self, "Target required", "Select a target table first.")
            return
        engine_id = self.selected_engine_id()
        if not engine_id:
            QMessageBox.warning(self, "Engine required", "Select a target database engine first.")
            return
        target = self.mapping.get_target(self.current_target_key)
        col_name, ok1 = QInputDialog.getText(self, "Add Manual Column", f"Column name for {target.target_key}:")
        if not ok1 or not col_name.strip():
            return
        data_type, ok2 = QInputDialog.getText(
            self, "Add Manual Column", "Native data type (e.g. varchar(100), integer, unknown):", text="unknown"
        )
        if not ok2:
            return
        is_pk_ans = QMessageBox.question(
            self, "Primary Key?", f"Is '{col_name.strip()}' a primary key column?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        dialect = get_dialect(engine_id)
        if target.target_key not in self.schema_catalog.tables:
            self.schema_catalog.add_manual_table(engine_id, target.schema, target.table)
            for existing in self.target_columns.get(target.target_key, []):
                try:
                    self.schema_catalog.add_manual_column(
                        target.schema, target.table, existing["column_name"],
                        existing.get("data_type", "unknown"),
                        dialect.normalize_data_type(existing.get("data_type", "unknown")),
                        existing.get("is_nullable", "YES"),
                        bool(existing.get("is_primary_key", False)),
                        existing.get("column_default"),
                    )
                except ValueError:
                    pass
        try:
            self.schema_catalog.add_manual_column(
                target.schema,
                target.table,
                col_name.strip(),
                data_type.strip() or "unknown",
                dialect.normalize_data_type(data_type.strip()),
                "NO" if is_pk_ans == QMessageBox.StandardButton.Yes else "YES",
                is_pk_ans == QMessageBox.StandardButton.Yes,
            )
            self.target_columns[target.target_key] = self.schema_catalog.get_columns(target.schema, target.table)
            self.refresh_mapping_editor()
            self.update_prompt_preview()
        except Exception as exc:
            QMessageBox.warning(self, "Manual column error", str(exc))

    def filter_column_mapping_table(self, text: str):
        needle = (text or "").strip().casefold()
        for row in range(self.column_mapping_table.rowCount()):
            col_item = self.column_mapping_table.item(row, 0)
            type_item = self.column_mapping_table.item(row, 1)
            col_text = col_item.text().casefold() if col_item else ""
            type_text = type_item.text().casefold() if type_item else ""
            visible = not needle or needle in col_text or needle in type_text
            self.column_mapping_table.setRowHidden(row, not visible)

    def refresh_targets(self):
        self.targets_table.setRowCount(0)
        for target in self.mapping.get_targets():
            row = self.targets_table.rowCount()
            self.targets_table.insertRow(row)
            values = [target.schema, target.table, target.worksheet or "", f"{len(target.column_map)} mapped"]
            for col, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                item.setToolTip(str(value))
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, target.target_key)
                self.targets_table.setItem(row, col, item)

    def select_target(self):
        selected = self.targets_table.selectedItems()
        if not selected:
            return
        row = selected[0].row()
        key = self.targets_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self.current_target_key = key
        self.refresh_mapping_editor()

    def remove_selected_target(self):
        row = self.targets_table.currentRow()
        if row < 0:
            return
        key = self.targets_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self.mapping.remove_target(key)
        self.target_columns.pop(key, None)
        self.target_constraints.pop(key, None)
        self.current_target_key = None
        self.column_mapping_table.setRowCount(0)
        self.refresh_targets()
        self.mapping_info.setText("Select a target table.")

    def change_mapping_mode(self):
        self.mapping.set_mode(self.mode_combo.currentData())
        self.refresh_targets()
        self.refresh_mapping_editor()

    def get_available_sheets(self):
        is_loaded = getattr(self.excel, "is_loaded", False) or getattr(self.excel, "workbook", None) is not None
        return self.excel.get_sheet_names() if is_loaded else []

    def refresh_workbook(self):
        self.refresh_mapping_editor()

    def _headers_for_sheet(self, sheet):
        if hasattr(self.excel, "get_headers"):
            return self.excel.get_headers(sheet)
        return self.excel.get_sheet_data(sheet)["headers"]

    def _cached_row_count(self, sheet):
        if hasattr(self.excel, "_virtual_sheets") and sheet in self.excel._virtual_sheets:
            return len(self.excel._virtual_sheets[sheet]["rows"])
        if hasattr(self.excel, "_sheet_cache") and sheet in self.excel._sheet_cache:
            return len(self.excel._sheet_cache[sheet][1]["rows"])
        if not hasattr(self.excel, "_sheet_cache"):
            return len(self.excel.get_sheet_data(sheet).get("rows", []))
        return None

    @staticmethod
    def _normalized_column_name(value):
        return "".join(char.casefold() for char in str(value) if char.isalnum())

    def auto_map_insert_columns(self, target, headers):
        """Map only unambiguous matching headers for writable, non-generated columns."""
        def writable(column):
            engine = self.selected_engine_id()
            dialect = get_dialect(engine) if engine else None
            if str(column.get("is_generated", "NEVER")).upper() not in ("NEVER", "NO", "FALSE", "0", ""):
                return False
            identity = str(column.get("is_identity", "NO")).upper() in ("YES", "TRUE", "1")
            sequence = is_sequence_backed(column, dialect)
            if self.operation_combo.currentText() == "UPSERT" and column["column_name"] in target.key_columns:
                return not identity or engine in ("sqlite", "mysql", "mariadb")
            return not identity and not sequence

        all_columns = self.target_columns.get(target.target_key, [])
        for column in all_columns:
            if not writable(column):
                target.column_map.pop(column["column_name"], None)
        db_columns = [c for c in all_columns if writable(c)]
        db_by_normalized = {}
        for column in db_columns:
            db_by_normalized.setdefault(self._normalized_column_name(column["column_name"]), []).append(column["column_name"])
        headers_by_normalized = {}
        for header in headers:
            headers_by_normalized.setdefault(self._normalized_column_name(header), []).append(header)

        for normalized, db_names in db_by_normalized.items():
            matching_headers = headers_by_normalized.get(normalized, [])
            if len(db_names) != 1 or len(matching_headers) != 1:
                continue
            db_name = db_names[0]
            existing_header = target.column_map.get(db_name)
            if existing_header not in headers:
                target.column_map[db_name] = matching_headers[0]

    def suggest_key_mapping(self, target, headers):
        columns = self.target_columns.get(target.target_key, [])
        key_names = set(target.key_columns) or {column["column_name"] for column in columns if column.get("is_primary_key")}
        by_header = {}
        for header in headers:
            by_header.setdefault(self._normalized_column_name(header), []).append(header)
        for column in columns:
            name = column["column_name"]
            if name not in key_names or target.column_map.get(name) in headers:
                continue
            matches = by_header.get(self._normalized_column_name(name), [])
            if len(matches) == 1:
                target.column_map[name] = matches[0]

    def on_operation_changed(self, operation):
        for target in self.mapping.get_targets():
            self.mapping.set_insert_mapping_mode(target.target_key, operation == "INSERT")
        if operation != "INSERT" or not (getattr(self.excel, "is_loaded", False) or getattr(self.excel, "workbook", None) is not None):
            self.refresh_targets()
            self.refresh_mapping_editor()
            self.update_preview()
            return
        for target in self.mapping.get_targets():
            if target.worksheet and target.worksheet in self.get_available_sheets():
                headers = self._headers_for_sheet(target.worksheet)
                self.auto_map_insert_columns(target, headers)
        self.refresh_targets()
        self.refresh_mapping_editor()
        self.update_preview()

    def clear_workbook(self):
        for target in self.mapping.get_targets():
            target.worksheet = None
            target.column_map.clear()
            target.insert_column_map.clear()
            target.standard_column_map.clear()
            target.insert_mapping_initialized = False
        self.worksheet_combo.clear()
        self.worksheet_combo.setEnabled(False)
        self.refresh_targets()
        self.refresh_mapping_editor()

    def change_worksheet(self, worksheet):
        if not worksheet:
            return
        if self.mapping.mode == MappingService.SHARED:
            self.mapping.set_shared_worksheet(worksheet)
        elif self.current_target_key:
            self.mapping.set_worksheet(self.current_target_key, worksheet)
        if self.operation_combo.currentText() == "INSERT":
            for target in self.mapping.get_targets():
                if target.worksheet and target.worksheet in self.get_available_sheets():
                    self.auto_map_insert_columns(target, self._headers_for_sheet(target.worksheet))
        self.refresh_targets()
        self.refresh_mapping_editor()

    def refresh_mapping_editor(self):
        self._loading_mapping_editor = True
        self.column_mapping_table.setRowCount(0)
        sheets = self.get_available_sheets()
        self.worksheet_combo.blockSignals(True)
        self.worksheet_combo.clear()
        self.worksheet_combo.addItems(sheets)
        self.worksheet_combo.setEnabled(bool(sheets))
        if not self.current_target_key or self.current_target_key not in self.mapping.targets:
            self.worksheet_combo.blockSignals(False)
            self._loading_mapping_editor = False
            return
        target = self.mapping.get_target(self.current_target_key)
        selected = self.mapping.shared_worksheet if self.mapping.mode == MappingService.SHARED else target.worksheet
        if not selected and sheets:
            selected = sheets[0]
            if self.mapping.mode == MappingService.SHARED:
                self.mapping.set_shared_worksheet(selected)
            else:
                self.mapping.set_worksheet(self.current_target_key, selected)
            target = self.mapping.get_target(self.current_target_key)
        if selected in sheets:
            self.worksheet_combo.setCurrentText(selected)
        self.worksheet_combo.blockSignals(False)
        self.mapping_info.setText(f"Mapping: {target.target_key}")
        worksheet = selected if selected in sheets else None
        if not worksheet:
            self.mapping_status.setText("Select a worksheet.")
            self._loading_mapping_editor = False
            return
        try:
            headers = self._headers_for_sheet(worksheet)
            db_columns = self.target_columns[self.current_target_key]
            self.column_mapping_table.setRowCount(len(db_columns))
            if self.operation_combo.currentText() == "INSERT":
                self.auto_map_insert_columns(target, headers)
            stale = self.mapping.clear_invalid_column_mappings(self.current_target_key, headers)
            for row, column in enumerate(db_columns):
                db_col = column["column_name"]
                self.column_mapping_table.setItem(row, 0, QTableWidgetItem(db_col))
                type_item = QTableWidgetItem(column["data_type"])
                generated = (
                    str(column.get("is_identity", "NO")).upper() in ("YES", "TRUE", "1")
                    or str(column.get("is_generated", "NEVER")).upper() != "NEVER"
                )
                engine = self.selected_engine_id()
                sequence_backed = is_sequence_backed(column, get_dialect(engine) if engine else None)
                if generated:
                    type_item.setToolTip("Generated by PostgreSQL; INSERT mapping is disabled.")
                elif sequence_backed:
                    type_item.setToolTip("Sequence default detected; the generated SQL will use this default.")
                self.column_mapping_table.setItem(row, 1, type_item)
                key_item = QTableWidgetItem("PK" if column.get("is_primary_key") else "")
                key_item.setFlags(key_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                key_item.setCheckState(Qt.CheckState.Checked if db_col in target.key_columns else Qt.CheckState.Unchecked)
                key_item.setData(Qt.ItemDataRole.UserRole, db_col)
                self.column_mapping_table.setItem(row, 2, key_item)
                enabled = db_col in target.column_map
                checkbox = QCheckBox("")
                checkbox.setStyleSheet("QCheckBox { margin-left: 24px; }")
                checkbox.setChecked(enabled)
                if self.operation_combo.currentText() == "INSERT" and (generated or sequence_backed):
                    checkbox.setEnabled(False)
                    checkbox.setToolTip("This value is generated by PostgreSQL and does not need an Excel mapping.")
                checkbox.setProperty("db_col", db_col)
                # toggled(bool) avoids enum/integer conversion differences across Qt versions.
                checkbox.toggled.connect(
                    lambda checked, key=db_col, target_key=self.current_target_key:
                    self.toggle_column_mapping(target_key, key, checked)
                )
                self.column_mapping_table.setCellWidget(row, 3, checkbox)
                combo = SearchableComboBox()
                combo.setMinimumWidth(0)
                combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                combo.addItem("-- Not mapped --", "")
                combo.addItems(headers)
                combo.setToolTip(
                    "Choose the Excel header containing the value for this database column."
                )
                if target.column_map.get(db_col) in headers:
                    combo.setCurrentText(target.column_map[db_col])
                combo.setEnabled(enabled)
                if self.operation_combo.currentText() == "INSERT" and (generated or sequence_backed):
                    combo.setEnabled(False)
                combo.currentTextChanged.connect(
                    lambda source, key=db_col, target_key=self.current_target_key:
                    self.update_column_mapping(target_key, key, source)
                )
                self.column_mapping_table.setCellWidget(row, 4, combo)
                source = SearchableComboBox()
                source.setMinimumWidth(0)
                source.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                source.addItems(["Excel Value", "SQL Expression / Subquery", "NULL"])
                selected_source = (target.value_sources or {}).get(db_col, "EXCEL")
                source.setCurrentIndex({"EXCEL": 0, "EXPRESSION": 1, "NULL": 2}.get(selected_source, 0))
                if self.operation_combo.currentText() == "INSERT" and (generated or sequence_backed):
                    source.setEnabled(False)
                source.currentIndexChanged.connect(
                    lambda index, key=db_col, target_key=self.current_target_key:
                    self.set_value_source(target_key, key, ["EXCEL", "EXPRESSION", "NULL"][index])
                )
                self.column_mapping_table.setCellWidget(row, 5, source)
                expression = QPlainTextEdit((target.sql_expressions or {}).get(db_col, ""))
                expression.setObjectName("sqlExpressionEditor")
                expression.setPlaceholderText("SQL expression or scalar SELECT subquery")
                expression.setMinimumWidth(0)
                expression.setMaximumHeight(40)
                expression.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
                expression.textChanged.connect(
                    lambda key=db_col, target_key=self.current_target_key, editor=expression:
                    self.set_sql_expression(target_key, key, editor.toPlainText())
                )
                self.column_mapping_table.setCellWidget(row, 6, expression)
                expression.setEnabled(selected_source == "EXPRESSION")
                if self.operation_combo.currentText() == "INSERT" and (generated or sequence_backed):
                    expression.setEnabled(False)
                transform = SearchableComboBox()
                for label, value in (("None", "none"), ("Trim", "trim"), ("Uppercase", "upper"), ("Lowercase", "lower"), ("Date (ISO)", "date"), ("Number", "number"), ("Blank to NULL", "blank_to_null")):
                    transform.addItem(label, value)
                selected_transform = (target.transformations or {}).get(db_col, "none")
                index = transform.findData(selected_transform)
                if index >= 0:
                    transform.setCurrentIndex(index)
                transform.currentIndexChanged.connect(lambda _index, key=db_col, target_key=self.current_target_key, combo=transform: self.set_transformation(target_key, key, combo.currentData()))
                self.column_mapping_table.setCellWidget(row, 7, transform)
            self._loading_mapping_editor = False
            self.update_mapping_status()
            if stale:
                self.mapping_status.setText(
                    "Mapping needs attention: " + ", ".join(column for column, _ in stale)
                    + " has an Excel source missing from this worksheet. Choose a new source or disable mapping."
                )
        except Exception as exc:
            self._loading_mapping_editor = False
            QMessageBox.critical(self, "Mapping error", str(exc))

    def update_key_columns(self, item):
        if self._loading_mapping_editor or not self.current_target_key or item.column() != 2:
            return
        db_col = item.data(Qt.ItemDataRole.UserRole)
        target = self.mapping.get_target(self.current_target_key)
        keys = list(target.key_columns)
        if item.checkState() == Qt.CheckState.Checked and db_col not in keys:
            keys.append(db_col)
        elif item.checkState() == Qt.CheckState.Unchecked and db_col in keys:
            keys.remove(db_col)
        self.mapping.set_key_columns(self.current_target_key, keys)
        self.update_mapping_status()
        self.update_preview()

    def update_column_mapping(self, target_key, db_col, excel_col):
        self.mapping.set_column_mapping(target_key, db_col, "" if excel_col == "-- Not mapped --" else excel_col)
        self.refresh_targets()
        self.update_mapping_status()
        self.update_preview()

    def toggle_column_mapping(self, target_key, db_col, enabled):
        combo = None
        for row in range(self.column_mapping_table.rowCount()):
            item = self.column_mapping_table.item(row, 0)
            if item and item.text() == db_col:
                combo = self.column_mapping_table.cellWidget(row, 4)
                break
        if combo is not None:
            combo.setEnabled(enabled)
        if not enabled:
            self.mapping.set_column_mapping(target_key, db_col, "")
        elif combo is not None and combo.currentData():
            self.mapping.set_column_mapping(target_key, db_col, combo.currentData())
        self.refresh_targets()
        self.update_mapping_status()
        self.update_preview()

    def set_value_source(self, target_key, db_col, source):
        target = self.mapping.get_target(target_key)
        target.value_sources[db_col] = source
        for row in range(self.column_mapping_table.rowCount()):
            item = self.column_mapping_table.item(row, 0)
            if item and item.text() == db_col:
                editor = self.column_mapping_table.cellWidget(row, 6)
                editor.setEnabled(source == "EXPRESSION")
                break
        self.update_preview()

    def set_sql_expression(self, target_key, db_col, expression):
        self.mapping.get_target(target_key).sql_expressions[db_col] = expression
        self.update_preview()

    def set_transformation(self, target_key, db_col, transformation):
        if self._loading_mapping_editor:
            return
        target = self.mapping.get_target(target_key)
        if transformation in (None, "", "none"):
            target.transformations.pop(db_col, None)
        else:
            target.transformations[db_col] = transformation
        self.update_preview()

    def update_mapping_status(self, *args):
        if not self.current_target_key:
            self.mapping_status.setText("No mapping configured.")
            return
        target = self.mapping.get_target(self.current_target_key)
        if not target.worksheet:
            self.mapping_status.setText(
                "Select a worksheet. Then map Excel headers to database columns."
            )
            return
        try:
            headers = self._headers_for_sheet(target.worksheet)
            result = self.mapping.validate_mapping(self.current_target_key, headers)
            mapped_keys = [
                key for key in target.key_columns
                if key in target.column_map and target.column_map[key] in headers
            ]
            update_columns = [
                column for column in target.column_map
                if column not in target.key_columns
                and target.column_map[column] in headers
            ]
            status = (
                f"Mapped: {len(target.column_map)} | "
                f"WHERE keys: {', '.join(mapped_keys) or 'none'} | "
                f"SET values: {', '.join(update_columns) or 'none'}"
            )
            if self.operation_combo.currentText() == "UPDATE" and not update_columns:
                status += " — Choose an Excel source for at least one non-key column to update."
            elif not result["valid"]:
                status += " — " + " ".join(result["errors"])
            self.mapping_status.setText(status)
        except Exception as exc:
            self.mapping_status.setText(str(exc))

    def get_all_source_rows(self):
        target = self.mapping.get_target(self.current_target_key) if self.current_target_key else None
        worksheet = target.worksheet if target else None
        if not worksheet:
            return []
        return self.excel.get_sheet_data(worksheet)["rows"]

    def update_preview(self, *args):
        lines = [f"Operation: {self.operation_combo.currentText()}"]
        for target in self.mapping.get_targets():
            set_columns = [
                column for column in target.column_map
                if column not in target.key_columns
            ]
            lines.append(
                f"{target.target_key} | worksheet={target.worksheet or 'None'} "
                f"| WHERE keys={', '.join(target.key_columns) or 'None'} "
                f"| SET columns={', '.join(set_columns) or 'None'}"
            )
        if self.current_target_key:
            target = self.mapping.get_target(self.current_target_key)
            if target.worksheet:
                count = self._cached_row_count(target.worksheet)
                lines.append(f"Source row count: {count if count is not None else 'available after generation'}")
        self.preview_text.setPlainText("\n".join(lines))

    def _constraints_for_target(self, target):
        if target.target_key not in self.target_constraints:
            if self._has_live_db():
                try:
                    constraints = self.db.get_unique_constraints(target.schema, target.table)
                    known = True
                except Exception:
                    constraints, known = [], False
            else:
                constraints = self.schema_catalog.get_unique_constraints(target.schema, target.table)
                known = self.schema_catalog.constraints_known(target.schema, target.table)
            self.target_constraints[target.target_key] = (constraints, known)
        return self.target_constraints[target.target_key]

    def _to_query_target(self, target):
        try:
            columns = self.target_columns[target.target_key]
        except KeyError as exc:
            raise ValueError(
                f"Database column metadata is not loaded for {target.target_key}."
            ) from exc
        constraints, known = self._constraints_for_target(target)
        return QueryTarget(
            schema=target.schema,
            table=target.table,
            columns=columns,
            worksheet=target.worksheet,
            column_map=target.column_map,
            key_columns=target.key_columns,
            value_sources=target.value_sources,
            sql_expressions=target.sql_expressions,
            insert_mode="SELECT" if self.insert_mode_combo.currentText() == "INSERT INTO SELECT" else "VALUES",
            insert_select_sql=self.insert_select_editor.toPlainText(),
            unique_constraints=constraints,
            constraint_metadata_known=known,
            transformations=target.transformations,
        )

    def generate_sql(self):
        if self._generation_thread is not None:
            if self._generation_worker:
                self._generation_worker.cancel()
            self.generate_btn.setText("Cancelling...")
            return
        engine_id = self.selected_engine_id()
        if not engine_id:
            QMessageBox.warning(self, "Database engine required", "Select a target database engine first.")
            return
        if not self._has_live_db() and not self.target_columns:
            QMessageBox.warning(self, "Schema required", "Connect to a database, import a schema, or add a manual table first.")
            return
        if not (getattr(self.excel, "is_loaded", False) or getattr(self.excel, "workbook", None) is not None):
            QMessageBox.warning(self, "Input data required", "Load an Excel/TSV/CSV file or paste clipboard data first.")
            return
        if not self.mapping.get_targets():
            QMessageBox.warning(self, "Targets required", "Add at least one target table.")
            return
        dialect = get_dialect(engine_id)
        operation = self.operation_combo.currentText()
        target_env = self.env_combo.currentText()
        inputs = []
        excel_service = self.excel
        for mapping in self.mapping.get_targets():
            if not mapping.worksheet:
                QMessageBox.warning(self, "Worksheet required", f"Select a worksheet for {mapping.target_key}.")
                return
            try:
                target = deepcopy(self._to_query_target(mapping))
                headers = self._headers_for_sheet(mapping.worksheet)
                sheet = mapping.worksheet
                path = getattr(excel_service, "file_path", None)
                if path and getattr(excel_service, "workbook", None) is not None:
                    loader = lambda file=path, name=sheet, cancelled=None: ExcelService.read_sheet_file(file, name, cancelled)
                else:
                    loader = lambda service=excel_service, name=sheet: service.get_sheet_data(name)
                inputs.append(GenerationInput(target, [], headers, loader=loader))
            except Exception as exc:
                QMessageBox.warning(self, "Input error", f"{mapping.target_key}: {exc}")
                return
        policy = ValidationPolicy(strict=self.strict_checkbox.isChecked(), require_verified=self.require_verified_checkbox.isChecked())
        options = GenerationOptions(variant=self.export_variant_combo.currentData(), batch_size=self.batch_size_spin.value(),
                                    transaction=self.transaction_checkbox.isChecked(), separate_verification=self.separate_verification_checkbox.isChecked(),
                                    check_syntax=self.syntax_checkbox.isChecked())
        self._generation_targets = [item.target.target_key for item in inputs]
        self._generation_mapping_snapshot = {item.target.target_key: {"worksheet": item.target.worksheet, "column_map": item.target.column_map,
                                                                      "key_columns": item.target.key_columns, "value_sources": item.target.value_sources,
                                                                      "transformations": item.target.transformations} for item in inputs}
        self._generation_environment = target_env
        self._pending_fingerprint = self.configuration_fingerprint()
        self._generation_dialect_name = dialect.display_name
        self._generation_thread = QThread(self)
        self._generation_worker = GenerationWorker(GenerationService(dialect), operation, inputs, environment=target_env,
                                                   expected_rows=self.expected_rows_spin.value() or None, policy=policy, options=options)
        self._generation_worker.moveToThread(self._generation_thread)
        self._generation_thread.started.connect(self._generation_worker.run)
        self._generation_worker.finished.connect(self._on_generation_finished)
        self._generation_worker.failed.connect(self._on_generation_failed)
        self._generation_worker.progress.connect(self._on_generation_progress)
        self._generation_worker.finished.connect(self._generation_thread.quit, Qt.ConnectionType.DirectConnection)
        self._generation_worker.failed.connect(self._generation_thread.quit, Qt.ConnectionType.DirectConnection)
        self._generation_thread.finished.connect(self._generation_worker.deleteLater, Qt.ConnectionType.DirectConnection)
        self._generation_thread.finished.connect(self._generation_thread.deleteLater)
        self._generation_thread.finished.connect(self._clear_generation_thread)
        self.generate_btn.setText("Cancel generation")
        self.generation_progress.setValue(0)
        self.generation_progress.setVisible(True)
        self._generation_thread.start()

    def _on_generation_progress(self, done, total):
        self.generation_progress.setValue(int(done * 100 / max(total, 1)))

    def _clear_generation_thread(self):
        self._generation_thread = None
        self._generation_worker = None
        self.generate_btn.setText("Generate SQL")
        self.generation_progress.setVisible(False)

    def stop_generation(self):
        if self._generation_worker:
            self._generation_worker.cancel()
        if self._generation_thread:
            self._generation_thread.wait()

    def _on_generation_failed(self, message):
        QMessageBox.critical(self, "Generation failed", message)

    def _on_generation_finished(self, report):
        self._last_report = report
        self._generation_fingerprint = self._pending_fingerprint
        self.risk_label.setText(f"RISK: {report.risk}")
        self.preview_text.setPlainText(f"Database Engine: {self._generation_dialect_name}\nEnvironment: {self._generation_environment} | Operation: {report.operation}\n\n{report.diagnostics()}")
        self._last_diagnostics = report.diagnostics()
        self.render_cell_problems()
        if not report.valid:
            self.individual_output.clear()
            self.bulk_output.clear()
            self.verification_output.clear()
            if report.cancelled:
                QMessageBox.information(self, "Generation cancelled", "No SQL was exported.")
            else:
                self._show_blocked_dialog(report.errors)
                self.history.add_entry(report.operation, self._generation_targets, 0, "blocked", engine_id=report.engine_id)
            return
        self.individual_output.setPlainText(report.individual_sql)
        self.bulk_output.setPlainText(report.bulk_sql)
        self.verification_output.setPlainText(report.verification_sql)
        self.workspace_tabs.setCurrentIndex(1)
        self.update_prompt_preview()
        self.history.add_entry(report.operation, self._generation_targets, report.row_count, "generated",
                               sql_text=report.individual_sql + "\n\n" + report.bulk_sql, engine_id=report.engine_id,
                               mapping_snapshot=self._generation_mapping_snapshot)
        QMessageBox.information(self, "SQL generated", f"Engine: {self._generation_dialect_name}\nRisk: {report.risk}\nWarnings: {len(report.warnings)}")

    @staticmethod
    def _build_diagnostics(operation, risk, errors, warnings, cell_problem_lines, cell_problem_total):
        lines = [f"Operation: {operation}", f"Risk: {risk}", f"Errors: {len(errors)}"]
        lines.extend(f"  {item}" for item in errors)
        lines.append(f"Warnings: {len(warnings)}")
        lines.extend(f"  {item}" for item in warnings)
        lines.append(f"Value problems: {cell_problem_total}")
        # Cell values are intentionally left out of copied diagnostics.
        for item in cell_problem_lines[:200]:
            location, _, rest = item.partition(" (Excel ")
            reason = item.rsplit(" - ", 1)[-1]
            lines.append(f"  {location} - {reason}")
        return "\n".join(lines)

    def _show_blocked_dialog(self, errors, limit=12):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Generation blocked")
        text = "\n".join(errors[:limit])
        if len(errors) > limit:
            text += f"\n... and {len(errors) - limit} more. Use 'Show Details' or the preview panel for the full list."
        box.setText(text)
        box.setDetailedText("\n".join(errors))
        box.exec()

    def render_cell_problems(self, *_args):
        if not hasattr(self, "diagnostics_table"):
            return
        problems = self._last_report.cell_problems if self._last_report else []
        needle = self.diagnostics_filter.text().strip().casefold()
        filtered = [item for item in problems if not needle or needle in " ".join(str(item.get(key, "")) for key in ("target", "worksheet", "column", "header", "reason")).casefold()]
        self.diagnostics_table.setRowCount(len(filtered))
        for row, item in enumerate(filtered):
            values = [item.get("target", ""), item.get("worksheet", ""), str(item.get("row", "")), item.get("column", ""), item.get("reason", ""), item.get("value", "") if self.diagnostics_show_values.isChecked() else ""]
            for column, value in enumerate(values):
                self.diagnostics_table.setItem(row, column, QTableWidgetItem(str(value)))

    def export_issues(self):
        if not self._last_report or not self._last_report.cell_problems:
            QMessageBox.information(self, "No issues", "Generate SQL with cell validation issues first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export validation issues", str(self._last_export_dir), "CSV files (*.csv)")
        if not path:
            return
        import csv
        try:
            with Path(path).open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["target", "worksheet", "row", "column", "header", "reason", "value"])
                writer.writeheader()
                for item in self._last_report.cell_problems:
                    record = {key: item.get(key, "") for key in writer.fieldnames}
                    if not self.diagnostics_show_values.isChecked():
                        record["value"] = ""
                    writer.writerow(record)
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        self._last_export_dir = Path(path).parent
        QMessageBox.information(self, "Issues exported", path)

    def copy_diagnostics(self):
        if not self._last_diagnostics:
            QMessageBox.information(self, "No diagnostics", "Generate SQL first.")
            return
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self._last_diagnostics)

    def find_in_output(self):
        from PySide6.QtGui import QTextCursor
        text = self.output_search.text()
        editor = self.output_tabs.currentWidget()
        if not text or not isinstance(editor, QTextEdit):
            return
        if not editor.find(text):
            cursor = editor.textCursor()
            cursor.movePosition(QTextCursor.MoveOperation.Start)
            editor.setTextCursor(cursor)
            editor.find(text)

    def copy_output(self, widget):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(widget.toPlainText())

    def configuration_fingerprint(self):
        import json
        from pathlib import Path
        data = [self.selected_engine_id(), self.operation_combo.currentText(), self.env_combo.currentText(), self.expected_rows_spin.value(),
                self.strict_checkbox.isChecked(), self.require_verified_checkbox.isChecked(), self.batch_size_spin.value(), self.separate_verification_checkbox.isChecked(), self.syntax_checkbox.isChecked(),
                self.export_variant_combo.currentData(), self.transaction_checkbox.isChecked(), self.insert_mode_combo.currentText(), self.insert_select_editor.toPlainText()]
        for item in self.mapping.get_targets():
            data.append([item.target_key, item.worksheet, sorted(item.column_map.items()), list(item.key_columns), sorted(item.value_sources.items()), sorted(item.sql_expressions.items()), sorted(item.transformations.items()), self.target_columns.get(item.target_key, []), self.target_constraints.get(item.target_key)])
        if hasattr(self.excel, "input_fingerprint"):
            data.append(self.excel.input_fingerprint())
        else:
            path = getattr(self.excel, "file_path", None)
            if path:
                try:
                    stat = Path(path).stat()
                    data.append([str(path), stat.st_mtime_ns, stat.st_size])
                except OSError:
                    data.append([str(path), None])
        return json.dumps(data, sort_keys=True, default=str)

    def export_sql(self):
        if not self.individual_output.toPlainText() and not self.bulk_output.toPlainText():
            QMessageBox.warning(self, "Nothing to export", "Generate SQL first.")
            return
        if self._generation_fingerprint and self._generation_fingerprint != self.configuration_fingerprint():
            QMessageBox.warning(self, "Configuration changed", "The mapping, input, or safety settings changed after generation. Generate SQL again before exporting.")
            return
        review = QMessageBox.question(
            self,
            "Review generated SQL",
            "Confirm that you reviewed the SQL preview before exporting.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if review != QMessageBox.StandardButton.Yes:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export SQL", str(self._last_export_dir), "SQL files (*.sql)")
        if not path:
            return
        self._last_export_dir = Path(path).parent
        engine_id = self.selected_engine_id()
        engine_name = get_dialect(engine_id).display_name if engine_id else ""
        try:
            ExportService.export_sql(
                path,
                self.operation_combo.currentText(),
                [t.target_key for t in self.mapping.get_targets()],
                self.individual_output.toPlainText(),
                self.bulk_output.toPlainText(),
                engine_name=engine_name,
                engine_id=engine_id,
                variant=self.export_variant_combo.currentData(),
                transaction=self.transaction_checkbox.isChecked(),
            )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        QMessageBox.information(self, "Export complete", path)

    def export_rollback(self):
        if not self._last_report or not self._last_report.valid:
            QMessageBox.information(self, "No rollback guidance", "Generate valid SQL first.")
            return
        if self._generation_fingerprint and self._generation_fingerprint != self.configuration_fingerprint():
            QMessageBox.warning(self, "Configuration changed", "Generate SQL again before exporting rollback guidance.")
            return
        if self._last_report.operation not in ("INSERT", "UPDATE", "DELETE", "UPSERT"):
            QMessageBox.information(self, "No rollback required", "SELECT does not modify data.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export rollback guidance", str(self._last_export_dir), "SQL files (*.sql)")
        if not path:
            return
        try:
            Path(path).write_text(ExportService.rollback_plan(self._last_report.operation, self._generation_targets, self._last_report.engine_id, row_count=self._last_report.row_count), encoding="utf-8")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        self._last_export_dir = Path(path).parent
        QMessageBox.information(self, "Rollback guidance exported", path)

    def export_verification(self):
        if self._generation_fingerprint and self._generation_fingerprint != self.configuration_fingerprint():
            QMessageBox.warning(self, "Configuration changed", "Generate SQL again before exporting verification statements.")
            return
        sql = self.verification_output.toPlainText()
        if not sql:
            QMessageBox.information(self, "No verification SQL", "Enable 'Separate verification SELECTs' and generate UPDATE or DELETE SQL first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export verification SELECTs", str(self._last_export_dir), "SQL files (*.sql)")
        if not path:
            return
        try:
            Path(path).write_text(sql, encoding="utf-8")
        except OSError as exc:
            QMessageBox.warning(self, "Export failed", str(exc))
            return
        self._last_export_dir = Path(path).parent
        QMessageBox.information(self, "Verification exported", path)

    def open_output_folder(self):
        folder = self._last_export_dir
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def update_prompt_preview(self, *args):
        engine_id = self.selected_engine_id()
        if not engine_id:
            self.prompt_preview.setPlainText(
                "Select a target database engine in the toolbar to preview the Codex prompt."
            )
            return
        targets = []
        for t in self.mapping.get_targets():
            try:
                targets.append(self._to_query_target(t))
            except ValueError:
                pass
        spreadsheet_lines = []
        if getattr(self.excel, "is_loaded", False) or getattr(self.excel, "workbook", None) is not None:
            for sheet in self.get_available_sheets()[:3]:
                try:
                    headers = self._headers_for_sheet(sheet)
                    count = self._cached_row_count(sheet)
                    spreadsheet_lines.append(
                        f"- Worksheet '{sheet}': {str(count) + ' rows' if count is not None else 'row count not loaded'}, headers: {', '.join(headers)}"
                    )
                except Exception:
                    pass
        ctx = PromptContext(
            engine_id=engine_id,
            db_version=self.version_input.text(),
            operation=self.operation_combo.currentText(),
            target_environment=self.env_combo.currentText(),
            expected_affected_rows=self.expected_rows_spin.value() or None,
            task_instructions=self.task_instructions_input.toPlainText(),
            set_details=self.set_details_input.text(),
            where_conditions=self.where_conditions_input.text(),
            additional_context=self.additional_context_input.toPlainText(),
            targets=targets,
            spreadsheet_summary="\n".join(spreadsheet_lines),
        )
        self.prompt_preview.setPlainText(PromptBuilder.build_prompt(ctx))

    def copy_codex_prompt(self):
        if not self.selected_engine_id():
            QMessageBox.warning(self, "Database engine required", "Select a target database engine first.")
            return
        self.update_prompt_preview()
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.prompt_preview.toPlainText())
        QMessageBox.information(self, "Codex prompt copied", "Prompt copied to clipboard.")
