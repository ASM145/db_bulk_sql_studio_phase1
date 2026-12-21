import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.cli import main as cli_main
from app.db_service import ConnectionSettings
from app.excel_service import ExcelService
from app.query.generation_service import GenerationInput, GenerationService
from app.query.options import GenerationOptions, ValidationPolicy
from app.query.query_models import QueryTarget
from app.query.query_validator import QueryValidator
from app.query.sql_generator import validate_sql_expression
from app.query.sql_parser import parse_select, validate_generated_sql
from app.query.sql_generator import SqlGenerator
from app.dialects import default_registry
from app.schema import SchemaImporter
from app.services.export_service import ExportService
from app.services.history_service import HistoryService
from app.services.metadata_service import MetadataService
from app.services.template_service import TemplateService


def column(name, data_type="text", **extra):
    value = {"column_name": name, "data_type": data_type, "is_nullable": "YES", "is_primary_key": False,
             "is_identity": "NO", "is_generated": "NEVER", "column_default": None, "is_verified": True}
    value.update(extra)
    return value


def target(engine="postgresql", unique=None):
    return QueryTarget("public", "items", [column("id", "integer", is_primary_key=True, is_nullable="NO"), column("name")],
                       worksheet="Data", column_map={"id": "ID", "name": "Name"}, key_columns=["id"], unique_constraints=unique or [])


class ExportSafetyTests(unittest.TestCase):
    def test_only_selected_variant_is_executable(self):
        individual = "INSERT INTO items VALUES (1);"
        bulk = "INSERT INTO items VALUES (2), (3);"
        for variant, expected, absent in (("bulk", "(2), (3)", "(1)"), ("individual", "(1)", "(2), (3)")):
            sql = ExportService.build_sql("INSERT", ["items"], individual, bulk, variant=variant)
            active = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
            self.assertIn(expected, active)
            self.assertNotIn(absent, active)
        sql = ExportService.build_sql("INSERT", ["items"], individual, bulk, variant="both")
        active = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
        self.assertIn("(2), (3)", active)
        self.assertNotIn("(1)", active)
        self.assertIn("-- INSERT INTO items VALUES (1);", sql)

    def test_rollback_guide_is_commented_and_engine_specific(self):
        plan = ExportService.rollback_plan("UPDATE", ["public.items"], "sqlserver", row_count=2)
        self.assertIn("-- ROLLBACK TRANSACTION;", plan)
        self.assertTrue(all(line.startswith("-- ") for line in plan.splitlines()))
        self.assertIn("before-image", plan)
        with self.assertRaises(ValueError):
            ExportService.rollback_plan("SELECT", ["items"])

    def test_bulk_falls_back_to_individual_and_transactions_are_optional(self):
        individual = "UPDATE items SET name='x' WHERE id=1;"
        sql = ExportService.build_sql("UPDATE", ["items"], individual, "", engine_id="sqlserver", transaction=True)
        self.assertIn("BEGIN TRANSACTION;", sql)
        self.assertIn("COMMIT TRANSACTION;", sql)
        self.assertIn(individual, sql)
        self.assertNotIn("BEGIN;", ExportService.build_sql("SELECT", ["items"], "SELECT 1;", "", transaction=True))
        with self.assertRaises(ValueError):
            ExportService.build_sql("INSERT", ["items"], "", "")


