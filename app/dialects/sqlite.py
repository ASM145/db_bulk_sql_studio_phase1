from __future__ import annotations

from app.dialects.base import DatabaseDialect, DialectCapabilities


class SQLiteDialect(DatabaseDialect):
    engine_id = "sqlite"
    display_name = "SQLite"
    default_port = 0
    default_schema = "main"
    supported_versions = "SQLite 3.35+"
    capabilities = DialectCapabilities(
        supports_schemas=False,
        supports_returning=True,
        returning_syntax="RETURNING * (SQLite 3.35+)",
        supports_upsert=True,
        upsert_strategy="ON CONFLICT (...) DO UPDATE SET ... (SQLite 3.24+)",
        supports_bulk_values_update=True,
        bulk_update_strategy="UPDATE ... FROM (VALUES ...) (SQLite 3.33+)",
        supports_multi_row_insert=True,
        multi_row_insert_strategy="VALUES (...), (...)",
        supports_limit=True,
        supports_offset_fetch=False,
        supports_transactions=True,
        supports_identity_columns=True,
        supports_sequences=False,
        supports_json_type=False,
        supports_boolean_type=True,
        supports_uuid_type=False,
        supports_default_keyword=False,
        notes=(
            "SQLite does not support the DEFAULT keyword inside VALUES(...); omit columns or use NULL.",
            "UPDATE ... FROM requires SQLite 3.33+ and RETURNING requires SQLite 3.35+.",
        ),
    )

    def quote_identifier(self, identifier: str) -> str:
        if not isinstance(identifier, str) or "\x00" in identifier:
            raise ValueError("Invalid SQLite identifier.")
        return '"' + identifier.replace('"', '""') + '"'

    def quote_qualified_identifier(self, schema: str, table: str) -> str:
        if not table or not isinstance(table, str):
            raise ValueError("Invalid SQLite table identifier.")
        if schema and schema.strip() and schema.strip().lower() != "main":
            return f"{self.quote_identifier(schema.strip())}.{self.quote_identifier(table)}"
        return self.quote_identifier(table)

    def generate_upsert(
        self,
        qualified: str,
        writable: list[str],
        key_columns: list[str],
        bulk_rows: list[list[str]],
    ) -> tuple[str, str]:
        if not key_columns:
            raise ValueError("UPSERT requires at least one key column.")
        cols = ", ".join(self.quote_identifier(c) for c in writable)
        conflict_cols = ", ".join(self.quote_identifier(c) for c in key_columns)
        update_cols = [c for c in writable if c not in key_columns]
        if update_cols:
            set_clause = ", ".join(
                f"{self.quote_identifier(c)} = excluded.{self.quote_identifier(c)}"
                for c in update_cols
            )
            conflict_action = f"DO UPDATE SET {set_clause}"
        else:
            conflict_action = "DO NOTHING"

        individual = [
            f"INSERT INTO {qualified} ({cols}) VALUES ({', '.join(vals)}) "
            f"ON CONFLICT ({conflict_cols}) {conflict_action};"
            for vals in bulk_rows
        ]
        row_sql = ",\n  ".join("(" + ", ".join(vals) + ")" for vals in bulk_rows)
        bulk = (
            f"INSERT INTO {qualified} ({cols})\n"
            f"VALUES\n  {row_sql}\n"
            f"ON CONFLICT ({conflict_cols}) {conflict_action};"
        ) if bulk_rows else ""
        return "\n".join(individual), bulk
