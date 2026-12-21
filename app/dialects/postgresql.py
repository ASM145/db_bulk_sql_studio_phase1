from __future__ import annotations

from app.dialects.base import DatabaseDialect, DialectCapabilities


class PostgreSQLDialect(DatabaseDialect):
    engine_id = "postgresql"
    display_name = "PostgreSQL"
    default_port = 5432
    default_schema = "public"
    supported_versions = "PostgreSQL 12+"
    capabilities = DialectCapabilities(
        supports_schemas=True,
        supports_returning=True,
        returning_syntax="RETURNING *",
        supports_upsert=True,
        upsert_strategy="ON CONFLICT (...) DO UPDATE SET ...",
        supports_bulk_values_update=True,
        bulk_update_strategy="UPDATE ... FROM (VALUES ...)",
        supports_multi_row_insert=True,
        multi_row_insert_strategy="VALUES (...), (...)",
        supports_limit=True,
        supports_offset_fetch=True,
        supports_transactions=True,
        supports_identity_columns=True,
        supports_sequences=True,
        supports_json_type=True,
        supports_boolean_type=True,
        supports_uuid_type=True,
        supports_default_keyword=True,
        supports_typed_values_cast=True,
        notes=(
            "Use E'...' escape strings when backslashes or control characters are present.",
            "Type-cast the first row in VALUES(...) lists so PostgreSQL resolves non-text column types.",
        ),
    )

    _TEXT_TYPE_PREFIXES = ("character", "text")

    def quote_identifier(self, identifier: str) -> str:
        if not isinstance(identifier, str) or "\x00" in identifier:
            raise ValueError("Invalid PostgreSQL identifier.")
        return '"' + identifier.replace('"', '""') + '"'

    def serialize_string(self, value: str) -> str:
        self._validate_text_value(value)
        if any(char in value for char in "\\\n\r\t"):
            escaped = (
                value.replace("\\", "\\\\")
                .replace("\n", "\\n")
                .replace("\r", "\\r")
                .replace("\t", "\\t")
                .replace("'", "''")
            )
            return "E'" + escaped + "'"
        return "'" + value.replace("'", "''") + "'"

    def serialize_bytes(self, value: bytes) -> str:
        return "decode('" + value.hex() + "', 'hex')"

    def cast_for_values(self, literal: str, data_type: str) -> str:
        normalized = (data_type or "").strip().lower()
        if not normalized or normalized.startswith(self._TEXT_TYPE_PREFIXES):
            return literal
        if literal == "DEFAULT":
            return literal
        return f"{literal}::{normalized}"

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
                f"{self.quote_identifier(c)} = EXCLUDED.{self.quote_identifier(c)}"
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
