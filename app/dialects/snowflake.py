from __future__ import annotations

from app.dialects.base import DatabaseDialect, DialectCapabilities


class SnowflakeDialect(DatabaseDialect):
    engine_id = "snowflake"
    display_name = "Snowflake"
    default_port = 443
    default_schema = "PUBLIC"
    supported_versions = "Snowflake Cloud"
    capabilities = DialectCapabilities(
        supports_schemas=True,
        supports_returning=False,
        supports_upsert=True,
        upsert_strategy="MERGE INTO ... USING (SELECT ... UNION ALL ...) AS src ...",
        supports_bulk_values_update=True,
        bulk_update_strategy="UPDATE ... FROM (SELECT ... UNION ALL SELECT ...)",
        supports_multi_row_insert=True,
        multi_row_insert_strategy="VALUES (...), (...)",
        supports_limit=True,
        supports_offset_fetch=True,
        supports_transactions=True,
        supports_identity_columns=True,
        supports_sequences=True,
        supports_json_type=True,
        supports_boolean_type=True,
        supports_uuid_type=False,
        supports_default_keyword=False,
        notes=(
            "Quote identifiers with double quotes (\"COLUMN_NAME\").",
            "Snowflake does not support DEFAULT inside multi-row VALUES(...); omit columns or use NULL.",
        ),
    )

    def quote_identifier(self, identifier: str) -> str:
        if not isinstance(identifier, str) or "\x00" in identifier:
            raise ValueError("Invalid Snowflake identifier.")
        return '"' + identifier.replace('"', '""') + '"'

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
            f"{self.quote_identifier(c)} = data.{self.quote_identifier(c)}"
            for c in bulk_value_columns if c not in key_columns
        ]
        if not assignments:
            return ""
        select_rows = []
        for idx, vals in enumerate(value_rows):
            if idx == 0:
                cols = [f"{val} AS {self.quote_identifier(col)}" for col, val in zip(bulk_value_columns, vals)]
                select_rows.append("SELECT " + ", ".join(cols))
            else:
                select_rows.append("SELECT " + ", ".join(vals))
        predicates = " AND ".join(
            f"target.{self.quote_identifier(c)} = data.{self.quote_identifier(c)}" for c in key_columns
        )
        return (
            f"UPDATE {qualified} AS target\n"
            f"SET {', '.join(assignments)}\n"
            f"FROM (\n  " + "\n  UNION ALL ".join(select_rows) + "\n"
            f") AS data\n"
            f"WHERE {predicates};"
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
            for idx, vals in enumerate(rows_subset):
                if idx == 0:
                    cols = [f"{val} AS {self.quote_identifier(col)}" for col, val in zip(writable, vals)]
                    select_rows.append("SELECT " + ", ".join(cols))
                else:
                    select_rows.append("SELECT " + ", ".join(vals))
            parts = [
                f"MERGE INTO {qualified} AS target",
                "USING (\n  " + "\n  UNION ALL ".join(select_rows) + "\n) AS src",
                f"ON {on_clause}",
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
