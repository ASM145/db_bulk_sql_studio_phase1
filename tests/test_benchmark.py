import time
import unittest

from app.query.sql_generator import SqlGenerator
from app.query.query_models import QueryTarget


class SqlGeneratorBenchmarkTests(unittest.TestCase):
    def test_generate_2000_update_rows(self):
        target = QueryTarget(
            schema="crm",
            table="projects",
            columns=[
                {"column_name": "id", "data_type": "integer", "is_nullable": "NO", "is_primary_key": True, "is_identity": False, "is_generated": "NEVER", "column_default": None},
                {"column_name": "name", "data_type": "text", "is_nullable": "YES", "is_primary_key": False, "is_identity": False, "is_generated": "NEVER", "column_default": None},
            ],
            worksheet="Projects",
            column_map={"id": "Id", "name": "Name"},
            key_columns=["id"],
        )
        rows = [{"Id": index, "Name": f"Project {index}"} for index in range(1, 2001)]
        started = time.perf_counter()
        individual, bulk = SqlGenerator().generate("UPDATE", target, rows, ["id"])
        elapsed = time.perf_counter() - started
        self.assertLess(elapsed, 60.0)
        self.assertIn("UPDATE", individual)
        self.assertIn("FROM (VALUES", bulk)
        print(f"\n2000-row benchmark: {elapsed:.3f} seconds")
