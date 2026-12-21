import json
import tempfile
import unittest
from pathlib import Path

from app.services.connection_service import ConnectionPreferences
from app.services.history_service import HistoryService


class LocalServiceTests(unittest.TestCase):
    def test_connection_preferences_never_persist_nested_password_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            service = ConnectionPreferences(folder)
            service.path.write_text(json.dumps({
                "ui": {"theme": "dark", "password_backup": "secret"},
                "password": "old-secret",
            }), encoding="utf-8")
            service.save({"host": "localhost", "port": 5432, "password": "new-secret"})
            saved = json.loads(service.path.read_text(encoding="utf-8"))
            self.assertEqual(saved["ui"]["theme"], "dark")
            self.assertNotIn("password", json.dumps(saved).casefold())
            self.assertEqual(service.load()["host"], "localhost")

    def test_history_records_sql_reference_and_sql_text(self):
        with tempfile.TemporaryDirectory() as folder:
            history = HistoryService(folder)
            reference = history.add_entry(
                "INSERT", ["public.items"], 1, "generated", sql_text="INSERT INTO public.items DEFAULT VALUES;"
            )
            entry = history.list_entries()[0]
            self.assertTrue(reference.startswith("SQL-"))
            self.assertEqual(entry["sql_reference"], reference)
            self.assertIn("DEFAULT VALUES", entry["sql_text"])


if __name__ == "__main__":
    unittest.main()
