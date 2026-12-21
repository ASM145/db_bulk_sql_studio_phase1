from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date, datetime, time
from decimal import Decimal
import math
import re
import uuid


@dataclass(frozen=True)
class DialectCapabilities:
    """Explicit capability flags for a database engine."""

    supports_schemas: bool = True
    supports_returning: bool = False
    returning_syntax: str = ""
    supports_upsert: bool = False
    upsert_strategy: str = "UNSUPPORTED"
    supports_bulk_values_update: bool = False
    bulk_update_strategy: str = "INDIVIDUAL_ONLY"
    supports_multi_row_insert: bool = True
    multi_row_insert_strategy: str = "VALUES_LIST"
    supports_limit: bool = True
    supports_offset_fetch: bool = True
    supports_top: bool = False
    supports_transactions: bool = True
    supports_identity_columns: bool = True
    supports_sequences: bool = False
    supports_json_type: bool = True
    supports_boolean_type: bool = True
    supports_uuid_type: bool = False
    supports_default_keyword: bool = True
    supports_typed_values_cast: bool = False
    notes: tuple[str, ...] = ()


class DatabaseDialect(ABC):
    """Abstract base class for all supported SQL database dialects."""

    engine_id: str = ""
    display_name: str = ""
    default_port: int = 5432
    default_schema: str = "public"
    supported_versions: str = ""
    capabilities: DialectCapabilities = DialectCapabilities()

    # Shared type-family prefixes used for normalization & validation
    _STANDARD_TYPE_MAP: dict[str, str] = {
        "int": "integer",
        "integer": "integer",
        "int4": "integer",
        "mediumint": "integer",
        "smallint": "smallint",
        "int2": "smallint",
        "tinyint": "smallint",
        "bigint": "bigint",
        "int8": "bigint",
        "int64": "bigint",
        "numeric": "decimal",
        "decimal": "decimal",
        "number": "decimal",
        "dec": "decimal",
        "real": "float",
        "float": "float",
        "float4": "float",
        "float8": "float",
        "double": "float",
        "double precision": "float",
        "binary_float": "float",
        "binary_double": "float",
        "boolean": "boolean",
        "bool": "boolean",
        "bit": "boolean",
        "text": "text",
        "clob": "text",
        "nclob": "text",
        "longtext": "text",
        "mediumtext": "text",
        "varchar": "varchar",
        "varchar2": "varchar",
        "nvarchar": "varchar",
        "nvarchar2": "varchar",
        "character varying": "varchar",
        "char": "varchar",
        "character": "varchar",
        "nchar": "varchar",
        "string": "text",
        "date": "date",
        "datetime": "timestamp",
        "datetime2": "timestamp",
        "smalldatetime": "timestamp",
        "timestamp": "timestamp",
        "timestamp_ntz": "timestamp",
        "timestamp_ltz": "timestamp",
        "timestamp_tz": "timestamp",
        "time": "time",
        "uuid": "uuid",
        "uniqueidentifier": "uuid",
        "json": "json",
        "jsonb": "json",
        "variant": "json",
        "bytea": "binary",
        "blob": "binary",
        "varbinary": "binary",
        "binary": "binary",
        "raw": "binary",
    }

    @abstractmethod
    def quote_identifier(self, identifier: str) -> str:
        """Quote a single SQL identifier according to this dialect's rules."""

    def quote_qualified_identifier(self, schema: str, table: str) -> str:
        """Quote a schema-qualified (or unqualified) table identifier."""
        if not table or not isinstance(table, str):
            raise ValueError(f"Invalid {self.display_name} table identifier.")
        if schema and str(schema).strip():
            return f"{self.quote_identifier(str(schema).strip())}.{self.quote_identifier(table)}"
        return self.quote_identifier(table)

    def _validate_text_value(self, value: str) -> None:
        if "\x00" in value:
            raise ValueError(f"{self.display_name} text values cannot contain a NUL character.")

    def serialize_string(self, value: str) -> str:
        """Serialize a string literal. Subclasses may override for escape rules."""
        self._validate_text_value(value)
        return "'" + value.replace("'", "''") + "'"

    def serialize_boolean(self, value: bool) -> str:
        return "TRUE" if value else "FALSE"

    def serialize_bytes(self, value: bytes) -> str:
        return "X'" + value.hex() + "'"

    def serialize_date(self, value: date) -> str:
        return "'" + value.isoformat() + "'"

    def serialize_datetime(self, value: datetime) -> str:
        return "'" + value.isoformat(sep=" ") + "'"

    def serialize_time(self, value: time) -> str:
        return "'" + value.isoformat() + "'"

    def serialize_literal(self, value, data_type: str = "") -> str:
        """Serialize a Python value into a SQL literal for this dialect."""
        if value is None:
            return "NULL"
        if isinstance(value, str):
            if value.strip().upper() == "[NULL]":
                return "NULL"
            return self.serialize_string(value)
        if isinstance(value, bool):
            return self.serialize_boolean(value)
        if isinstance(value, (int, Decimal)):
            return str(value)
        if isinstance(value, float):
            if not math.isfinite(value):
                raise ValueError("Non-finite numeric values are unsupported.")
            return repr(value)
        if isinstance(value, datetime):
            return self.serialize_datetime(value)
        if isinstance(value, date):
            return self.serialize_date(value)
        if isinstance(value, time):
            return self.serialize_time(value)
        if isinstance(value, bytes):
            return self.serialize_bytes(value)
        if isinstance(value, uuid.UUID):
            return "'" + str(value) + "'"
        raise ValueError(f"Unsupported value type: {type(value).__name__}")

    def normalize_data_type(self, native_type: str) -> str:
        """Map a native database type string to a canonical normalized type."""
        raw = (native_type or "").strip().lower()
        if not raw:
            return "unknown"
        base = raw.split("(", 1)[0].strip()
        # Handle "timestamp without time zone" / "timestamp with time zone" / "double precision"
        if base in self._STANDARD_TYPE_MAP:
            return self._STANDARD_TYPE_MAP[base]
        for prefix in ("timestamp", "datetime", "character varying", "varchar", "nvarchar", "char", "numeric", "decimal", "number", "int"):
            if base.startswith(prefix):
                return self._STANDARD_TYPE_MAP.get(prefix, "unknown")
        return "unknown"

    def is_supported_type(self, data_type: str) -> bool:
        """Return True if the data type can be safely serialized/validated."""
        norm = self.normalize_data_type(data_type)
        if norm != "unknown":
            return True
        raw = (data_type or "").strip().lower()
        return raw in ("serial", "bigserial", "smallserial", "sysname", "xml", "nvarchar2", "rowid")

    def is_sequence_backed(self, column: dict) -> bool:
        default = str(column.get("column_default") or "")
        return bool(re.match(r"^\s*nextval\s*\(", default, flags=re.IGNORECASE))

    def is_identity_or_generated(self, column: dict) -> bool:
        is_id = str(column.get("is_identity", "NO")).upper() in ("YES", "TRUE", "1")
        is_gen = str(column.get("is_generated", "NEVER")).upper() not in ("NEVER", "NO", "FALSE", "0", "")
        return is_id or is_gen

    def cast_for_values(self, literal: str, data_type: str) -> str:
        """Optional type cast for VALUES list (used by PostgreSQL/Redshift)."""
        return literal

    def format_pagination(self, limit: int, offset: int = 0) -> str:
        """Return dialect-appropriate pagination clause."""
        if limit < 0 or offset < 0:
            raise ValueError("LIMIT and OFFSET must be non-negative.")
        if self.capabilities.supports_limit:
            return f"LIMIT {limit}" + (f" OFFSET {offset}" if offset else "")
        if self.capabilities.supports_offset_fetch:
            return f"OFFSET {offset} ROWS FETCH NEXT {limit} ROWS ONLY"
        raise NotImplementedError(f"{self.display_name} pagination is not configured.")

    def format_returning(self, columns: list[str] | None = None) -> str | None:
        """Return RETURNING/OUTPUT clause if supported, else None."""
        if not self.capabilities.supports_returning:
            return None
        cols = ", ".join(self.quote_identifier(c) for c in columns) if columns else "*"
        return f"RETURNING {cols}"

    def unsupported_reason(self, feature: str) -> str | None:
        """Return an explicit explanation if a feature is unsupported."""
        if feature == "RETURNING" and not self.capabilities.supports_returning:
            return f"{self.display_name} does not support RETURNING on this operation; use the generated SELECT verification preview instead."
        if feature == "UPSERT" and not self.capabilities.supports_upsert:
            return f"{self.display_name} does not support single-statement UPSERT ({self.capabilities.upsert_strategy})."
        if feature == "BULK_UPDATE" and not self.capabilities.supports_bulk_values_update:
            return f"{self.display_name} bulk UPDATE is not available for this pattern; use individual UPDATE statements."
        return None

    def prompt_rules(self) -> list[str]:
        """Return dialect-specific rules for Codex / AI prompt generation."""
        rules = [
            f"Target SQL dialect: {self.display_name}.",
            f"Quote identifiers using {self.quote_identifier('column_name')}.",
        ]
        if self.capabilities.supports_limit:
            rules.append("Use LIMIT / OFFSET for pagination.")
        elif self.capabilities.supports_offset_fetch:
            rules.append("Use OFFSET ... ROWS FETCH NEXT ... ROWS ONLY (or TOP where appropriate) for pagination.")
        if self.capabilities.supports_upsert:
            rules.append(f"For UPSERT, use {self.capabilities.upsert_strategy}.")
        else:
            rules.append("Single-statement UPSERT is not supported; use explicit UPDATE + INSERT if needed.")
        if not self.capabilities.supports_boolean_type:
            rules.append("Boolean values must be represented using numeric/bit literals (1/0) rather than TRUE/FALSE.")
        for note in self.capabilities.notes:
            rules.append(note)
        return rules

    # ------------------------------------------------------------------
    # SQL Generation Hooks (with clean standard defaults)
    # ------------------------------------------------------------------

    def generate_select_individual(self, qualified: str, column_by_name: dict, column_map: dict, rows: list[dict], key_columns: list[str]) -> list[str]:
        statements = []
        for row in rows:
            predicates = []
            for db_col in key_columns:
                excel_col = column_map[db_col]
                predicates.append(
                    f"{self.quote_identifier(db_col)} = "
                    f"{self.serialize_literal(row[excel_col], column_by_name[db_col]['data_type'])}"
                )
            statements.append(f"SELECT * FROM {qualified} WHERE {' AND '.join(predicates)};")
        return statements

    def generate_select_bulk(self, qualified: str, column_by_name: dict, column_map: dict, rows: list[dict], key_columns: list[str]) -> str:
        predicates = []
        for row in rows:
            parts = [
                f"{self.quote_identifier(db_col)} = "
                f"{self.serialize_literal(row[column_map[db_col]], column_by_name[db_col]['data_type'])}"
                for db_col in key_columns
            ]
            predicates.append("(" + " AND ".join(parts) + ")")
        return f"SELECT * FROM {qualified}\nWHERE " + " OR ".join(predicates) + ";" if predicates else ""

    def generate_delete_individual(self, qualified: str, column_by_name: dict, column_map: dict, rows: list[dict], key_columns: list[str]) -> list[str]:
        statements = []
        for row in rows:
            predicates = [
                f"{self.quote_identifier(db_col)} = "
                f"{self.serialize_literal(row[column_map[db_col]], column_by_name[db_col]['data_type'])}"
                for db_col in key_columns
            ]
            statements.append(f"DELETE FROM {qualified} WHERE {' AND '.join(predicates)};")
        return statements

    def generate_delete_bulk(self, qualified: str, column_by_name: dict, column_map: dict, rows: list[dict], key_columns: list[str]) -> str:
        if not rows:
            return ""
        if len(key_columns) == 1:
            key_col = key_columns[0]
            excel_col = column_map[key_col]
            dt = column_by_name[key_col]["data_type"]
            literals = [self.serialize_literal(row[excel_col], dt) for row in rows]
            return f"DELETE FROM {qualified}\nWHERE {self.quote_identifier(key_col)} IN ({', '.join(literals)});"
        predicates = []
        for row in rows:
            parts = [
                f"{self.quote_identifier(db_col)} = "
                f"{self.serialize_literal(row[column_map[db_col]], column_by_name[db_col]['data_type'])}"
                for db_col in key_columns
            ]
            predicates.append("(" + " AND ".join(parts) + ")")
        return f"DELETE FROM {qualified}\nWHERE " + " OR ".join(predicates) + ";"

    def generate_insert_bulk(self, qualified: str, writable: list[str], bulk_rows: list[list[str]]) -> str:
        if not bulk_rows:
            return ""
        cols = ", ".join(self.quote_identifier(c) for c in writable)
        row_sql = ",\n  ".join("(" + ", ".join(vals) + ")" for vals in bulk_rows)
        return f"INSERT INTO {qualified} ({cols})\nVALUES\n  {row_sql};"

    def generate_update_bulk(
        self,
        qualified: str,
        bulk_value_columns: list[str],
        key_columns: list[str],
        value_rows: list[list[str]],
    ) -> str:
        """Default bulk UPDATE ... FROM (VALUES ...). Subclasses override for their dialect."""
        if not value_rows or not bulk_value_columns:
            return ""
        assignments = [
            f"{self.quote_identifier(db_col)} = data.{self.quote_identifier(db_col)}"
            for db_col in bulk_value_columns if db_col not in key_columns
        ]
        if not assignments:
            return ""
        predicates = " AND ".join(
            f"target.{self.quote_identifier(c)} = data.{self.quote_identifier(c)}" for c in key_columns
        )
        formatted_rows = ",\n  ".join("(" + ", ".join(r) + ")" for r in value_rows)
        col_list = ", ".join(self.quote_identifier(c) for c in bulk_value_columns)
        return (
            f"UPDATE {qualified} AS target\n"
            f"SET {', '.join(assignments)}\n"
            f"FROM (VALUES\n  {formatted_rows}\n"
            f") AS data ({col_list})\n"
            f"WHERE {predicates};"
        )

    def generate_upsert(
        self,
        qualified: str,
        writable: list[str],
        key_columns: list[str],
        bulk_rows: list[list[str]],
    ) -> tuple[str, str]:
        """Return (individual_sql, bulk_sql) for UPSERT, or raise NotImplementedError."""
        raise NotImplementedError(
            f"UPSERT is not supported for {self.display_name}."
        )
