from __future__ import annotations

from app.dialects.base import DatabaseDialect, DialectCapabilities


class Db2Dialect(DatabaseDialect):
    engine_id = "db2"
    display_name = "IBM Db2"
    default_port = 50000
    default_schema = "DB2INST1"
    supported_versions = "IBM Db2 LUW 11.1 / 11.5+"
    capabilities = DialectCapabilities(
        supports_schemas=True,
        supports_returning=False,
        supports_upsert=True,
        upsert_strategy="MERGE INTO ... USING (VALUES ...) AS src ...",
        supports_bulk_values_update=True,
        bulk_update_strategy="MERGE INTO ... USING (VALUES ...) AS src ...",
        supports_multi_row_insert=True,
        multi_row_insert_strategy="VALUES (...), (...)",
        supports_limit=False,
        supports_offset_fetch=True,
        supports_transactions=True,
        supports_identity_columns=True,
        supports_sequences=True,
        supports_json_type=False,
        supports_boolean_type=False,
        supports_uuid_type=False,
        supports_default_keyword=True,
        notes=(
            "Quote identifiers with double quotes (\"COLUMN_NAME\").",
            "Bulk UPDATE and UPSERT use MERGE INTO ... USING (VALUES ...).",
        ),
    )

    def quote_identifier(self, identifier: str) -> str:
        if not isinstance(identifier, str) or "\x00" in identifier:
            raise ValueError("Invalid Db2 identifier.")
        return '"' + identifier.replace('"', '""') + '"'

    def serialize_boolean(self, value: bool) -> str:
        return "1" if value else "0"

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
        col_list = ", ".join(self.quote_identifier(c) for c in bulk_value_columns)
        formatted = ",\n  ".join("(" + ", ".join(r) + ")" for r in value_rows)
        on_clause = " AND ".join(
            f"target.{self.quote_identifier(c)} = src.{self.quote_identifier(c)}" for c in key_columns
        )
        set_clause = ", ".join(
            f"target.{self.quote_identifier(c)} = src.{self.quote_identifier(c)}" for c in update_cols
        )
        return (
            f"MERGE INTO {qualified} AS target\n"
            f"USING (VALUES\n  {formatted}\n) AS src ({col_list})\n"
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
            formatted = ",\n  ".join("(" + ", ".join(r) + ")" for r in rows_subset)
            parts = [
                f"MERGE INTO {qualified} AS target",
                f"USING (VALUES\n  {formatted}\n) AS src ({col_list})",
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
