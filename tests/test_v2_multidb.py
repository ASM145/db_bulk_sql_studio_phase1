import json
import os
import tempfile
import unittest
from datetime import date
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from openpyxl import Workbook
from PySide6.QtWidgets import QApplication

from app.dialects import default_registry, get_dialect
from app.excel_service import ExcelService
from app.query.prompt_builder import PromptBuilder, PromptContext
from app.query.query_models import QueryTarget
from app.query.query_validator import QueryValidator
from app.query.sql_generator import SqlGenerator
from app.query_builder_tab import QueryBuilderTab
from app.schema import SchemaCatalog, SchemaImporter


def make_target(schema="crm", table="orders", extra_cols=None):
    cols = [
        {"column_name": "id", "data_type": "integer", "is_nullable": "NO", "is_primary_key": True, "is_identity": "NO", "is_generated": "NEVER", "column_default": None, "is_verified": True},
        {"column_name": "code", "data_type": "varchar(20)", "is_nullable": "NO", "is_primary_key": False, "is_identity": "NO", "is_generated": "NEVER", "column_default": None, "is_verified": True},
        {"column_name": "active", "data_type": "boolean", "is_nullable": "YES", "is_primary_key": False, "is_identity": "NO", "is_generated": "NEVER", "column_default": None, "is_verified": True},
    ]
    if extra_cols:
        cols.extend(extra_cols)
    return QueryTarget(
        schema=schema,
        table=table,
        columns=cols,
        worksheet="Sheet1",
        column_map={"id": "ID", "code": "Code", "active": "Active"},
        key_columns=["id"],
    )


class DialectRegistryTests(unittest.TestCase):
    EXPECTED_ENGINES = (
        "postgresql", "mysql", "sqlserver", "oracle", "sqlite",
        "mariadb", "db2", "snowflake", "redshift",
    )

    def test_all_nine_dialects_registered(self):
        for engine_id in self.EXPECTED_ENGINES:
            self.assertTrue(default_registry.has(engine_id), f"Missing dialect: {engine_id}")
            dialect = get_dialect(engine_id)
            self.assertEqual(dialect.engine_id, engine_id)

    def test_empty_engine_raises(self):
        with self.assertRaises(ValueError):
            get_dialect("")

    def test_identifier_quoting_and_pagination_per_dialect(self):
        self.assertEqual(get_dialect("postgresql").quote_identifier("col"), '"col"')
        self.assertEqual(get_dialect("mysql").quote_identifier("col"), "`col`")
        self.assertEqual(get_dialect("mariadb").quote_identifier("col"), "`col`")
        self.assertEqual(get_dialect("sqlserver").quote_identifier("col"), "[col]")
        self.assertEqual(get_dialect("oracle").quote_identifier("COL"), '"COL"')

        self.assertEqual(get_dialect("postgresql").format_pagination(10, 20), "LIMIT 10 OFFSET 20")
        self.assertEqual(get_dialect("sqlserver").format_pagination(10, 20), "OFFSET 20 ROWS FETCH NEXT 10 ROWS ONLY")
        self.assertEqual(get_dialect("oracle").format_pagination(10, 0), "OFFSET 0 ROWS FETCH NEXT 10 ROWS ONLY")


