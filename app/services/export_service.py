from datetime import datetime
from pathlib import Path


class ExportService:
    @staticmethod
    def export_sql(path, operation, targets, individual_sql, bulk_sql, engine_name=""):
        output = Path(path)
        timestamp = datetime.now().isoformat(timespec="seconds")
        engine_line = f"-- Database Engine: {engine_name}\n" if engine_name else ""
        text = (
            "-- DB Bulk SQL Studio generated SQL\n"
            f"-- Generation date: {timestamp}\n"
            f"{engine_line}"
            f"-- Operation: {operation}\n"
            f"-- Targets: {', '.join(targets)}\n"
            "-- IMPORTANT: This application did not execute this SQL.\n\n"
            "-- INDIVIDUAL SQL\n" + individual_sql + "\n\n"
            "-- BULK SQL\n" + bulk_sql + "\n"
        )
        output.write_text(text, encoding="utf-8")
        return str(output)
