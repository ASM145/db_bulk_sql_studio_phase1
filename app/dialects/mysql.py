from __future__ import annotations

from app.dialects.base import DatabaseDialect, DialectCapabilities


class MySQLDialect(DatabaseDialect):
    engine_id = "mysql"
    display_name = "MySQL"
    default_port = 3306
    default_schema = ""
    supported_versions = "MySQL 5.7 / 8.0+"
    capabilities = DialectCapabilities(
        supports_schemas=True,
        supports_returning=False,
        supports_upsert=True,
        upsert_strategy="INSERT ... ON DUPLICATE KEY UPDATE ...",
        supports_bulk_values_update=True,
        bulk_update_strategy="UPDATE ... JOIN (SELECT ... UNION ALL SELECT ...)",
        supports_multi_row_insert=True,
        multi_row_insert_strategy="VALUES (...), (...)",
        supports_limit=True,
        supports_offset_fetch=False,
        supports_transactions=True,
        supports_identity_columns=True,
        supports_sequences=False,
        supports_json_type=True,
        supports_boolean_type=True,
        supports_uuid_type=False,
        supports_default_keyword=True,
        notes=(
            "Quote identifiers with backticks (`column_name`).",
            "MySQL does not support RETURNING on UPDATE/DELETE; use the SELECT verification preview.",
        ),
    )

    def quote_identifier(self, identifier: str) -> str:
        if not isinstance(identifier, str) or "\x00" in identifier:
            raise ValueError("Invalid MySQL identifier.")
        return "`" + identifier.replace("`", "``") + "`"

    def serialize_string(self, value: str) -> str:
        self._validate_text_value(value)
        escaped = (
            value.replace("\\", "\\\\")
            .replace("\n", "\\n")
            .replace("\r", "\\r")
            .replace("\t", "\\t")
            .replace("'", "''")
        )
        return "'" + escaped + "'"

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
        select_rows = []
        for idx, vals in enumerate(value_rows):
            if idx == 0:
                cols = [f"{val} AS {self.quote_identifier(col)}" for col, val in zip(bulk_value_columns, vals)]
                select_rows.append("SELECT " + ", ".join(cols))
            else:
                select_rows.append("SELECT " + ", ".join(vals))
        join_predicates = " AND ".join(
            f"target.{self.quote_identifier(c)} = data.{self.quote_identifier(c)}" for c in key_columns
        )
        return (
            f"UPDATE {qualified} AS target\n"
            f"JOIN (\n  " + "\n  UNION ALL ".join(select_rows) + "\n"
            f") AS data ON {join_predicates}\n"
            f"SET {', '.join(assignments)};"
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
        cols = ", ".join(self.quote_identifier(c) for c in writable)
        update_cols = [c for c in writable if c not in key_columns]
        if update_cols:
            set_clause = ", ".join(
                f"{self.quote_identifier(c)} = VALUES({self.quote_identifier(c)})"
                for c in update_cols
            )
        else:
            first_key = self.quote_identifier(key_columns[0])
            set_clause = f"{first_key} = {first_key}"

        individual = [
            f"INSERT INTO {qualified} ({cols}) VALUES ({', '.join(vals)}) "
            f"ON DUPLICATE KEY UPDATE {set_clause};"
            for vals in bulk_rows
        ]
        row_sql = ",\n  ".join("(" + ", ".join(vals) + ")" for vals in bulk_rows)
        bulk = (
            f"INSERT INTO {qualified} ({cols})\n"
            f"VALUES\n  {row_sql}\n"
            f"ON DUPLICATE KEY UPDATE {set_clause};"
        ) if bulk_rows else ""
        return "\n".join(individual), bulk
