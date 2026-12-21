import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from app.excel_service import ExcelService


class ExcelServiceTests(unittest.TestCase):
    def test_empty_sheet_returns_consistent_data_shape(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "empty.xlsx"
            Workbook().save(path)
            service = ExcelService()
            service.open_file(path)
            try:
                data = service.get_sheet_data("Sheet")
                preview = service.preview_sheet("Sheet")
                self.assertEqual(data, {"headers": [], "rows": [], "formula_warnings": []})
                self.assertEqual(preview["formula_warnings"], [])
            finally:
                service.close()

    def test_missing_formula_cache_is_reported_without_random_access(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "formula.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(["value"])
            sheet.append(["=1+1"])
            workbook.save(path)
            service = ExcelService()
            service.open_file(path)
            try:
                data = service.get_sheet_data("Sheet")
                self.assertTrue(any("row 2" in warning for warning in data["formula_warnings"]))
            finally:
                service.close()


if __name__ == "__main__":
    unittest.main()
