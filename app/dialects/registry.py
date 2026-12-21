from __future__ import annotations

from app.dialects.base import DatabaseDialect


class DialectRegistry:
    """Central registry for database dialects."""

    def __init__(self):
        self._dialects: dict[str, DatabaseDialect] = {}

    def register(self, dialect: DatabaseDialect) -> None:
        key = dialect.engine_id.strip().lower()
        if not key:
            raise ValueError("Dialect engine_id cannot be empty.")
        self._dialects[key] = dialect

    def get(self, engine_id: str) -> DatabaseDialect:
        key = (engine_id or "").strip().lower()
        if not key:
            raise ValueError("No database engine selected.")
        if key not in self._dialects:
            raise KeyError(f"Unsupported database engine: '{engine_id}'.")
        return self._dialects[key]

    def has(self, engine_id: str) -> bool:
        return (engine_id or "").strip().lower() in self._dialects

    def list_dialects(self) -> list[DatabaseDialect]:
        return list(self._dialects.values())

    def engine_ids(self) -> list[str]:
        return list(self._dialects.keys())