class ValidationAndParserTests(unittest.TestCase):
    def test_strict_policy_and_prod_default(self):
        item = target()
        item.columns[1]["data_type"] = "integer"
        rows = [{"ID": 1, "Name": "not an integer"}]
        self.assertTrue(QueryValidator().validate("UPDATE", item, rows, ["id"]).get("valid"))
        self.assertFalse(QueryValidator().validate("UPDATE", item, rows, ["id"], policy=ValidationPolicy(strict=True))["valid"])
        self.assertFalse(QueryValidator().validate("UPDATE", item, rows, ["id"], target_env="PROD")["valid"])
        self.assertTrue(QueryValidator().validate("UPDATE", item, rows, ["id"], target_env="PROD", policy=ValidationPolicy(strict_in_prod=False))["valid"])

    def test_verified_metadata_policy(self):
        item = target()
        item.columns[0]["is_verified"] = False
        rows = [{"ID": 1, "Name": "A"}]
        self.assertTrue(QueryValidator().validate("UPDATE", item, rows, ["id"])["valid"])
        self.assertFalse(QueryValidator().validate("UPDATE", item, rows, ["id"], policy=ValidationPolicy(require_verified=True))["valid"])

    def test_known_nonunique_write_keys_are_blocked_in_strict_mode(self):
        item = target()
        item.constraint_metadata_known = True
        item.key_columns = ["name"]
        rows = [{"ID": 1, "Name": "A"}]
        self.assertTrue(QueryValidator().validate("UPDATE", item, rows, ["name"])["valid"])
        self.assertFalse(QueryValidator().validate("UPDATE", item, rows, ["name"], policy=ValidationPolicy(strict=True))["valid"])

    def test_upsert_conflict_key_metadata(self):
        item = target()
        rows = [{"ID": 1, "Name": "A"}]
        self.assertTrue(QueryValidator().validate("UPSERT", item, rows, ["id"])["valid"])
        item.columns[0]["is_primary_key"] = False
        item.columns[1]["is_unique"] = True
        self.assertFalse(QueryValidator().validate("UPSERT", item, rows, ["id"])["valid"])
        self.assertTrue(QueryValidator().validate("UPSERT", item, rows, ["name"])["valid"])
        item.columns[1]["is_unique"] = False
        self.assertTrue(QueryValidator().validate("UPSERT", item, rows, ["id"])["valid"])
        self.assertFalse(QueryValidator().validate("UPSERT", item, rows, ["id"], policy=ValidationPolicy(strict=True))["valid"])

    def test_parser_blocks_comments_and_nested_mutation(self):
        for expression in ("1 -- hides WHERE", "1;;", "(SELECT a,b FROM source)", "(WITH changed AS (DELETE FROM source RETURNING id) SELECT id FROM changed)"):
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                validate_sql_expression(expression, "postgresql")
        self.assertEqual(validate_sql_expression("1;", "postgresql"), "1")
        self.assertEqual(validate_sql_expression("COALESCE(`name`, 'x')", "mysql"), "COALESCE(`name`, 'x')")
        with self.assertRaises(ValueError):
            parse_select("SELECT a FROM source UNION SELECT b,c FROM other", "postgresql")

    def test_generated_sql_parses_for_supported_dialects(self):
        for dialect in default_registry.list_dialects():
            for operation in ("SELECT", "INSERT", "UPDATE", "DELETE", "UPSERT"):
                if dialect.engine_id == "redshift" and operation == "UPSERT":
                    continue
                with self.subTest(dialect=dialect.engine_id, operation=operation):
                    for sql in SqlGenerator(dialect).generate(operation, target(), [{"ID": 1, "Name": "A"}], ["id"] if operation != "INSERT" else []):
                        validate_generated_sql(sql, dialect)

    def test_parser_rejects_commands_and_wildcards(self):
        self.assertEqual(validate_sql_expression("COALESCE(name, 'x')", "postgresql"), "COALESCE(name, 'x')")
        self.assertEqual(validate_sql_expression("COALESCE([name], 'x')", "sqlserver"), "COALESCE([name], 'x')")
        self.assertEqual(parse_select("SELECT a, COALESCE(b, 0) FROM items", "postgresql"), 2)
        with self.assertRaises(ValueError):
            validate_sql_expression("SELECT name FROM items", "postgresql")
        with self.assertRaises(ValueError):
            validate_sql_expression("1 +", "postgresql")
        with self.assertRaises(ValueError):
            parse_select("SELECT * FROM items", "postgresql")
        with self.assertRaises(ValueError):
            validate_sql_expression("SELECT ';' FROM items;;", "postgresql", allow_select=True)