class MultiDialectSqlGenerationTests(unittest.TestCase):
    ROWS = [
        {"ID": 1, "Code": "0042", "Active": True},
        {"ID": 2, "Code": "0099", "Active": False},
    ]

    def test_all_dialects_select_insert_update_delete(self):
        for engine_id in DialectRegistryTests.EXPECTED_ENGINES:
            dialect = get_dialect(engine_id)
            gen = SqlGenerator(dialect=dialect)
            target = make_target()

            ind_sel, bulk_sel = gen.generate("SELECT", target, self.ROWS, ["id"])
            self.assertIn("SELECT * FROM", ind_sel)
            self.assertIn("OR", bulk_sel)

            ind_ins, bulk_ins = gen.generate("INSERT", target, self.ROWS)
            self.assertIn("'0042'", ind_ins)  # Leading zeroes preserved!
            self.assertTrue(bulk_ins)
            if engine_id == "oracle":
                self.assertIn("INSERT ALL", bulk_ins)
                self.assertIn("SELECT 1 FROM DUAL;", bulk_ins)

            ind_upd, bulk_upd = gen.generate("UPDATE", target, self.ROWS, ["id"])
            self.assertIn("UPDATE", ind_upd)
            self.assertIn("Verification SELECT preview", bulk_upd)
            if engine_id in ("sqlserver", "oracle", "db2"):
                self.assertTrue("MERGE INTO" in bulk_upd or "INNER JOIN (VALUES" in bulk_upd)

            ind_del, bulk_del = gen.generate("DELETE", target, self.ROWS, ["id"])
            self.assertIn("DELETE FROM", ind_del)
            self.assertIn("Verification SELECT preview", bulk_del)
            self.assertIn("DELETE FROM", bulk_del)

    def test_upsert_across_dialects_and_redshift_unsupported(self):
        target = make_target()
        _, pg_bulk = SqlGenerator("postgresql").generate("UPSERT", target, self.ROWS, ["id"])
        self.assertIn("ON CONFLICT", pg_bulk)

        _, my_bulk = SqlGenerator("mysql").generate("UPSERT", target, self.ROWS, ["id"])
        self.assertIn("ON DUPLICATE KEY UPDATE", my_bulk)

        _, ms_bulk = SqlGenerator("sqlserver").generate("UPSERT", target, self.ROWS, ["id"])
        self.assertIn("MERGE INTO", ms_bulk)

        _, ora_bulk = SqlGenerator("oracle").generate("UPSERT", target, self.ROWS, ["id"])
        self.assertIn("MERGE INTO", ora_bulk)

        with self.assertRaises(ValueError):
            SqlGenerator("redshift").generate("UPSERT", target, self.ROWS, ["id"])

    def test_oracle_date_and_boolean_literals(self):
        ora = get_dialect("oracle")
        self.assertEqual(ora.serialize_literal(True), "1")
        self.assertEqual(ora.serialize_literal(date(2026, 5, 1)), "DATE '2026-05-01'")
        self.assertEqual(ora.serialize_literal(b"\xab\xcd"), "HEXTORAW('abcd')")


class SchemaImportAndCatalogTests(unittest.TestCase):
    def test_csv_xlsx_json_import_and_engine_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            csv_file = tmp_path / "mysql_schema.csv"
            csv_file.write_text(
                "schema_name,table_name,column_name,data_type,is_nullable,is_primary_key\n"
                "sales,orders,id,bigint,NO,YES\n"
                "sales,orders,amount,decimal(10,2),YES,NO\n",
                encoding="utf-8",
            )
            tables = SchemaImporter.import_file(csv_file, "mysql")
            self.assertEqual(len(tables), 1)
            self.assertEqual(tables[0].engine_id, "mysql")
            self.assertFalse(tables[0].is_verified)
            self.assertEqual(tables[0].columns[0].native_data_type, "bigint")

            catalog = SchemaCatalog("mysql")
            catalog.add_table(tables[0])
            self.assertEqual(catalog.get_schemas(), ["sales"])

            # Engine mixing prevented
            pg_table = SchemaImporter.import_file(csv_file, "postgresql")[0]
            with self.assertRaises(ValueError):
                catalog.add_table(pg_table)

            # JSON import
            json_file = tmp_path / "ora_schema.json"
            json_file.write_text(json.dumps({
                "engine_id": "oracle",
                "tables": [{
                    "schema_name": "HR",
                    "table_name": "EMPLOYEES",
                    "columns": [
                        {"column_name": "EMP_ID", "data_type": "NUMBER(10)", "is_nullable": "NO", "is_primary_key": True},
                        {"column_name": "NOTES", "data_type": ""},
                    ],
                }],
            }), encoding="utf-8")
            ora_tables = SchemaImporter.import_file(json_file, "oracle")
            self.assertEqual(ora_tables[0].columns[1].native_data_type, "unknown")
            self.assertEqual(ora_tables[0].columns[1].normalized_data_type, "unknown")

            # XLSX import
            xlsx_file = tmp_path / "schema.xlsx"
            wb = Workbook()
            ws = wb.active
            ws.append(["schema_name", "table_name", "column_name", "data_type", "is_primary_key"])
            ws.append(["dbo", "users", "user_id", "uniqueidentifier", "YES"])
            wb.save(xlsx_file)
            xlsx_tables = SchemaImporter.import_file(xlsx_file, "sqlserver")
            self.assertEqual(xlsx_tables[0].columns[0].normalized_data_type, "uuid")

    def test_manual_table_and_column_addition(self):
        catalog = SchemaCatalog()
        catalog.add_manual_table("sqlite", "main", "items")
        col = catalog.add_manual_column("main", "items", "sku", "TEXT", "text", "NO", True)
        self.assertEqual(col.metadata_source, "manual")
        self.assertFalse(col.is_verified)
        self.assertEqual(len(catalog.get_columns("main", "items")), 1)


