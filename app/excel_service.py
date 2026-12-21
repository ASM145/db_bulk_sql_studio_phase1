
import csv
import hashlib
import io
from collections import OrderedDict
from concurrent.futures import CancelledError
from pathlib import Path
from itertools import zip_longest
from openpyxl import load_workbook


class ExcelService:

    def __init__(self):
        self.file_path = None
        self.workbook = None
        self.formula_workbook = None
        self._virtual_sheets: dict[str, dict] = {}
        self._virtual_fingerprint = None
        # sheet name -> (file mtime, data). Callers must treat returned data as read-only.
        self._sheet_cache = OrderedDict()
        self._sheet_cache_limit = 2

    def open_file(self, file_path, encoding="utf-8-sig", delimiter=None):

        path = Path(file_path)

        if not path.exists():
            raise FileNotFoundError("Excel file does not exist.")

        if path.suffix.lower() in (".tsv", ".csv"):
            text = path.read_text(encoding=encoding)
            if delimiter is None:
                if path.suffix.lower() == ".tsv":
                    delimiter = "\t"
                else:
                    try:
                        delimiter = csv.Sniffer().sniff(text[:65536], delimiters=",;\t|").delimiter
                    except csv.Error:
                        delimiter = ","
            self.load_delimited_text(text, sheet_name=path.stem, delimiter=delimiter, source_path=path)
            return self.get_sheet_names()

        if path.suffix.lower() != ".xlsx":
            raise ValueError("Supported input files: .xlsx, .tsv, .csv")

        self.close()

        try:
            self.workbook = load_workbook(
                filename=path,
                read_only=True,
                data_only=True
            )
            self.formula_workbook = load_workbook(
                filename=path,
                read_only=True,
                data_only=False
            )

            self.file_path = path

            return self.get_sheet_names()

        except Exception:
            self.close()
            raise

    def load_delimited_text(self, text: str, sheet_name: str = "Clipboard", delimiter: str | None = None, source_path: Path | None = None):
        """Load TSV/CSV or WPS/Excel clipboard text as an in-memory sheet."""
        if not text or not text.strip():
            raise ValueError("Input text is empty.")
        self.close()
        self._virtual_fingerprint = hashlib.sha256(text.encode("utf-8")).hexdigest()
        lines = text.splitlines()
        if delimiter is None:
            delimiter = "\t" if "\t" in lines[0] else ","
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        parsed = [row for row in reader if row and any(str(cell).strip() != "" for cell in row)]
        if not parsed:
            self._virtual_sheets = {sheet_name: {"headers": [], "rows": [], "formula_warnings": []}}
        else:
            headers = self._make_unique_headers(parsed[0])
            rows = []
            for row in parsed[1:]:
                normalized = [cell if cell != "" else None for cell in row[:len(headers)]]
                normalized.extend([None] * (len(headers) - len(normalized)))
                rows.append(dict(zip(headers, normalized)))
            self._virtual_sheets = {sheet_name: {"headers": headers, "rows": rows, "formula_warnings": []}}
        self.file_path = source_path
        return self.get_sheet_names()

    @property
    def is_loaded(self) -> bool:
        return self.workbook is not None or bool(self._virtual_sheets)

    def input_fingerprint(self):
        if self.file_path:
            try:
                stat = self.file_path.stat()
                return [str(self.file_path), stat.st_mtime_ns, stat.st_size, self._virtual_fingerprint]
            except OSError:
                return [str(self.file_path), None, None, self._virtual_fingerprint]
        return ["clipboard", self._virtual_fingerprint]

    def get_sheet_names(self):

        if self._virtual_sheets:
            return list(self._virtual_sheets.keys())

        if self.workbook is None:
            raise RuntimeError("Open an Excel file first.")

        return self.workbook.sheetnames

    def get_headers(self, sheet_name):
        if self._virtual_sheets:
            if sheet_name not in self._virtual_sheets:
                raise ValueError("Worksheet does not exist.")
            return list(self._virtual_sheets[sheet_name]["headers"])
        if self.workbook is None or sheet_name not in self.workbook.sheetnames:
            raise ValueError("Worksheet does not exist.")
        cached = self._sheet_cache.get(sheet_name)
        if cached:
            return list(cached[1]["headers"])
        worksheet = self.workbook[sheet_name]
        for row in worksheet.iter_rows(values_only=True):
            if row and any(value is not None and str(value).strip() for value in row):
                return self._make_unique_headers(row)
        return []

    @staticmethod
    def _make_unique_headers(raw_headers):

        headers = []
        used_names = set()

        for index, value in enumerate(raw_headers, start=1):

            name = str(value).strip() if value is not None else ""

            if not name:
                name = f"Column_{index}"

            original_name = name
            suffix = 2

            while name.casefold() in used_names:
                name = f"{original_name}_{suffix}"
                suffix += 1

            used_names.add(name.casefold())
            headers.append(name)

        return headers

    def preview_sheet(self, sheet_name, max_rows=100):

        if self._virtual_sheets:
            if sheet_name not in self._virtual_sheets:
                raise ValueError("Worksheet does not exist.")
            data = self._virtual_sheets[sheet_name]
            headers = data["headers"]
            rows = [[r.get(h) for h in headers] for r in data["rows"][:max_rows]]
            return {
                "sheet_name": sheet_name,
                "limit": max_rows,
                "headers": headers,
                "rows": rows,
                "total_data_rows": len(data["rows"]),
                "preview_rows": len(rows),
                "formula_warnings": [],
            }

        if self.workbook is None:
            raise RuntimeError("Open an Excel file first.")

        if sheet_name not in self.workbook.sheetnames:
            raise ValueError("Worksheet does not exist.")

        if max_rows < 1:
            raise ValueError("Preview limit must be greater than zero.")

        worksheet = self.workbook[sheet_name]
        iterator = worksheet.iter_rows(values_only=True)

        header_row = None

        for row in iterator:

            if row and any(
                value is not None and str(value).strip() != ""
                for value in row
            ):
                header_row = row
                break

        if header_row is None:
            return {
                "sheet_name": sheet_name,
                "limit": max_rows,
                "headers": [],
                "rows": [],
                "total_data_rows": 0,
                "preview_rows": 0,
                "formula_warnings": [],
            }

        headers = self._make_unique_headers(header_row)

        preview_rows = []
        total_data_rows = 0
        formula_warnings = []

        for row in iterator:

            if not row or all(
                value is None for value in row
            ):
                continue

            total_data_rows += 1

            if len(preview_rows) < max_rows:

                normalized_row = list(row[:len(headers)])

                normalized_row.extend(
                    [None] * (len(headers) - len(normalized_row))
                )

                preview_rows.append(normalized_row)

        return {
            "sheet_name": sheet_name,
            "limit": max_rows,
            "headers": headers,
            "rows": preview_rows,
            "total_data_rows": total_data_rows,
            "preview_rows": len(preview_rows),
            "formula_warnings": formula_warnings
        }

    @staticmethod
    def preview_sheet_file(path, sheet_name, limit):
        service = ExcelService()
        try:
            service.open_file(path)
            return service.preview_sheet(sheet_name, limit)
        finally:
            service.close()

    @staticmethod
    def read_sheet_file(path, sheet_name, cancelled=None):
        service = ExcelService()
        try:
            service.open_file(path)
            return service.get_sheet_data(sheet_name, cancelled=cancelled)
        finally:
            service.close()

    def get_sheet_data(self, sheet_name, cancelled=None):
        """Return parsed sheet data, reusing a small cache until the file changes."""
        if cancelled and cancelled():
            raise CancelledError()
        if self._virtual_sheets:
            if sheet_name not in self._virtual_sheets:
                raise ValueError("Worksheet does not exist.")
            return self._virtual_sheets[sheet_name]
        if self.workbook is None:
            raise RuntimeError("Open an Excel file first.")
        try:
            stamp = self.file_path.stat().st_mtime_ns if self.file_path else None
        except OSError:
            stamp = None
        cached = self._sheet_cache.get(sheet_name)
        if cached is not None and cached[0] == stamp:
            self._sheet_cache.move_to_end(sheet_name)
            return cached[1]
        data = self._read_sheet_data(sheet_name, cancelled) if cancelled else self._read_sheet_data(sheet_name)
        self._sheet_cache[sheet_name] = (stamp, data)
        while len(self._sheet_cache) > self._sheet_cache_limit:
            self._sheet_cache.popitem(last=False)
        return data

    def _read_sheet_data(self, sheet_name, cancelled=None):
        if self.workbook is None:
            raise RuntimeError("Open an Excel file first.")
        worksheet = self.workbook[sheet_name]
        iterator = worksheet.iter_rows(values_only=True)
        header_row = next(
            (row for row in iterator if row and any(
                value is not None and str(value).strip() != ""
                for value in row
            )),
            None
        )
        if header_row is None:
            return {"headers": [], "rows": [], "formula_warnings": []}

        headers = self._make_unique_headers(header_row)
        rows = []
        for index, row in enumerate(iterator):
            if cancelled and index % 1000 == 0 and cancelled():
                raise CancelledError()
            if not row or all(value is None for value in row):
                continue
            normalized = list(row[:len(headers)])
            normalized.extend([None] * (len(headers) - len(normalized)))
            rows.append(dict(zip(headers, normalized)))

        formula_warnings = []
        if self.formula_workbook is not None and sheet_name in self.formula_workbook.sheetnames:
            formula_sheet = self.formula_workbook[sheet_name]
            cached_sheet = self.workbook[sheet_name]
            formula_rows = formula_sheet.iter_rows(values_only=True)
            cached_rows = cached_sheet.iter_rows(values_only=True)
            for row_index, (row, cached_row) in enumerate(
                zip_longest(formula_rows, cached_rows, fillvalue=()), start=1
            ):
                if cancelled and row_index % 1000 == 0 and cancelled():
                    raise CancelledError()
                for column_index, value in enumerate(row, start=1):
                    if isinstance(value, str) and value.startswith("="):
                        cached_value = (
                            cached_row[column_index - 1]
                            if column_index <= len(cached_row) else None
                        )
                        if cached_value is None:
                            formula_warnings.append(
                                f"Formula with missing cached value at row {row_index}, column {column_index}"
                            )
        return {
            "headers": headers,
            "rows": rows,
            "formula_warnings": formula_warnings
        }

    def close(self):

        if self.workbook is not None:
            self.workbook.close()
        if self.formula_workbook is not None:
            self.formula_workbook.close()

        self.workbook = None
        self.formula_workbook = None
        self._virtual_sheets = {}
        self._virtual_fingerprint = None
        self.file_path = None
        self._sheet_cache.clear()
