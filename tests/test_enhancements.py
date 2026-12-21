import tempfile
import unittest
from datetime import date
from pathlib import Path

from openpyxl import Workbook

from app.excel_service import ExcelService
from app.query import query_validator
from app.query.query_models import QueryTarget
from app.query.query_validator import QueryValidator, check_cell
from app.query.sql_generator import SqlGenerator, cast_for_values


def col(name, data_type, **extra):
    base = {"column_name": name, "data_type": data_type, "is_nullable": "YES",
            "is_identity": "NO", "is_generated": "NEVER", "column_default": None}
    base.update(extra)
    return base


class BulkUpdateCastTests(unittest.TestCase):
    def setUp(self):
        self.columns = [col("id", "uuid", is_nullable="NO"), col("due", "date"),
                        col("qty", "integer"), col("note", "text")]
        self.target = QueryTarget(
            schema="s", table="t", columns=self.columns, worksheet="W",
            column_map={"id": "Id", "due": "Due", "qty": "Qty", "note": "Note"},
            key_columns=["id"],
        )

    def test_first_row_values_are_typed_and_text_is_not(self):
        rows = [
            {"Id": "11111111-1111-1111-1111-111111111111", "Due": date(2026, 1, 2), "Qty": None, "Note": "a"},
            {"Id": "22222222-2222-2222-2222-222222222222", "Due": date(2026, 1, 3), "Qty": 4, "Note": "b"},
        ]
        _, bulk = SqlGenerator().generate("UPDATE", self.target, rows, ["id"])
        self.assertIn("'11111111-1111-1111-1111-111111111111'::uuid", bulk)
        self.assertIn("'2026-01-02'::date", bulk)
        self.assertIn("NULL::integer", bulk)
        self.assertIn("'a')", bulk)  # text column stays untyped
        self.assertNotIn("'22222222-2222-2222-2222-222222222222'::uuid", bulk)

    def test_cast_helper(self):
        self.assertEqual(cast_for_values("NULL", "character varying"), "NULL")
        self.assertEqual(cast_for_values("5", "bigint"), "5::bigint")
        self.assertEqual(cast_for_values("'x'", "timestamp without time zone"), "'x'::timestamp without time zone")


class CellCheckTests(unittest.TestCase):
    def test_integer_checks(self):
        c = col("q", "integer")
        self.assertIsNone(check_cell(5, c))
        self.assertIsNone(check_cell(5.0, c))
        self.assertIsNone(check_cell(" 7 ", c))
        self.assertIn("whole", check_cell(5.5, c))
        self.assertIn("not a valid", check_cell("abc", c))
        self.assertIn("range", check_cell(2**40, c))
        self.assertIn("blank", check_cell("  ", c))
        self.assertIsNone(check_cell(None, c))
        self.assertIsNone(check_cell("[NULL]", c))

    def test_text_length_and_numeric_precision(self):
        self.assertIn("allows 3", check_cell("abcd", col("n", "character varying", character_maximum_length=3)))
        self.assertIsNone(check_cell("abc", col("n", "character varying", character_maximum_length=3)))
        num = col("p", "numeric", numeric_precision=5, numeric_scale=2)
        self.assertIsNone(check_cell(123.45, num))
        self.assertIn("too many digits", check_cell(12345.6, num))

    def test_uuid_bool_json_date(self):
        self.assertIsNone(check_cell("11111111-1111-1111-1111-111111111111", col("u", "uuid")))
        self.assertIsNotNone(check_cell("nope", col("u", "uuid")))
        self.assertIsNone(check_cell("yes", col("b", "boolean")))
        self.assertIsNotNone(check_cell("maybe", col("b", "boolean")))
        self.assertIsNone(check_cell('{"a": 1}', col("j", "jsonb")))
        self.assertIsNotNone(check_cell("{a", col("j", "jsonb")))
        self.assertIsNone(check_cell(date(2026, 1, 1), col("d", "date")))
        self.assertIsNone(check_cell("2026-01-01", col("d", "date")))
        self.assertIsNotNone(check_cell("01/02/2026", col("d", "date")))


class ValidatorCellProblemTests(unittest.TestCase):
    def make(self):
        columns = [col("id", "integer", is_nullable="NO"), col("qty", "integer")]
        return QueryTarget(schema="s", table="t", columns=columns, worksheet="W",
                           column_map={"id": "Id", "qty": "Qty"}, key_columns=["id"])

    ROWS = [{"Id": 1, "Qty": 3}, {"Id": 2, "Qty": "abc"}]

    def test_problems_are_warnings_by_default(self):
        result = QueryValidator().validate("UPDATE", self.make(), self.ROWS, ["id"])
        self.assertTrue(result["valid"])
        self.assertEqual(result["cell_problem_total"], 1)
        self.assertEqual(result["cell_problems"][0]["row"], 2)
        self.assertEqual(result["cell_problems"][0]["column"], "qty")
        self.assertEqual(result["risk"], "MEDIUM")

    def test_problems_can_block(self):
        original = query_validator.TYPE_CHECK_BLOCKS
        query_validator.TYPE_CHECK_BLOCKS = True
        try:
            result = QueryValidator().validate("UPDATE", self.make(), self.ROWS, ["id"])
        finally:
            query_validator.TYPE_CHECK_BLOCKS = original
        self.assertFalse(result["valid"])

    def test_select_only_checks_keys(self):
        rows = [{"Id": 1, "Qty": "abc"}]
        result = QueryValidator().validate("SELECT", self.make(), rows, ["id"])
        self.assertEqual(result["cell_problem_total"], 0)


class SheetCacheTests(unittest.TestCase):
    def test_sheet_is_parsed_once_and_cache_cleared_on_close(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.xlsx"
            wb = Workbook()
            wb.active.append(["Id"])
            wb.active.append([1])
            wb.save(path)
            service = ExcelService()
            service.open_file(path)
            first = service.get_sheet_data(wb.active.title)
            self.assertIs(first, service.get_sheet_data(wb.active.title))
            service.close()
            self.assertEqual(len(service._sheet_cache), 0)


if __name__ == "__main__":
    unittest.main()
