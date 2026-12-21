import json
import uuid
from datetime import datetime
from pathlib import Path


DEFAULT_CATEGORIES = (
    "SELECT",
    "INSERT",
    "UPDATE",
    "DELETE",
    "REPORTING",
    "RECONCILIATION",
    "MAINTENANCE",
    "DDL",
    "TRANSACTIONS",
)


class SqlReferenceService:
    """Persist user-defined daily SQL queries in local JSON storage."""

    def __init__(self, app_directory=None):
        base_dir = Path(app_directory) if app_directory else (Path.home() / ".db_bulk_sql_studio")
        self.path = base_dir / "sql_reference_queries.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _read_raw(self):
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
        if not isinstance(data, list):
            return []
        normalized = []
        for item in data:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title", "")).strip()
            sql = str(item.get("sql", "")).strip()
            if not title or not sql:
                continue
            normalized.append({
                "id": str(item.get("id") or uuid.uuid4().hex[:12]),
                "title": title,
                "category": str(item.get("category") or "GENERAL").strip() or "GENERAL",
                "description": str(item.get("description") or "").strip(),
                "sql": str(item.get("sql") or ""),
                "pinned": bool(item.get("pinned", False)),
                "updated_at": str(item.get("updated_at") or ""),
            })
        return normalized

    def _write_raw(self, entries):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    def list_queries(self):
        entries = self._read_raw()
        pinned = [item for item in entries if item.get("pinned")]
        regular = [item for item in entries if not item.get("pinned")]
        pinned.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
        regular.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
        return pinned + regular

    def add_query(self, title, category, description, sql, pinned=False):
        clean_title = str(title).strip()
        clean_sql = str(sql).strip()
        if not clean_title:
            raise ValueError("Query title is required.")
        if not clean_sql:
            raise ValueError("SQL query text is required.")

        clean_category = str(category or "").strip() or "GENERAL"
        clean_description = str(description or "").strip()
        now = datetime.now().isoformat(timespec="seconds")

        entries = self._read_raw()
        record = {
            "id": uuid.uuid4().hex[:12],
            "title": clean_title,
            "category": clean_category,
            "description": clean_description,
            "sql": str(sql).rstrip(),
            "pinned": bool(pinned),
            "updated_at": now,
        }
        entries.insert(0, record)
        self._write_raw(entries)
        return record

    def update_query(self, query_id, title, category, description, sql, pinned=False):
        clean_title = str(title).strip()
        clean_sql = str(sql).strip()
        if not clean_title:
            raise ValueError("Query title is required.")
        if not clean_sql:
            raise ValueError("SQL query text is required.")

        clean_category = str(category or "").strip() or "GENERAL"
        clean_description = str(description or "").strip()
        now = datetime.now().isoformat(timespec="seconds")

        entries = self._read_raw()
        updated = None
        for item in entries:
            if item.get("id") == query_id:
                item["title"] = clean_title
                item["category"] = clean_category
                item["description"] = clean_description
                item["sql"] = str(sql).rstrip()
                item["pinned"] = bool(pinned)
                item["updated_at"] = now
                updated = dict(item)
                break
        if updated is None:
            return None
        self._write_raw(entries)
        return updated

    def delete_query(self, query_id):
        entries = self._read_raw()
        remaining = [item for item in entries if item.get("id") != query_id]
        if len(remaining) == len(entries):
            return False
        self._write_raw(remaining)
        return True

    def toggle_pin(self, query_id):
        entries = self._read_raw()
        updated = None
        for item in entries:
            if item.get("id") == query_id:
                item["pinned"] = not bool(item.get("pinned", False))
                item["updated_at"] = datetime.now().isoformat(timespec="seconds")
                updated = dict(item)
                break
        if updated is None:
            return None
        self._write_raw(entries)
        return updated

    def categories(self):
        seen = {}
        for item in self._read_raw():
            cat = item.get("category", "").strip()
            if cat and cat.casefold() not in seen:
                seen[cat.casefold()] = cat
        return sorted(seen.values(), key=str.casefold)
