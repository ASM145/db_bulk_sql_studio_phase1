import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.query_builder_tab import QueryBuilderTab
from app.query.sql_generator import SqlGenerator
from app.excel_service import ExcelService
from app.query.generation_service import GenerationInput, GenerationService
from app.query.query_models import QueryTarget
from app.ui.workers import GenerationWorker


class FakeExcelService:
    workbook = object()

    def get_sheet_names(self):
        return ["Opportunities"]

    def get_sheet_data(self, sheet_name):
        return {
            "headers": ["Opportunity ID", "Title"],
            "rows": [],
            "formula_warnings": [],
        }

    def preview_sheet(self, sheet_name, max_rows=100):
        return {"headers": ["Opportunity ID", "Title"]}


class QueryBuilderMappingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_clipboard_changes_invalidate_export_fingerprint(self):
        excel = ExcelService()
        excel.load_delimited_text("ID\tName\n1\tA", sheet_name="Clipboard")
        tab = QueryBuilderTab(object(), excel)
        before = tab.configuration_fingerprint()
        excel.load_delimited_text("ID\tName\n1\tB", sheet_name="Clipboard")
        self.assertNotEqual(before, tab.configuration_fingerprint())
        tab.close()

    def test_generation_worker_emits_cancelled_report(self):
        from app.query.options import GenerationOptions, ValidationPolicy
        target = QueryTarget("public", "items", [], worksheet="Data")
        worker = GenerationWorker(GenerationService("postgresql"), "UPDATE", [GenerationInput(target, [])], environment="DEV", expected_rows=None, policy=ValidationPolicy(), options=GenerationOptions())
        results = []
        worker.finished.connect(results.append)
        worker.cancel()
        worker.run()
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].cancelled)

    def test_selecting_target_defaults_worksheet_and_loads_headers(self):
        tab = QueryBuilderTab(object(), FakeExcelService())
        target = tab.mapping.add_target("fosroc", "opportunity_header")
        key = target.target_key
        tab.target_columns[key] = [
            {
                "column_name": "opportunity_id",
                "data_type": "integer",
                "is_primary_key": True,
                "is_nullable": "NO",
                "column_default": None,
            },
            {
                "column_name": "title",
                "data_type": "text",
                "is_primary_key": False,
                "is_nullable": "YES",
                "column_default": None,
            },
        ]
        target.column_map = {
            "opportunity_id": "Opportunity ID",
            "title": "Title",
        }
        target.key_columns = ["opportunity_id"]
        tab.current_target_key = key

        tab.refresh_mapping_editor()

        self.assertEqual(target.worksheet, "Opportunities")
        self.assertEqual(tab.worksheet_combo.currentText(), "Opportunities")
        source_combo = tab.column_mapping_table.cellWidget(0, 4)
        self.assertEqual(source_combo.itemText(1), "Opportunity ID")
        self.assertEqual(source_combo.itemText(2), "Title")
        query_target = tab._to_query_target(target)
        individual_sql, bulk_sql = SqlGenerator().generate(
            "UPDATE",
            query_target,
            [{"Opportunity ID": 101, "Title": "Renewal"}],
            query_target.key_columns,
        )
        self.assertIn('SET "title" = \'Renewal\'', individual_sql)
        self.assertIn('WHERE "opportunity_id" = 101', individual_sql)
        self.assertIn("FROM (VALUES", bulk_sql)
        tab.close()

    def test_composite_where_keys_and_separate_update_column(self):
        tab = QueryBuilderTab(object(), FakeExcelService())
        target = tab.mapping.add_target("fosroc", "opportunity_header")
        key = target.target_key
        columns = [
            {"column_name": "rowid", "data_type": "integer"},
            {"column_name": "opportunity_id", "data_type": "text"},
            {"column_name": "stage", "data_type": "text"},
        ]
        tab.target_columns[key] = columns
        target.column_map = {
            "rowid": "Row ID",
            "opportunity_id": "Opportunity ID",
            "stage": "Stage",
        }
        target.key_columns = ["opportunity_id", "rowid"]

        individual_sql, _ = SqlGenerator().generate(
            "UPDATE",
            tab._to_query_target(target),
            [{
                "Row ID": 15335,
                "Opportunity ID": "FROPP0015316",
                "Stage": "Qualified",
            }],
            target.key_columns,
        )

        self.assertIn('SET "stage" = \'Qualified\'', individual_sql)
        self.assertIn('"opportunity_id" = \'FROPP0015316\'', individual_sql)
        self.assertIn('"rowid" = 15335', individual_sql)
        self.assertNotIn('SET "opportunity_id"', individual_sql)
        tab.close()


if __name__ == "__main__":
    unittest.main()
