from __future__ import annotations

from datetime import date, datetime
from app.dialects.base import DatabaseDialect, DialectCapabilities


class OracleDialect(DatabaseDialect):
    engine_id = "oracle"
    display_name = "Oracle Database"
    default_port = 1521
    default_schema = ""
    supported_versions = "Oracle 12c / 19c / 21c / 23c"
    capabilities = DialectCapabilities(
        supports_schemas=True,
        supports_returning=False,
        returning_syntax="RETURNING ... INTO ... (PL/SQL bind only)",
        supports_upsert=True,
        upsert_strategy="MERGE INTO ... USING (SELECT ... FROM DUAL) ...",
        supports_bulk_values_update=True,
        bulk_update_strategy="MERGE INTO ... USING (SELECT ... FROM DUAL UNION ALL ...)",
        supports_multi_row_insert=True,
        multi_row_insert_strategy="INSERT ALL INTO ... VALUES (...) SELECT 1 FROM DUAL",
        supports_limit=False,
        supports_offset_fetch=True,
        supports_transactions=True,
        supports_identity_columns=True,
        supports_sequences=True,
        supports_json_type=True,
        supports_boolean_type=False,
        supports_uuid_type=False,
        supports_default_keyword=True,
        notes=(
            "Quote identifiers with double quotes (\"COLUMN_NAME\"). Oracle unquoted identifiers fold to uppercase.",
            "Multi-row INSERT uses INSERT ALL ... SELECT 1 FROM DUAL for 12c/19c compatibility.",
            "Booleans map to NUMBER(1) (1/0). Dates use DATE 'YYYY-MM-DD' and timestamps use TIMESTAMP '...'.",
        ),
    )

    def quote_identifier(self, identifier: str) -> str:
        if not isinstance(identifier, str) or "\x00" in identifier:
            raise ValueError("Invalid Oracle identifier.")
        return '"' + identifier.replace('"', '""') + '"'

    def serialize_boolean(self, value: bool) -> str:
        return "1" if value else "0"

    def serialize_bytes(self, value: bytes) -> str:
        return "HEXTORAW('" + value.hex() + "')"

    def serialize_date(self, value: date) -> str:
        return f"DATE '{value.isoformat()}'"

    def serialize_datetime(self, value: datetime) -> str:
        return f"TIMESTAMP '{value.isoformat(sep=' ')}'"

    def generate_insert_bulk(self, qualified: str, writable: list[str], bulk_rows: list[list[str]]) -> str:
        if not bulk_rows:
            return ""
        cols = ", ".join(self.quote_identifier(c) for c in writable)
        into_clauses = [
            f"  INTO {qualified} ({cols}) VALUES ({', '.join(vals)})"
            for vals in bulk_rows
        ]
        return "INSERT ALL\n" + "\n".join(into_clauses) + "\nSELECT 1 FROM DUAL;"

    def generate_update_bulk(
        self,
        qualified: str,
        bulk_value_columns: list[str],
        key_columns: list[str],
        value_rows: list[list[str]],
    ) -> str:
        if not value_rows or not bulk_value_columns:
            return ""
        update_cols = [c for c in bulk_value_columns if c not in key_columns]
        if not update_cols:
            return ""
        select_rows = []
        for vals in value_rows:
            aliased = [f"{val} AS {self.quote_identifier(col)}" for col, val in zip(bulk_value_columns, vals)]
            select_rows.append("SELECT " + ", ".join(aliased) + " FROM DUAL")
        on_clause = " AND ".join(
            f"target.{self.quote_identifier(c)} = src.{self.quote_identifier(c)}" for c in key_columns
        )
        set_clause = ", ".join(
            f"target.{self.quote_identifier(c)} = src.{self.quote_identifier(c)}" for c in update_cols
        )
        return (
            f"MERGE INTO {qualified} target\n"
            f"USING (\n  " + "\n  UNION ALL ".join(select_rows) + "\n"
            f") src\n"
            f"ON ({on_clause})\n"
            f"WHEN MATCHED THEN UPDATE SET {set_clause};"
        )

    def generate_upsert(
        self,
        qualified: str,
        writable: list[str],
        key_columns: list[str],
        bulk_rows: list[list[str]],
    ) -> tuple[str, str]:
        if not key_columns:
            raise ValueError("UPSERT requires at least one key column.")
        if not bulk_rows:
            return "", ""
        col_list = ", ".join(self.quote_identifier(c) for c in writable)
        on_clause = " AND ".join(
            f"target.{self.quote_identifier(c)} = src.{self.quote_identifier(c)}" for c in key_columns
        )
        update_cols = [c for c in writable if c not in key_columns]
        insert_vals = ", ".join(f"src.{self.quote_identifier(c)}" for c in writable)

        def _merge_for(rows_subset: list[list[str]]) -> str:
            select_rows = []
            for vals in rows_subset:
                aliased = [f"{val} AS {self.quote_identifier(col)}" for col, val in zip(writable, vals)]
                select_rows.append("SELECT " + ", ".join(aliased) + " FROM DUAL")
            parts = [
                f"MERGE INTO {qualified} target",
                "USING (\n  " + "\n  UNION ALL ".join(select_rows) + "\n) src",
                f"ON ({on_clause})",
            ]
            if update_cols:
                set_clause = ", ".join(
                    f"target.{self.quote_identifier(c)} = src.{self.quote_identifier(c)}"
                    for c in update_cols
                )
                parts.append(f"WHEN MATCHED THEN UPDATE SET {set_clause}")
            parts.append(f"WHEN NOT MATCHED THEN INSERT ({col_list}) VALUES ({insert_vals});")
            return "\n".join(parts)

        individual = [_merge_for([r]) for r in bulk_rows]
        bulk = _merge_for(bulk_rows)
        return "\n".join(individual), bulk
