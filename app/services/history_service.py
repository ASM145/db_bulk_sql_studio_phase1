import json
from datetime import datetime
from pathlib import Path


class HistoryService:
    def __init__(self, app_directory, *, store_sql=True, retention=200):
        self.path = Path(app_directory) / "query_history.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.store_sql = store_sql
        self.retention = max(1, min(int(retention), 1000))

    def list_entries(self):
        if not self.path.exists():
            return []
        try:
            entries = json.loads(self.path.read_text(encoding="utf-8"))
            return entries if isinstance(entries, list) else []
        except (json.JSONDecodeError, OSError):
            return []

    def _write(self, entries):
        self.path.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    @staticmethod
    def _safe_snapshot(snapshot):
        if not isinstance(snapshot, dict):
            return {}
        return {target: {key: value for key, value in data.items() if key not in ("sql_expressions", "insert_select_sql")}
                if isinstance(data, dict) else data for target, data in snapshot.items()}

    def add_entry(self, operation, target_tables, row_count, status, sql_reference="", sql_text="", engine_id="", mapping_snapshot=None):
        entries = self.list_entries()
        created_at = datetime.now().isoformat(timespec="seconds")
        if not self.store_sql:
            sql_text = ""
            mapping_snapshot = self._safe_snapshot(mapping_snapshot)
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
            "mapping_snapshot": mapping_snapshot or {},
        })
        self._write(entries[:self.retention])
        return sql_reference

    def clear(self):
        if self.path.exists():
            self.path.unlink()

    def redact_sql(self):
        entries = self.list_entries()
        for entry in entries:
            entry["sql_text"] = ""
            entry["mapping_snapshot"] = self._safe_snapshot(entry.get("mapping_snapshot"))
        self._write(entries)

    def apply_retention(self):
        self._write(self.list_entries()[:self.retention])
