import json
from pathlib import Path


class ConnectionPreferences:
    """Persist non-secret PostgreSQL connection fields only."""

    FIELDS = ("engine_id", "host", "port", "dbname", "user", "sslmode", "connect_timeout")

    def __init__(self, directory=None):
        self.path = Path(directory or (Path.home() / ".db_bulk_sql_studio")) / "connection.json"

    def load(self):
        if not self.path.exists():
            return {}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Saved connection settings must be a JSON object.")
        return {key: data[key] for key in self.FIELDS if key in data}

    def save(self, settings):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        previous = {}
        if self.path.exists():
            try:
                existing = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    previous = existing
            except (OSError, json.JSONDecodeError):
                previous = {}
        # Recursively remove legacy/accidental password fields while preserving unrelated settings.
        previous = self._without_password_fields(previous)
        previous.update({key: settings[key] for key in self.FIELDS if key in settings})
        self.path.write_text(json.dumps(previous, indent=2), encoding="utf-8")

    @classmethod
    def _without_password_fields(cls, value):
        if isinstance(value, dict):
            return {
                key: cls._without_password_fields(item)
                for key, item in value.items()
                if "password" not in str(key).casefold()
            }
        if isinstance(value, list):
            return [cls._without_password_fields(item) for item in value]
        return value

    def clear(self):
        if self.path.exists():
            self.path.unlink()
