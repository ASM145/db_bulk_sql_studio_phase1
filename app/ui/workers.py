from threading import Event

from PySide6.QtCore import QObject, Signal


class GenerationWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(int, int)

    def __init__(self, service, operation, inputs, *, environment, expected_rows, policy, options):
        super().__init__()
        self.service = service
        self.operation = operation
        self.inputs = inputs
        self.environment = environment
        self.expected_rows = expected_rows
        self.policy = policy
        self.options = options
        self._cancelled = Event()

    def cancel(self):
        self._cancelled.set()

    def run(self):
        try:
            report = self.service.generate(self.operation, self.inputs, environment=self.environment,
                                           expected_rows=self.expected_rows, policy=self.policy, options=self.options,
                                           progress=lambda done, total: self.progress.emit(done, total), cancelled=self._cancelled.is_set)
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.finished.emit(report)


class SheetPreviewWorker(QObject):
    finished = Signal(str, object)
    failed = Signal(str)

    def __init__(self, path, sheet, limit):
        super().__init__()
        self.path = str(path)
        self.sheet = sheet
        self.limit = limit

    def run(self):
        from app.excel_service import ExcelService
        try:
            preview = ExcelService.preview_sheet_file(self.path, self.sheet, self.limit)
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.finished.emit(self.path, preview)


class FileLoadWorker(QObject):
    finished = Signal(object, str, object)
    failed = Signal(str)

    def __init__(self, service, path, preview_limit=100, encoding="utf-8-sig", delimiter=None):
        super().__init__()
        self.service = service
        self.path = path
        self.preview_limit = preview_limit
        self.encoding = encoding
        self.delimiter = delimiter

    def run(self):
        try:
            sheets = self.service.open_file(self.path, encoding=self.encoding, delimiter=self.delimiter)
            preview = self.service.preview_sheet(sheets[0], self.preview_limit) if sheets else None
        except Exception as exc:
            self.service.close()
            self.failed.emit(str(exc))
        else:
            self.finished.emit(self.service, self.path, preview)
