import unittest
from datetime import date

from app.query.sql_generator import (
    SqlGenerator, quote_identifier, quote_qualified_identifier, serialize_literal
)
from app.query.query_models import QueryTarget
from app.query.query_validator import QueryValidator


class SqlGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.columns = [
            {"column_name": "tenant_id", "data_type": "integer", "is_nullable": "NO", "is_primary_key": True, "is_identity": False, "is_generated": False, "column_default": None},
            {"column_name": "item_id", "data_type": "integer", "is_nullable": "NO", "is_primary_key": True, "is_identity": False, "is_generated": False, "column_default": None},
            {"column_name": "name", "data_type": "text", "is_nullable": "YES", "is_primary_key": False, "is_identity": False, "is_generated": False, "column_default": None},
            {"column_name": "active", "data_type": "boolean", "is_nullable": "YES", "is_primary_key": False, "is_identity": False, "is_generated": False, "column_default": None},
        ]
        self.target = QueryTarget(
            schema="crm",
            table='project"data',
            columns=self.columns,
            worksheet="Data",
            column_map={"tenant_id": "Tenant", "item_id": "Item", "name": "Name", "active": "Active"},
            key_columns=["tenant_id", "item_id"],
        )

    def test_identifier_and_literal_serialization(self):
        self.assertEqual(quote_identifier('a"b'), '"a""b"')
        self.assertEqual(quote_qualified_identifier("crm", "project"), '"crm"."project"')
        self.assertEqual(serialize_literal("O'Reilly", "text"), "'O''Reilly'")
        self.assertEqual(serialize_literal("[NULL]", "integer"), "NULL")
        self.assertEqual(serialize_literal("C:\\temp\\file", "text"), "E'C:\\\\temp\\\\file'")
        self.assertEqual(serialize_literal(True, "boolean"), "TRUE")
        self.assertEqual(serialize_literal(date(2026, 1, 2), "date"), "'2026-01-02'")
        with self.assertRaisesRegex(ValueError, "Non-finite"):
            serialize_literal(float("inf"), "double precision")
        with self.assertRaisesRegex(ValueError, "NUL"):
            serialize_literal("bad\x00text", "text")

    def test_composite_update_individual_and_bulk(self):
        rows = [{"Tenant": 1, "Item": 2, "Name": "A", "Active": True}]
        individual, bulk = SqlGenerator().generate("UPDATE", self.target, rows, ["tenant_id", "item_id"])
        self.assertIn("WHERE \"tenant_id\" = 1 AND \"item_id\" = 2", individual)
        self.assertIn("UPDATE \"crm\".\"project\"\"data\" AS target", bulk)
        self.assertIn("FROM (VALUES", bulk)

    def test_insert_respects_identity_and_generated_columns(self):
        target = QueryTarget(
            schema="public", table="items", columns=[
                {"column_name": "id", "data_type": "integer", "is_nullable": "NO", "is_primary_key": True, "is_identity": True, "is_generated": "NEVER", "column_default": "nextval('items_id_seq')"},
                {"column_name": "name", "data_type": "text", "is_nullable": "NO", "is_primary_key": False, "is_identity": False, "is_generated": "NEVER", "column_default": None},
            ],
            worksheet="Data",
            column_map={"id": "Id", "name": "Name"},
        )
        individual, bulk = SqlGenerator().generate("INSERT", target, [{"Name": "A"}])
        self.assertIn('"name"', individual)
        self.assertNotIn('"id"', individual)

    def test_select_composite_keys(self):
        rows = [{"Tenant": 1, "Item": 2}, {"Tenant": 3, "Item": 4}]
        individual, bulk = SqlGenerator().generate("SELECT", self.target, rows, ["tenant_id", "item_id"])
        self.assertIn("tenant_id", individual)
        self.assertIn("item_id", individual)
        self.assertIn(" OR ", bulk)

    def test_duplicate_and_missing_key_validation(self):
        validator = QueryValidator()
        rows = [
            {"Tenant": 1, "Item": 2},
            {"Tenant": 1, "Item": 2},
        ]
        result = validator.validate("UPDATE", self.target, rows, ["tenant_id", "item_id"])
        self.assertFalse(result["valid"])
        self.assertTrue(any("Duplicate" in error for error in result["errors"]))

        result = validator.validate("UPDATE", self.target, [{"Tenant": None, "Item": 2}], ["tenant_id", "item_id"])
        self.assertFalse(result["valid"])
        self.assertTrue(any("Missing key" in error for error in result["errors"]))

    def test_update_requires_a_mapped_non_key_column(self):
        target = self.target
        target.column_map = {"tenant_id": "Tenant", "item_id": "Item"}
        result = QueryValidator().validate(
            "UPDATE",
            target,
            [{"Tenant": 1, "Item": 2}],
            ["tenant_id", "item_id"],
        )
        self.assertFalse(result["valid"])
        self.assertTrue(any("mapped non-key" in error for error in result["errors"]))

    def test_missing_key_error_identifies_worksheet_row_and_key(self):
        result = QueryValidator().validate(
            "UPDATE",
            self.target,
            [{"Tenant": 1, "Item": 2, "Name": "A", "Active": True},
             {"Tenant": 1, "Item": None, "Name": "B", "Active": False}],
            ["tenant_id", "item_id"],
            excel_headers=["Tenant", "Item", "Name", "Active"],
        )
        self.assertFalse(result["valid"])
        self.assertTrue(any(
            "item_id" in error and "Data" in error and "data row 2" in error
            for error in result["errors"]
        ))

    def test_stale_key_header_is_reported_for_assigned_worksheet(self):
        result = QueryValidator().validate(
            "UPDATE", self.target, [{"Tenant ID": 1, "Item": 2, "Name": "A"}],
            ["tenant_id", "item_id"], excel_headers=["Tenant ID", "Item", "Name"],
        )
        self.assertFalse(result["valid"])
        self.assertTrue(any("Tenant" in error and "not present" in error for error in result["errors"]))

    def test_null_key_update_is_blocked(self):
        rows = [{"Tenant": None, "Item": 2, "Name": "A", "Active": True}]
        with self.assertRaises(ValueError):
            SqlGenerator().generate("UPDATE", self.target, rows, ["tenant_id", "item_id"])

    def test_update_mixes_excel_and_scalar_subquery(self):
        target = self.target
        target.value_sources = {"name": "EXCEL", "active": "EXPRESSION"}
        target.sql_expressions = {"active": "(SELECT enabled FROM crm.flags WHERE id = 1)"}
        sql, bulk = SqlGenerator().generate(
            "UPDATE", target,
            [{"Tenant": 1, "Item": 2, "Name": "Updated"}],
            ["tenant_id", "item_id"],
        )
        self.assertIn('"name" = \'Updated\'', sql)
        self.assertIn('"active" = (SELECT enabled FROM crm.flags WHERE id = 1)', sql)
        self.assertEqual(bulk, "")

    def test_insert_values_expression_and_insert_select_count(self):
        target = QueryTarget(
            schema="crm", table="customer", columns=[
                {**column, "is_identity": "NO", "is_generated": "NEVER"}
                for column in self.columns
            ],
            column_map={"name": "Name", "active": "Active"},
            value_sources={"active": "EXPRESSION"},
            sql_expressions={"active": "(SELECT TRUE)"},
        )
        individual, bulk = SqlGenerator().generate("INSERT", target, [{"Name": "Acme"}])
        self.assertIn("(SELECT TRUE)", individual)
        self.assertIn("(SELECT TRUE)", bulk)
        target.insert_mode = "SELECT"
        target.insert_select_sql = "SELECT from_value, 'Acme, Inc.' FROM (SELECT 1) AS source"
        individual, _ = SqlGenerator().generate("INSERT", target, [])
        self.assertIn("INSERT INTO \"crm\".\"customer\"", individual)
        self.assertIn("SELECT from_value, 'Acme, Inc.'", individual)
        target.insert_select_sql = "SELECT ARRAY[1, 2], $$text, FROM source$$ FROM public.source"
        individual, _ = SqlGenerator().generate("INSERT", target, [])
        self.assertIn("ARRAY[1, 2], $$text, FROM source$$", individual)
        target.insert_select_sql = "SELECT 'Acme' FROM (SELECT 1) AS source"
        with self.assertRaisesRegex(ValueError, "expression"):
            SqlGenerator().generate("INSERT", target, [])

    def test_sql_expression_rejects_multiple_trailing_statements(self):
        target = QueryTarget(
            schema="public", table="items", insert_mode="SELECT",
            columns=[{"column_name": "name", "data_type": "text", "is_identity": "NO", "is_generated": "NEVER", "column_default": None}],
            column_map={"name": "Name"},
            insert_select_sql="SELECT ';' FROM public.source;;",
        )
        with self.assertRaisesRegex(ValueError, "single expression"):
            SqlGenerator().generate("INSERT", target, [])

    def test_insert_detects_and_emits_sequence_default_without_excel_mapping(self):
        target = QueryTarget(
            schema="public", table="ledger",
            columns=[
                {"column_name": "id", "data_type": "integer", "is_nullable": "NO", "is_identity": "NO", "is_generated": "NEVER", "column_default": "nextval('public.ledger_id_seq'::regclass)"},
                {"column_name": "description", "data_type": "text", "is_nullable": "NO", "is_identity": "NO", "is_generated": "NEVER", "column_default": None},
            ],
            column_map={"description": "Description"},
        )
        individual, bulk = SqlGenerator().generate("INSERT", target, [{"Description": "Entry"}])
        self.assertIn('"id", "description"', individual)
        self.assertIn("nextval('public.ledger_id_seq'::regclass)", individual)
        self.assertIn("nextval('public.ledger_id_seq'::regclass)", bulk)
        self.assertIn("'Entry'", bulk)

    def test_insert_bulk_uses_defaults_for_missing_row_values(self):
        target = QueryTarget(
            schema="public", table="items",
            columns=[
                {"column_name": "name", "data_type": "text", "is_nullable": "YES", "is_identity": "NO", "is_generated": "NEVER", "column_default": None},
                {"column_name": "category", "data_type": "text", "is_nullable": "YES", "is_identity": "NO", "is_generated": "NEVER", "column_default": "'general'::text"},
            ],
            column_map={"name": "Name", "category": "Category"},
        )
        _, bulk = SqlGenerator().generate(
            "INSERT", target, [{"Name": "first", "Category": "one"}, {"Name": "second"}]
        )
        self.assertIn("('first', 'one')", bulk)
        self.assertIn("('second', DEFAULT)", bulk)

    def test_insert_null_marker_is_emitted_as_sql_null(self):
        target = QueryTarget(
            schema="public", table="items",
            columns=[{"column_name": "count", "data_type": "integer", "is_nullable": "YES", "is_identity": "NO", "is_generated": "NEVER", "column_default": None}],
            column_map={"count": "Count"},
        )
        individual, _ = SqlGenerator().generate("INSERT", target, [{"Count": "[NULL]"}])
        self.assertIn("VALUES (NULL)", individual)
        self.assertNotIn("'[NULL]'", individual)

    def test_insert_ignores_where_keys_left_from_update_mode(self):
        target = QueryTarget(
            schema="public", table="items",
            columns=[
                {"column_name": "id", "data_type": "integer", "is_nullable": "NO", "is_identity": "YES", "is_generated": "NEVER", "column_default": None},
                {"column_name": "name", "data_type": "text", "is_nullable": "NO", "is_identity": "NO", "is_generated": "NEVER", "column_default": None},
            ],
            worksheet="Data", column_map={"name": "Name"}, key_columns=["id"],
        )
        result = QueryValidator().validate("INSERT", target, [{"Name": "Item"}], target.key_columns)
        self.assertTrue(result["valid"], result["errors"])


if __name__ == "__main__":
    unittest.main()
