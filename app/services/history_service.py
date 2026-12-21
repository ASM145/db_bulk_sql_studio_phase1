import json
from datetime import datetime
from pathlib import Path


class HistoryService:
    def __init__(self, app_directory):
        self.path = Path(app_directory) / "query_history.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def list_entries(self):
        if not self.path.exists():
            return []
        try:
            entries = json.loads(self.path.read_text(encoding="utf-8"))
            return entries if isinstance(entries, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def add_entry(self, operation, target_tables, row_count, status, sql_reference="", sql_text="", engine_id=""):
        entries = self.list_entries()
        created_at = datetime.now().isoformat(timespec="seconds")
        if sql_text and not sql_reference:
            sql_reference = "SQL-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        entries.insert(0, {
            "date_time": created_at,
            "engine_id": engine_id,
            "operation": operation,
            "target_tables": target_tables,
            "row_count": row_count,
            "status": status,
            "sql_reference": sql_reference,
            "sql_text": sql_text,
        })
        entries = entries[:200]
        self.path.write_text(json.dumps(entries, indent=2), encoding="utf-8")
        return sql_reference
