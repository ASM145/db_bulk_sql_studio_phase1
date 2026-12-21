from __future__ import annotations

from app.dialects.base import DatabaseDialect, DialectCapabilities


class SQLServerDialect(DatabaseDialect):
    engine_id = "sqlserver"
    display_name = "Microsoft SQL Server"
    default_port = 1433
    default_schema = "dbo"
    supported_versions = "SQL Server 2016+"
    capabilities = DialectCapabilities(
        supports_schemas=True,
        supports_returning=True,
        returning_syntax="OUTPUT INSERTED.* / DELETED.*",
        supports_upsert=True,
        upsert_strategy="MERGE INTO ... USING (VALUES ...) AS src ...",
        supports_bulk_values_update=True,
        bulk_update_strategy="UPDATE target SET ... FROM (VALUES ...) AS data (...)",
        supports_multi_row_insert=True,
        multi_row_insert_strategy="VALUES (...), (...)",
        supports_limit=False,
        supports_offset_fetch=True,
        supports_top=True,
        supports_transactions=True,
        supports_identity_columns=True,
        supports_sequences=True,
        supports_json_type=False,
        supports_boolean_type=False,
        supports_uuid_type=True,
        supports_default_keyword=True,
        notes=(
            "Quote identifiers with square brackets ([column_name]).",
            "Booleans map to BIT (1/0). Use OFFSET ... FETCH NEXT ... ROWS ONLY for pagination.",
        ),
    )

    def quote_identifier(self, identifier: str) -> str:
        if not isinstance(identifier, str) or "\x00" in identifier:
            raise ValueError("Invalid SQL Server identifier.")
        return "[" + identifier.replace("]", "]]") + "]"

    def serialize_boolean(self, value: bool) -> str:
        return "1" if value else "0"

    def serialize_bytes(self, value: bytes) -> str:
        return "0x" + value.hex()

    def format_returning(self, columns: list[str] | None = None) -> str | None:
        cols = ", ".join(f"INSERTED.{self.quote_identifier(c)}" for c in columns) if columns else "INSERTED.*"
        return f"OUTPUT {cols}"

    def generate_update_bulk(
        self,
        qualified: str,
        bulk_value_columns: list[str],
        key_columns: list[str],
        value_rows: list[list[str]],
    ) -> str:
        if not value_rows or not bulk_value_columns:
            return ""
        assignments = [
            f"target.{self.quote_identifier(c)} = data.{self.quote_identifier(c)}"
            for c in bulk_value_columns if c not in key_columns
        ]
        if not assignments:
            return ""
        predicates = " AND ".join(
            f"target.{self.quote_identifier(c)} = data.{self.quote_identifier(c)}" for c in key_columns
        )
        formatted_rows = ",\n  ".join("(" + ", ".join(r) + ")" for r in value_rows)
        col_list = ", ".join(self.quote_identifier(c) for c in bulk_value_columns)
        return (
            f"UPDATE target\n"
            f"SET {', '.join(assignments)}\n"
            f"FROM {qualified} AS target\n"
            f"INNER JOIN (VALUES\n  {formatted_rows}\n"
            f") AS data ({col_list}) ON {predicates};"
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
            f"target.{self.quote_identifier(c)} = src.{self.quote_identifier(c)}"
            for c in key_columns
        )
        update_cols = [c for c in writable if c not in key_columns]
        matched_clause = (
            "WHEN MATCHED THEN UPDATE SET "
            + ", ".join(f"target.{self.quote_identifier(c)} = src.{self.quote_identifier(c)}" for c in update_cols)
            if update_cols else ""
        )
        insert_vals = ", ".join(f"src.{self.quote_identifier(c)}" for c in writable)
        not_matched = f"WHEN NOT MATCHED THEN INSERT ({col_list}) VALUES ({insert_vals})"

        def _merge_for(rows_subset: list[list[str]]) -> str:
            formatted = ",\n  ".join("(" + ", ".join(r) + ")" for r in rows_subset)
            parts = [
                f"MERGE INTO {qualified} AS target",
                f"USING (VALUES\n  {formatted}\n) AS src ({col_list})",
                f"ON {on_clause}",
            ]
            if matched_clause:
                parts.append(matched_clause)
            parts.append(not_matched + ";")
            return "\n".join(parts)

        individual = [_merge_for([r]) for r in bulk_rows]
        bulk = _merge_for(bulk_rows)
        return "\n".join(individual), bulk