class GenerationServiceTests(unittest.TestCase):
    def test_insert_select_with_zero_rows_does_not_load_or_repeat(self):
        item = target()
        item.insert_mode = "SELECT"
        item.insert_select_sql = "SELECT id, name FROM source"
        item.transformations = {"name": "number"}
        calls = []
        def fail_loader():
            calls.append(True)
            raise AssertionError("INSERT SELECT must not materialize worksheet rows")
        report = GenerationService("postgresql").generate("INSERT", [GenerationInput(item, [], ["ID", "Name"], loader=fail_loader)],
                                                          options=GenerationOptions(batch_size=1), expected_rows=10, policy=ValidationPolicy(strict=True))
        self.assertTrue(report.valid, report.errors)
        self.assertEqual(report.row_count, 0)
        self.assertEqual(calls, [])
        self.assertEqual(report.bulk_sql.count("INSERT INTO"), 1)
        self.assertIn("cannot be verified locally", report.warnings[0])

    def test_generation_progress_and_cancellation(self):
        item = target()
        rows = [{"ID": i, "Name": str(i)} for i in range(1, 4)]
        progress = []
        report = GenerationService("postgresql").generate("UPDATE", [GenerationInput(item, rows, ["ID", "Name"])],
                                                          options=GenerationOptions(batch_size=1), progress=lambda done, total: progress.append((done, total)))
        self.assertTrue(report.valid, report.errors)
        self.assertEqual(progress[-1], (3, 3))
        report = GenerationService("postgresql").generate("UPDATE", [GenerationInput(item, rows, ["ID", "Name"])], cancelled=lambda: True)
        self.assertTrue(report.cancelled)
        self.assertFalse(report.valid)
        self.assertEqual(report.bulk_sql, "")

    def test_batches_and_separate_verification(self):
        item = target()
        rows = [{"ID": i, "Name": str(i)} for i in range(1, 6)]
        report = GenerationService("postgresql").generate("UPDATE", [GenerationInput(item, rows, ["ID", "Name"])],
                                                          options=GenerationOptions(batch_size=2, separate_verification=True))
        self.assertTrue(report.valid, report.errors)
        self.assertEqual(report.row_count, 5)
        self.assertEqual(report.bulk_sql.count("-- Batch"), 3)
        self.assertEqual(report.verification_sql.count("SELECT * FROM"), 3)
        self.assertNotIn("Verification SELECT preview", report.bulk_sql)
        self.assertIn("source rows 5-5 of 5", report.bulk_sql)

    def test_transformations_apply_before_validation_and_generation(self):
        item = target()
        item.transformations = {"name": "trim"}
        report = GenerationService("postgresql").generate("UPDATE", [GenerationInput(item, [{"ID": 1, "Name": "  A  "}], ["ID", "Name"])])
        self.assertTrue(report.valid, report.errors)
        self.assertIn("'A'", report.bulk_sql)
        self.assertNotIn("'  A  '", report.bulk_sql)
        item.transformations = {"name": "number"}
        report = GenerationService("postgresql").generate("UPDATE", [GenerationInput(item, [{"ID": 1, "Name": "bad"}], ["ID", "Name"])])
        self.assertFalse(report.valid)
        self.assertIn("Data row 1", report.errors[0])

    def test_bulk_fallback_contains_executable_individual_sql(self):
        item = target()
        item.value_sources = {"name": "NULL"}
        report = GenerationService("postgresql").generate("UPDATE", [GenerationInput(item, [{"ID": 1}], ["ID"])])
        self.assertTrue(report.valid, report.errors)
        self.assertEqual(report.bulk_fallback_targets, ["public.items"])
        self.assertIn('UPDATE "public"."items"', report.bulk_sql)
        self.assertIn("using individual statements", report.bulk_sql)