class ValidatorPromptAndClipboardTests(unittest.TestCase):
    def test_validator_blocks_unrestricted_delete_and_warns_prod(self):
        target = make_target()
        res = QueryValidator("mysql").validate(
            "DELETE", target, [{"ID": 1, "Code": "001", "Active": True}],
            key_columns=[], expected_rows=5, target_env="PROD",
        )
        self.assertFalse(res["valid"])
        self.assertEqual(res["risk"], "HIGH")
        self.assertTrue(any("PROD" in w for w in res["warnings"]))
        self.assertTrue(any("Expected affected rows" in w for w in res["warnings"]))

    def test_validator_blocks_unsupported_upsert(self):
        target = make_target()
        res = QueryValidator("redshift").validate(
            "UPSERT", target, [{"ID": 1, "Code": "001", "Active": True}], key_columns=["id"],
        )
        self.assertFalse(res["valid"])
        self.assertTrue(any("UPSERT" in e for e in res["errors"]))

    def test_prompt_builder_includes_dialect_and_safety_rules(self):
        target = make_target()
        ctx = PromptContext(
            engine_id="sqlserver",
            db_version="2019",
            operation="UPDATE",
            target_environment="PROD",
            expected_affected_rows=2,
            task_instructions="Update customer codes",
            targets=[target],
        )
        prompt = PromptBuilder.build_prompt(ctx)
        self.assertIn("Microsoft SQL Server (2019)", prompt)
        self.assertIn("[column_name]", prompt)
        self.assertIn("Never execute SQL", prompt)
        self.assertIn("Preserve leading zeroes", prompt)

    def test_excel_service_tsv_clipboard_capture(self):
        svc = ExcelService()
        sheets = svc.load_delimited_text("ID\tCode\n1\t0042\n2\t0099\n", sheet_name="Clipboard")
        self.assertEqual(sheets, ["Clipboard"])
        data = svc.get_sheet_data("Clipboard")
        self.assertEqual(data["headers"], ["ID", "Code"])
        self.assertEqual(data["rows"][0]["Code"], "0042")


class QueryBuilderV2UiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_engine_selection_and_prompt_preview(self):
        svc = ExcelService()
        svc.load_delimited_text("ID\tCode\n1\t0042\n", sheet_name="Data")
        catalog = SchemaCatalog()
        catalog.add_manual_table("mysql", "sales", "orders")
        catalog.add_manual_column("sales", "orders", "id", "INT", "integer", "NO", True)
        catalog.add_manual_column("sales", "orders", "code", "VARCHAR(20)", "varchar", "NO", False)

        tab = QueryBuilderTab(object(), svc, catalog)
        self.assertEqual(tab.selected_engine_id(), "")
        tab.set_engine("mysql")
        self.assertEqual(tab.selected_engine_id(), "mysql")
        self.assertIn("MySQL", tab.dialect_badge.text())
        tab.update_prompt_preview()
        self.assertIn("MySQL", tab.prompt_preview.toPlainText())
        tab.close()


if __name__ == "__main__":
    unittest.main()
