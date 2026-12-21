import json
import math
import uuid
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.dialects import DatabaseDialect, PostgreSQLDialect, get_dialect
from app.query.sql_generator import (
    is_null_value, validate_sql_expression,
)
from app.query.options import ValidationPolicy
from app.query.transformations import transform_rows

# Value-vs-column-type findings are warnings by default so existing workflows are
# not blocked. Set to True to turn them into blocking errors.
TYPE_CHECK_BLOCKS = False
MAX_CELL_PROBLEMS = 500

_DEFAULT_DIALECT = PostgreSQLDialect()

_INT_RANGES = {
    "smallint": (-32768, 32767),
    "integer": (-2147483648, 2147483647),
    "bigint": (-9223372036854775808, 9223372036854775807),
}
_BOOL_TEXT = {"true", "false", "t", "f", "yes", "no", "y", "n", "on", "off", "1", "0"}
_TEXT_FAMILY = ("character", "text", "varchar", "nvarchar", "char", "clob", "string")


def _is_null_or_blank(value):
    return (
        is_null_value(value)
        or (isinstance(value, str) and (
            not value.strip() or value.strip().upper() == "[NULL]"
        ))
    )


def _short(value, limit=40):
    text = repr(value)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def check_cell(value, column, dialect: DatabaseDialect | None = None):
    """Return a reason string if value cannot go into column, else None.

    Local checks only; never touches the database. Returns None for NULLs
    (NOT NULL is checked separately) and for types it cannot judge safely.
    """
    if is_null_value(value):
        return None
    active_dialect = dialect or _DEFAULT_DIALECT
    raw_type = (column.get("data_type") or "").lower()
    norm_type = active_dialect.normalize_data_type(raw_type)
    if norm_type == "unknown":
        return None

    if norm_type in ("text", "varchar") or raw_type.startswith(_TEXT_FAMILY):
        max_len = column.get("character_maximum_length")
        if max_len and len(str(value)) > int(max_len):
            return f"text is {len(str(value))} characters; column allows {int(max_len)}"
        return None
    if isinstance(value, str) and not value.strip():
        return f"blank text cannot be stored in a {raw_type or norm_type} column"

    int_key = raw_type if raw_type in _INT_RANGES else (norm_type if norm_type in _INT_RANGES else None)
    if int_key:
        if isinstance(value, bool):
            return f"boolean is not a valid {int_key}"
        if isinstance(value, int):
            number = value
        else:
            try:
                dec = Decimal(str(value).strip())
            except InvalidOperation:
                return f"not a valid {int_key}"
            if not dec.is_finite() or dec != dec.to_integral_value():
                return f"not a whole number for {int_key}"
            number = int(dec)
        low, high = _INT_RANGES[int_key]
        if not low <= number <= high:
            return f"{number} is outside the {int_key} range"
        return None
    if norm_type == "decimal":
        if isinstance(value, bool):
            return "boolean is not a valid numeric"
        try:
            dec = Decimal(str(value).strip())
        except InvalidOperation:
            return "not a valid numeric"
        if not dec.is_finite():
            return "numeric value must be finite"
        precision, scale = column.get("numeric_precision"), column.get("numeric_scale")
        if precision is not None:
            scale = int(scale or 0)
            integer_digits = max(dec.adjusted() + 1, 0)
            if integer_digits > int(precision) - scale:
                return f"too many digits for numeric({int(precision)},{scale})"
        return None
    if norm_type == "float":
        if isinstance(value, bool):
            return f"boolean is not a valid {raw_type or 'float'}"
        try:
            if not math.isfinite(float(str(value).strip())):
                return "value must be finite"
        except ValueError:
            return f"not a valid {raw_type or 'float'}"
        return None
    if norm_type == "boolean":
        if isinstance(value, bool):
            return None
        if isinstance(value, int) and value in (0, 1):
            return None
        if isinstance(value, str) and value.strip().lower() in _BOOL_TEXT:
            return None
        return "not a valid boolean"
    if norm_type == "uuid":
        if isinstance(value, uuid.UUID):
            return None
        try:
            uuid.UUID(str(value).strip())
            return None
        except ValueError:
            return "not a valid uuid"
    if norm_type == "json":
        if not isinstance(value, str):
            return "JSON columns need text containing JSON"
        try:
            json.loads(value)
        except ValueError:
            return "not valid JSON"
        return None
    if norm_type == "date":
        if isinstance(value, (date, datetime)):
            return None
        if isinstance(value, str):
            try:
                date.fromisoformat(value.strip()[:10])
            except ValueError:
                return f"date is not in YYYY-MM-DD form ({active_dialect.display_name} may still accept it)"
            return None
        return "not a date"
    if norm_type == "timestamp":
        if isinstance(value, (date, datetime)):
            return None
        if isinstance(value, str):
            try:
                datetime.fromisoformat(value.strip())
            except ValueError:
                return f"timestamp is not in ISO form ({active_dialect.display_name} may still accept it)"
            return None
        return "not a timestamp"
    return None