class HistoryAndMetadataTests(unittest.TestCase):
    def test_history_privacy_and_retention(self):
        with tempfile.TemporaryDirectory() as folder:
            history = HistoryService(folder, store_sql=False, retention=2)
            history.add_entry("INSERT", ["items"], 1, "generated", sql_text="INSERT private")
            self.assertEqual(history.list_entries()[0]["sql_text"], "")
            history.store_sql = True
            history.add_entry("INSERT", ["items"], 1, "generated", sql_text="INSERT visible")
            history.add_entry("SELECT", ["items"], 1, "generated", sql_text="SELECT visible")
            self.assertEqual(len(history.list_entries()), 2)
            history.redact_sql()
            self.assertTrue(all(not item["sql_text"] for item in history.list_entries()))
            history.clear()
            self.assertEqual(history.list_entries(), [])

    def test_sqlite_metadata_is_read_only_and_includes_constraints(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.db"
            with contextlib.closing(sqlite3.connect(path)) as connection:
                connection.executescript("CREATE TABLE parent(id INTEGER PRIMARY KEY); CREATE TABLE items(id INTEGER PRIMARY KEY, name TEXT NOT NULL, parent_id INTEGER REFERENCES parent(id), UNIQUE(name));")
                connection.commit()
            service = MetadataService()
            try:
                info = service.connect(ConnectionSettings("", 0, str(path), "", "", engine_id="sqlite"))
                self.assertEqual(info["database_name"], "test.db")
                self.assertEqual(service.get_schemas(), ["main"])
                self.assertEqual(service.get_unique_constraints("main", "items"), [["name"]])
                self.assertEqual(service.get_foreign_keys("main", "items")[0]["referenced_table"], "parent")
                self.assertTrue(next(c for c in service.get_columns("main", "items") if c["column_name"] == "id")["is_primary_key"])
                with self.assertRaises(sqlite3.OperationalError):
                    service.adapter.conn.execute("INSERT INTO items(name) VALUES ('x')")
            finally:
                service.close()
            self.assertFalse(service.connected)

    def test_csv_encoding_delimiter_and_fingerprint(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data.csv"
            path.write_bytes("ID;Name\n1;Café\n".encode("cp1252"))
            service = ExcelService()
            try:
                sheets = service.open_file(path, encoding="cp1252", delimiter=";")
                data = service.get_sheet_data(sheets[0])
                self.assertEqual(data["rows"], [{"ID": "1", "Name": "Café"}])
                self.assertEqual(service.preview_sheet(sheets[0])["sheet_name"], sheets[0])
                initial = service.input_fingerprint()
                service.load_delimited_text("ID\tName\n1\tA", sheet_name="Clipboard")
                self.assertNotEqual(initial, service.input_fingerprint())
                first = service.input_fingerprint()
                service.load_delimited_text("ID\tName\n1\tB", sheet_name="Clipboard")
                self.assertNotEqual(first, service.input_fingerprint())
            finally:
                service.close()

    def test_template_versions_and_portable_import(self):
        with tempfile.TemporaryDirectory() as folder:
            service = TemplateService(folder)
            service.save_template("Sync", "separate", [{"table": "items"}], "UPDATE", engine_id="postgresql")
            service.save_template("Sync", "separate", [{"table": "items", "column_map": {"id": "ID"}}], "UPDATE", engine_id="postgresql")
            current = service.list_templates()[0]
            self.assertEqual(current["version"], 2)
            self.assertEqual(current["versions"][0]["version"], 1)
            restored = service.restore_version("Sync", 1)
            self.assertEqual(restored["version"], 3)
            self.assertEqual(restored["targets"], [{"table": "items"}])
            exported = Path(folder) / "template.json"
            service.export_template("Sync", exported)
            imported = service.import_template(exported)
            self.assertNotEqual(imported, "Sync")
            self.assertEqual(len(service.list_templates()), 2)

    def test_sqlite_explicit_identity_upsert_key(self):
        item = target("sqlite")
        item.columns[0]["is_identity"] = "YES"
        report = GenerationService("sqlite").generate("UPSERT", [GenerationInput(item, [{"ID": 1, "Name": "A"}], ["ID", "Name"])])
        self.assertTrue(report.valid, report.errors)
        self.assertIn('ON CONFLICT ("id")', report.bulk_sql)
        self.assertIn('("id", "name")', report.bulk_sql)

    def test_imported_unique_constraints(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "schema.json"
            path.write_text(json.dumps({"engine_id": "postgresql", "tables": [{"schema_name": "public", "table_name": "items", "unique_constraints": [["name", "id"]], "columns": [{"column_name": "id", "data_type": "integer", "is_primary_key": True}, {"column_name": "name", "data_type": "text", "is_unique": True}]}]}), encoding="utf-8")
            tables = SchemaImporter.import_file(path, "postgresql")
            self.assertEqual(tables[0].unique_constraints, [["name", "id"]])
            self.assertTrue(tables[0].columns[1].is_unique)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.schema = self.root / "schema.csv"
        self.schema.write_text("schema_name,table_name,column_name,data_type,is_nullable,is_primary_key\npublic,items,id,integer,NO,YES\npublic,items,name,text,YES,NO\n", encoding="utf-8")
        self.data = self.root / "data.csv"
        self.data.write_text("ID,Name\n1,A\n2,B\n", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def args(self, *extra):
        return ["--engine", "postgresql", "--schema", str(self.schema), "--input", str(self.data), "--table", "public.items", *extra]

    def test_cli_dry_run_and_safe_output(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cli_main(self.args("--operation", "UPDATE", "--dry-run"))
        self.assertEqual(code, 0, stderr.getvalue())
        self.assertIn("Valid: 2", stdout.getvalue())
        output = self.root / "out.sql"
        with contextlib.redirect_stderr(io.StringIO()):
            code = cli_main(self.args("--operation", "INSERT", "--output", str(output), "--variant", "both"))
        self.assertEqual(code, 0)
        sql = output.read_text(encoding="utf-8")
        self.assertIn("-- Active variant: bulk (individual is commented)", sql)
        self.assertIn("-- INSERT INTO", sql)

    def test_cli_portable_template(self):
        template = self.root / "template.json"
        template.write_text(json.dumps({"format": "db-bulk-sql-studio-template", "schema_version": 1, "template": {"name": "Sync", "engine_id": "postgresql", "operation": "UPDATE", "targets": [{"schema": "public", "table": "items", "worksheet": "data", "column_map": {"id": "ID", "name": "Name"}, "key_columns": ["id"], "transformations": {"name": "upper"}}], "settings": {"batch_size": 1}}}), encoding="utf-8")
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cli_main(["--schema", str(self.schema), "--input", str(self.data), "--template", str(template), "--dry-run"])
        self.assertEqual(code, 0, stderr.getvalue())
        self.assertIn("Valid: 2", stdout.getvalue())

    def test_cli_insert_select_without_input_and_rollback(self):
        output = self.root / "select.sql"
        rollback = self.root / "rollback.sql"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = cli_main(["--engine", "postgresql", "--schema", str(self.schema), "--table", "public.items", "--insert-select-sql", "SELECT id, name FROM source", "--column", "id", "--column", "name", "--output", str(output), "--rollback-output", str(rollback)])
        self.assertEqual(code, 0, stderr.getvalue())
        self.assertIn("SELECT id, name FROM source", output.read_text(encoding="utf-8"))
        self.assertIn("-- ROLLBACK;", rollback.read_text(encoding="utf-8"))

    def test_cli_invalid_key_fails_without_output(self):
        output = self.root / "out.sql"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code = cli_main(self.args("--operation", "DELETE", "--key", "missing", "--output", str(output)))
        self.assertEqual(code, 2)
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
