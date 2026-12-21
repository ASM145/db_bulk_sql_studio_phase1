from __future__ import annotations

from app.dialects.base import DatabaseDialect, DialectCapabilities


class RedshiftDialect(DatabaseDialect):
    engine_id = "redshift"
    display_name = "Amazon Redshift"
    default_port = 5439
    default_schema = "public"
    supported_versions = "Amazon Redshift"
    capabilities = DialectCapabilities(
        supports_schemas=True,
        supports_returning=False,
        supports_upsert=False,
        upsert_strategy="UNSUPPORTED (use staging table + MERGE or DELETE+INSERT)",
        supports_bulk_values_update=True,
        bulk_update_strategy="UPDATE ... FROM (SELECT ... UNION ALL SELECT ...)",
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
        supports_default_keyword=True,
        notes=(
            "Redshift does not support RETURNING or ON CONFLICT.",
            "Bulk UPDATE uses FROM (SELECT ... UNION ALL SELECT ...) AS data.",
        ),
    )

    def quote_identifier(self, identifier: str) -> str:
        if not isinstance(identifier, str) or "\x00" in identifier:
            raise ValueError("Invalid Redshift identifier.")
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