class QueryValidator:
    def __init__(self, dialect: DatabaseDialect | str | None = None):
        if dialect is None:
            self.dialect: DatabaseDialect = PostgreSQLDialect()
        elif isinstance(dialect, str):
            self.dialect = get_dialect(dialect)
        else:
            self.dialect = dialect

    def validate(
        self,
        operation,
        target,
        excel_rows,
        key_columns,
        excel_headers=None,
        expected_rows: int | None = None,
        target_env: str = "DEV",
        policy: ValidationPolicy | None = None,
    ):
        operation = operation.upper()
        key_columns = key_columns or []
        policy = policy or ValidationPolicy()
        strict = policy.is_strict(target_env)
        select_insert = operation == "INSERT" and getattr(target, "insert_mode", "VALUES") == "SELECT"
        errors = []
        warnings = []
        if not select_insert:
            try:
                excel_rows = transform_rows(target, excel_rows)
            except ValueError as exc:
                errors.append(str(exc))
        column_by_name = {c["column_name"]: c for c in target.columns}

        if not target.worksheet:
            errors.append("No worksheet selected.")
        if not excel_rows and not select_insert:
            errors.append("Worksheet has no data rows.")
        if select_insert:
            try:
                validate_sql_expression(getattr(target, "insert_select_sql", ""), self.dialect, allow_select=True)
            except ValueError as exc:
                errors.append(f"Invalid INSERT INTO SELECT: {exc}")

        if operation == "UPSERT" and not self.dialect.capabilities.supports_upsert:
            errors.append(
                self.dialect.unsupported_reason("UPSERT")
                or f"UPSERT is not supported by {self.dialect.display_name}."
            )

        has_unverified = any(not c.get("is_verified", True) for c in target.columns)
        if has_unverified:
            message = f"Target uses unverified/manual or file-imported {self.dialect.display_name} metadata; verify column names and types before running."
            (errors if policy.require_verified else warnings).append(message)

        for db_col, excel_col in target.column_map.items():
            if db_col not in column_by_name:
                errors.append(f"Unknown mapped column: {db_col}")
                continue
            column = column_by_name[db_col]
            norm_type = self.dialect.normalize_data_type(column["data_type"])
            if norm_type != "unknown" and not self.dialect.is_supported_type(column["data_type"]):
                errors.append(f"Unsupported {self.dialect.display_name} type '{column['data_type']}' on {db_col}.")

        for db_col, source in (getattr(target, "value_sources", {}) or {}).items():
            if source == "EXPRESSION":
                try:
                    validate_sql_expression((target.sql_expressions or {}).get(db_col, ""), self.dialect)
                    warnings.append(
                        f"{db_col} uses user-provided SQL. Review the generated expression before export; it is never executed here."
                    )
                except ValueError as exc:
                    errors.append(f"Invalid SQL expression for {db_col}: {exc}")

        unmapped = [c["column_name"] for c in target.columns if c["column_name"] not in target.column_map]
        if unmapped and operation != "DELETE":
            warnings.append(f"{len(unmapped)} {self.dialect.display_name} columns are unmapped.")

        if operation == "UPDATE":
            expression_columns = {
                col for col, source in (getattr(target, "value_sources", {}) or {}).items()
                if source in ("EXPRESSION", "NULL")
            }
            mapped_update_columns = (set(target.column_map) | expression_columns) - set(key_columns)
            if not mapped_update_columns:
                errors.append(
                    "UPDATE needs at least one mapped non-key database column. "
                    "In Column mapping, select an Excel source for a column to update."
                )

        if operation == "DELETE":
            warnings.append(
                f"DELETE operation ({self.dialect.display_name}): run the generated SELECT verification preview before executing."
            )
            if str(target_env).upper() == "PROD":
                warnings.append("Target environment is PROD: double-check WHERE keys and expected affected row count.")

        uses_source_keys = operation in ("UPDATE", "SELECT", "DELETE", "UPSERT")
        if len(set(key_columns)) != len(key_columns):
            errors.append("Key columns must not be repeated.")
        if uses_source_keys:
            if not key_columns:
                errors.append(f"{operation} requires at least one key column.")
            for key in key_columns:
                if key not in target.column_map:
                    errors.append(f"Key column '{key}' is not mapped.")
                elif excel_headers is not None and target.column_map[key] not in set(excel_headers):
                    errors.append(
                        f"Key column '{key}' maps to Excel header '{target.column_map[key]}', "
                        f"which is not present on worksheet '{target.worksheet}'. Choose a valid header for this target."
                    )

        source_keys = []
        incomplete_key_rows = 0
        for row_number, row in enumerate(excel_rows, start=1):
            if key_columns and uses_source_keys:
                values = tuple(row.get(target.column_map[key]) if key in target.column_map else None for key in key_columns)
                missing = [
                    key for key in key_columns
                    if key not in target.column_map
                    or _is_null_or_blank(row.get(target.column_map[key]))
                ]
                if missing:
                    incomplete_key_rows += 1
                    if incomplete_key_rows <= 5:
                        key = missing[0]
                        header = target.column_map.get(key)
                        value_hint = f" (Excel column '{header}')" if header else ""
                        sheet_hint = f" on worksheet '{target.worksheet}'" if target.worksheet else ""
                        errors.append(
                            f"Missing key value for WHERE column '{key}'{value_hint}{sheet_hint}, data row {row_number}. "
                            "Check that this worksheet is assigned to the target and that the key mapping points to the correct header."
                        )
                else:
                    source_keys.append(values)
        if key_columns and uses_source_keys:
            duplicates = [key for key, count in Counter(source_keys).items() if count > 1]
            if duplicates:
                errors.append(f"Duplicate source keys found: {len(duplicates)} duplicate key group(s).")
            if incomplete_key_rows > 5:
                errors.append(f"{incomplete_key_rows - 5} additional row(s) have missing WHERE key values.")

        if operation in ("UPSERT", "UPDATE", "DELETE") and key_columns:
            known_constraints = [set(group) for group in (getattr(target, "unique_constraints", None) or []) if group]
            primary = {c["column_name"] for c in target.columns if c.get("is_primary_key")}
            if primary:
                known_constraints.append(primary)
            for column in target.columns:
                if column.get("is_unique") and not column.get("unique_constraint"):
                    known_constraints.append({column["column_name"]})
            grouped = {}
            for column in target.columns:
                name = column.get("unique_constraint")
                if name:
                    grouped.setdefault(name, set()).add(column["column_name"])
            known_constraints.extend(grouped.values())
            known = bool(known_constraints) or getattr(target, "constraint_metadata_known", None) is True
            selected = set(key_columns)
            if operation in ("UPDATE", "DELETE") and getattr(target, "constraint_metadata_known", None) is True and selected not in known_constraints:
                message = f"WHERE keys ({', '.join(key_columns)}) do not match a known primary/unique key; writes may affect more than one row per source key."
                (errors if strict else warnings).append(message)
        if operation == "UPSERT" and key_columns:
            if not known:
                message = "UPSERT conflict keys could not be verified: primary/unique constraint metadata is unavailable."
                (errors if strict else warnings).append(message)
            elif selected not in known_constraints:
                message = f"UPSERT conflict keys ({', '.join(key_columns)}) do not match a known primary/unique key."
                if self.dialect.engine_id in ("postgresql", "sqlite"):
                    errors.append(message)
                else:
                    (errors if strict else warnings).append(message)

        if operation in ("INSERT", "UPSERT") and not select_insert:
            for column in target.columns:
                db_col = column["column_name"]
                if (
                    column.get("is_nullable") == "NO"
                    and not self.dialect.is_identity_or_generated(column)
                    and not column.get("column_default")
                ):
                    if db_col not in target.column_map and (getattr(target, "value_sources", {}) or {}).get(db_col) not in ("EXPRESSION", "NULL"):
                        errors.append(f"Required NOT NULL column '{db_col}' is unmapped.")
                    elif (getattr(target, "value_sources", {}) or {}).get(db_col) == "NULL":
                        errors.append(f"Required NOT NULL column '{db_col}' cannot use NULL as its value source.")
                    elif (getattr(target, "value_sources", {}) or {}).get(db_col) != "EXPRESSION":
                        excel_col = target.column_map[db_col]
                        if any(_is_null_or_blank(row.get(excel_col)) for row in excel_rows):
                            errors.append(f"Required NOT NULL column '{db_col}' has missing values.")

        if expected_rows is not None and expected_rows > 0:
            if select_insert:
                warnings.append(f"Expected affected rows ({expected_rows}) cannot be verified locally for INSERT INTO SELECT; verify the source query before running.")
            elif len(excel_rows) != expected_rows:
                message = f"Expected affected rows ({expected_rows}) does not match worksheet row count ({len(excel_rows)})."
                warnings.append(message)
                if strict:
                    errors.append("Strict validation: expected row count mismatch.")

        # Value-vs-type checks on the Excel-sourced cells that will be written.
        cell_problems, cell_problem_total = ([], 0) if select_insert else self._check_cells(
            operation, target, excel_rows, key_columns, column_by_name, self.dialect
        )
        if cell_problem_total:
            summary = (
                f"{cell_problem_total} cell value(s) may not fit their {self.dialect.display_name} column types. "
                "See the listed rows below."
            )
            (errors if TYPE_CHECK_BLOCKS or strict else warnings).append(summary)

        if len(excel_rows) >= 10000:
            warnings.append("Large worksheet: 10,000 or more data rows.")

        risk = "LOW"
        if warnings or operation in ("UPDATE", "DELETE") and str(target_env).upper() == "PROD":
            risk = "MEDIUM"
        if errors:
            risk = "HIGH"
        return {
            "valid": not errors,
            "errors": errors,
            "warnings": warnings,
            "risk": risk,
            "dialect_id": self.dialect.engine_id,
            "cell_problems": cell_problems,
            "cell_problem_total": cell_problem_total,
        }

    @staticmethod
    def _check_cells(operation, target, excel_rows, key_columns, column_by_name, dialect: DatabaseDialect):
        sources = getattr(target, "value_sources", {}) or {}
        if operation in ("SELECT", "DELETE"):
            candidates = [c for c in key_columns if c in target.column_map]
        else:
            candidates = list(target.column_map)
        checked = []
        for db_col in candidates:
            column = column_by_name.get(db_col)
            if column is None or sources.get(db_col, "EXCEL") != "EXCEL":
                continue
            if operation == "INSERT" and (
                (dialect.capabilities.supports_sequences and dialect.is_sequence_backed(column))
                or dialect.is_identity_or_generated(column)
            ):
                continue
            checked.append((db_col, target.column_map[db_col], column))
        problems, total = [], 0
        for row_number, row in enumerate(excel_rows, start=1):
            for db_col, header, column in checked:
                reason = check_cell(row.get(header), column, dialect=dialect)
                if reason:
                    total += 1
                    if len(problems) < MAX_CELL_PROBLEMS:
                        problems.append({
                            "row": row_number, "column": db_col, "header": header,
                            "value": _short(row.get(header)), "reason": reason,
                        })
        return problems, total
