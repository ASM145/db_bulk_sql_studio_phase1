from __future__ import annotations

import re

from app.dialects import DatabaseDialect, PostgreSQLDialect, get_dialect
from app.query.sql_parser import parse_expression, parse_select
from app.query.transformations import transform_rows

_DEFAULT_DIALECT = PostgreSQLDialect()


def quote_identifier(identifier: str, dialect: DatabaseDialect | None = None) -> str:
    return (dialect or _DEFAULT_DIALECT).quote_identifier(identifier)


def quote_qualified_identifier(schema: str, table: str, dialect: DatabaseDialect | None = None) -> str:
    return (dialect or _DEFAULT_DIALECT).quote_qualified_identifier(schema, table)


def serialize_literal(value, data_type: str = "", dialect: DatabaseDialect | None = None) -> str:
    return (dialect or _DEFAULT_DIALECT).serialize_literal(value, data_type)


def cast_for_values(literal: str, data_type: str, dialect: DatabaseDialect | None = None) -> str:
    """Type a literal inside a VALUES list when the dialect supports/needs it."""
    return (dialect or _DEFAULT_DIALECT).cast_for_values(literal, data_type)


def is_null_value(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip().upper() == "[NULL]")


def is_supported_type(data_type: str, dialect: DatabaseDialect | None = None) -> bool:
    return (dialect or _DEFAULT_DIALECT).is_supported_type(data_type)


def is_sequence_backed(column: dict, dialect: DatabaseDialect | None = None) -> bool:
    return (dialect or _DEFAULT_DIALECT).is_sequence_backed(column)


class SqlGenerator:
    def __init__(self, dialect: DatabaseDialect | str | None = None):
        if dialect is None:
            self.dialect: DatabaseDialect = PostgreSQLDialect()
        elif isinstance(dialect, str):
            self.dialect = get_dialect(dialect)
        else:
            self.dialect = dialect

    def generate(self, operation: str, target, rows: list[dict], key_columns: list[str] | None = None, *, include_preview=True):
        operation = operation.upper()
        key_columns = key_columns or []
        if not (operation == "INSERT" and getattr(target, "insert_mode", "VALUES") == "SELECT"):
            rows = transform_rows(target, rows)
        qualified = self.dialect.quote_qualified_identifier(target.schema, target.table)
        columns = target.columns
        column_map = target.column_map

        if operation == "UPDATE":
            return self._update(qualified, columns, column_map, rows, key_columns, target, include_preview)
        if operation == "INSERT":
            return self._insert(qualified, columns, column_map, rows, target)
        if operation == "DELETE":
            return self._delete(qualified, columns, column_map, rows, key_columns, include_preview)
        if operation == "UPSERT":
            return self._upsert(qualified, columns, column_map, rows, key_columns, target)
        if operation == "SELECT":
            return self._select(qualified, columns, column_map, rows, key_columns)
        raise ValueError(f"Unsupported SQL operation: {operation}")

    def verification_sql(self, target, rows, key_columns):
        if not key_columns:
            return ""
        rows = transform_rows(target, rows)
        qualified = self.dialect.quote_qualified_identifier(target.schema, target.table)
        columns = {c["column_name"]: c for c in target.columns}
        return self.dialect.generate_select_bulk(qualified, columns, target.column_map, rows, key_columns)

    def _update(self, qualified, columns, column_map, rows, key_columns, target=None, include_preview=True):
        if not key_columns:
            raise ValueError("UPDATE requires at least one primary key column.")

        column_by_name = {c["column_name"]: c for c in columns}
        individual = []
        for index, row in enumerate(rows, start=1):
            if any(
                is_null_value(row.get(column_map[c]))
                or (isinstance(row.get(column_map[c]), str) and not row.get(column_map[c]).strip())
                for c in key_columns
            ):
                raise ValueError(f"Row {index}: UPDATE key value cannot be NULL.")

            assignments = []
            candidate_columns = list(dict.fromkeys(list(column_map) + [
                col for col, source in (getattr(target, "value_sources", {}) or {}).items()
                if source in ("EXPRESSION", "NULL")
            ]))
            for db_col in candidate_columns:
                if db_col in key_columns:
                    continue
                excel_col = column_map.get(db_col)
                source = (getattr(target, "value_sources", {}) or {}).get(db_col, "EXCEL") if target else "EXCEL"
                if excel_col not in row and source not in ("EXPRESSION", "NULL"):
                    continue
                if source == "EXPRESSION":
                    value = validate_sql_expression((target.sql_expressions or {}).get(db_col, ""), self.dialect)
                elif source == "NULL":
                    value = "NULL"
                else:
                    value = self.dialect.serialize_literal(row[excel_col], column_by_name[db_col]["data_type"])
                assignments.append(f"{self.dialect.quote_identifier(db_col)} = {value}")
            if not assignments:
                raise ValueError(f"Row {index}: no non-key columns mapped for UPDATE.")

            predicates = " AND ".join(
                f"{self.dialect.quote_identifier(c)} = "
                f"{self.dialect.serialize_literal(row.get(column_map[c]), column_by_name[c]['data_type'])}"
                for c in key_columns
            )
            individual.append(f"UPDATE {qualified} SET {', '.join(assignments)} WHERE {predicates};")

        if target and any(source in ("EXPRESSION", "NULL") for source in (target.value_sources or {}).values()):
            return "\n".join(individual), ""

        bulk_value_columns = list(dict.fromkeys(
            key_columns + [c for c in column_map if c not in key_columns]
        ))
        bulk_value_columns = [c for c in bulk_value_columns if c in column_map]
        value_rows = []
        for row_index, row in enumerate(rows):
            values = []
            for db_col in bulk_value_columns:
                excel_col = column_map.get(db_col)
                if not excel_col:
                    continue
                data_type = column_by_name[db_col]["data_type"]
                literal = self.dialect.serialize_literal(row.get(excel_col), data_type)
                if row_index == 0 and self.dialect.capabilities.supports_typed_values_cast:
                    literal = self.dialect.cast_for_values(literal, data_type)
                values.append(literal)
            value_rows.append(values)

        bulk = self.dialect.generate_update_bulk(qualified, bulk_value_columns, key_columns, value_rows)
        if bulk and include_preview:
            preview = self.dialect.generate_select_bulk(qualified, column_by_name, column_map, rows, key_columns)
            if preview:
                bulk = f"-- Verification SELECT preview (same WHERE condition)\n{preview}\n\n{bulk}"
        return "\n".join(individual), bulk

    def _prepare_insert_rows(self, columns, column_map, rows, target=None, identity_keys=()):
        column_by_name = {c["column_name"]: c for c in columns}
        writable = [
            c["column_name"] for c in columns
            if (c["column_name"] in column_map
                or (self.dialect.capabilities.supports_sequences and self.dialect.is_sequence_backed(c))
                or (target and getattr(target, "insert_mode", "VALUES") != "SELECT" and (target.value_sources or {}).get(c["column_name"]) in ("EXPRESSION", "NULL")))
            and (not self.dialect.is_identity_or_generated(c)
                 or (c["column_name"] in identity_keys and str(c.get("is_generated", "NEVER")).upper() in ("NEVER", "NO", "FALSE", "0")))
        ]
        if not writable:
            raise ValueError("INSERT requires at least one mapped writable column.")
        return column_by_name, writable

    def _insert(self, qualified, columns, column_map, rows, target=None):
        column_by_name, writable = self._prepare_insert_rows(columns, column_map, rows, target)

        if target and target.insert_mode == "SELECT":
            select_columns = [
                c for c in writable
                if not (self.dialect.capabilities.supports_sequences and self.dialect.is_sequence_backed(column_by_name[c]))
            ]
            if not select_columns:
                raise ValueError("INSERT INTO SELECT needs at least one non-sequence target column.")
            sql = (target.insert_select_sql or "").strip()
            validate_sql_expression(sql, self.dialect, allow_select=True)
            if sql.endswith(";"):
                sql = sql[:-1].rstrip()
            expressions = _top_level_select_count(sql, self.dialect)
            if expressions != len(select_columns):
                raise ValueError(
                    f"INSERT INTO SELECT has {expressions} top-level SELECT expression(s), "
                    f"but {len(select_columns)} non-sequence target column(s) are selected."
                )
            col_list = ", ".join(self.dialect.quote_identifier(c) for c in select_columns)
            statement = f"INSERT INTO {qualified} ({col_list})\n{sql};"
            return statement, statement

        individual = []
        source_map = getattr(target, "value_sources", {}) or {}
        for row in rows:
            vals = []
            names = []
            for db_col in writable:
                excel_col = column_map.get(db_col)
                source = source_map.get(db_col, "EXCEL") if target else "EXCEL"
                if self.dialect.capabilities.supports_sequences and self.dialect.is_sequence_backed(column_by_name[db_col]):
                    names.append(db_col)
                    vals.append(column_by_name[db_col]["column_default"].strip())
                    continue
                if source == "EXPRESSION":
                    names.append(db_col)
                    vals.append(validate_sql_expression((target.sql_expressions or {}).get(db_col, ""), self.dialect))
                    continue
                if source == "NULL":
                    names.append(db_col)
                    vals.append("NULL")
                    continue
                if not excel_col or excel_col not in row:
                    continue
                names.append(db_col)
                vals.append(self.dialect.serialize_literal(row.get(excel_col), column_by_name[db_col]["data_type"]))
            if names:
                col_list = ", ".join(self.dialect.quote_identifier(c) for c in names)
                individual.append(f"INSERT INTO {qualified} ({col_list}) VALUES ({', '.join(vals)});")

        if individual:
            bulk_rows = []
            for row in rows:
                values = []
                for db_col in writable:
                    column = column_by_name[db_col]
                    source = source_map.get(db_col, "EXCEL") if target else "EXCEL"
                    if self.dialect.capabilities.supports_sequences and self.dialect.is_sequence_backed(column):
                        value = column["column_default"].strip()
                    elif source == "EXPRESSION":
                        value = validate_sql_expression((target.sql_expressions or {}).get(db_col, ""), self.dialect)
                    elif source == "NULL":
                        value = "NULL"
                    else:
                        excel_col = column_map.get(db_col)
                        if excel_col and excel_col in row:
                            value = self.dialect.serialize_literal(row[excel_col], column["data_type"])
                        elif self.dialect.capabilities.supports_default_keyword:
                            value = "DEFAULT"
                        else:
                            value = "NULL"
                    values.append(value)
                bulk_rows.append(values)
            bulk = self.dialect.generate_insert_bulk(qualified, writable, bulk_rows)
        else:
            bulk = ""
        return "\n".join(individual), bulk

    def _upsert(self, qualified, columns, column_map, rows, key_columns, target=None):
        if not self.dialect.capabilities.supports_upsert:
            raise ValueError(self.dialect.unsupported_reason("UPSERT") or f"UPSERT is not supported for {self.dialect.display_name}.")
        if not key_columns:
            raise ValueError("UPSERT requires at least one key column.")
        identity_keys = []
        for column in columns:
            if column["column_name"] not in key_columns or not self.dialect.is_identity_or_generated(column):
                continue
            if str(column.get("is_generated", "NEVER")).upper() not in ("NEVER", "NO", "FALSE", "0"):
                raise ValueError(f"UPSERT conflict key '{column['column_name']}' is generated and cannot be supplied explicitly.")
            if self.dialect.engine_id not in ("sqlite", "mysql", "mariadb"):
                raise ValueError(f"UPSERT conflict key '{column['column_name']}' is identity-backed; explicit identity insertion is not supported for {self.dialect.display_name}.")
            identity_keys.append(column["column_name"])
        column_by_name, writable = self._prepare_insert_rows(columns, column_map, rows, target, identity_keys)
        source_map = getattr(target, "value_sources", {}) or {}
        bulk_rows = []
        for row in rows:
            values = []
            for db_col in writable:
                column = column_by_name[db_col]
                source = source_map.get(db_col, "EXCEL") if target else "EXCEL"
                if source == "EXPRESSION":
                    value = validate_sql_expression((target.sql_expressions or {}).get(db_col, ""), self.dialect)
                elif source == "NULL":
                    value = "NULL"
                else:
                    excel_col = column_map.get(db_col)
                    if excel_col and excel_col in row:
                        value = self.dialect.serialize_literal(row[excel_col], column["data_type"])
                    elif self.dialect.capabilities.supports_default_keyword:
                        value = "DEFAULT"
                    else:
                        value = "NULL"
                values.append(value)
            bulk_rows.append(values)
        return self.dialect.generate_upsert(qualified, writable, key_columns, bulk_rows)

    def _delete(self, qualified, columns, column_map, rows, key_columns, include_preview=True):
        if not key_columns:
            raise ValueError("DELETE requires at least one key column.")
        column_by_name = {c["column_name"]: c for c in columns}
        for index, row in enumerate(rows, start=1):
            for db_col in key_columns:
                excel_col = column_map.get(db_col)
                if not excel_col:
                    raise ValueError(f"Key column '{db_col}' is not mapped.")
                val = row.get(excel_col)
                if is_null_value(val) or (isinstance(val, str) and not val.strip()):
                    raise ValueError(f"Row {index}: DELETE key value cannot be NULL.")
        individual = self.dialect.generate_delete_individual(qualified, column_by_name, column_map, rows, key_columns)
        bulk_delete = self.dialect.generate_delete_bulk(qualified, column_by_name, column_map, rows, key_columns)
        preview = self.dialect.generate_select_bulk(qualified, column_by_name, column_map, rows, key_columns) if include_preview else ""
        bulk = f"-- Verification SELECT preview (same WHERE condition)\n{preview}\n\n{bulk_delete}" if bulk_delete and preview else bulk_delete
        return "\n".join(individual), bulk

    def _select(self, qualified, columns, column_map, rows, key_columns):
        if not key_columns:
            raise ValueError("SELECT requires at least one key column.")
        column_by_name = {c["column_name"]: c for c in columns}
        for row in rows:
            for db_col in key_columns:
                excel_col = column_map.get(db_col)
                if not excel_col:
                    raise ValueError(f"Key column '{db_col}' is not mapped.")
                if is_null_value(row.get(excel_col)) or (isinstance(row.get(excel_col), str) and not row.get(excel_col).strip()):
                    raise ValueError("SELECT key values cannot be NULL.")
        individual = self.dialect.generate_select_individual(qualified, column_by_name, column_map, rows, key_columns)
        bulk = self.dialect.generate_select_bulk(qualified, column_by_name, column_map, rows, key_columns)
        return "\n".join(individual), bulk


def validate_sql_expression(expression, dialect=None, *, allow_select=False):
    """Local-only syntax and safety checks. This function never contacts or executes SQL."""
    value = (expression or "").strip()
    if not value:
        raise ValueError("SQL expression is empty.")
    engine = getattr(dialect, "engine_id", dialect) or "postgresql"
    depth = 0
    quote = None
    escape_string = False
    semicolons = []
    i = 0
    while i < len(value):
        char = value[i]
        if quote:
            if char == quote:
                if i + 1 < len(value) and value[i + 1] == quote:
                    i += 1
                else:
                    quote = None
                    escape_string = False
            elif char == "\\" and quote == "'" and (engine in ("mysql", "mariadb") or escape_string) and i + 1 < len(value):
                i += 1
        elif value.startswith("--", i) or (char == "#" and engine in ("mysql", "mariadb")):
            newline = value.find("\n", i + (2 if char == "-" else 1))
            if newline < 0 or not allow_select:
                raise ValueError("Line comments are not allowed in value expressions or at the end of INSERT INTO SELECT; remove the comment to protect the generated SQL.")
            i = newline
        elif value.startswith("/*", i):
            end = value.find("*/", i + 2)
            if end < 0:
                raise ValueError("SQL expression has an unterminated comment.")
            i = end + 1
        elif char == "$" and engine in ("postgresql", "redshift"):
            match = re.match(r"\$(?:[A-Za-z_][A-Za-z0-9_]*)?\$", value[i:])
            if match:
                marker = match.group(0)
                end = value.find(marker, i + len(marker))
                if end < 0:
                    raise ValueError("SQL expression has an unterminated dollar-quoted string.")
                i = end + len(marker) - 1
        elif char == ";":
            semicolons.append(i)
        elif char in "'\"" or (char == "`" and engine in ("mysql", "mariadb", "sqlite")):
            quote = char
            escape_string = char == "'" and engine == "postgresql" and i > 0 and value[i - 1] in "eE"
        elif char == "[" and engine in ("sqlserver", "sqlite"):
            quote = "]"
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                raise ValueError("SQL expression has unbalanced parentheses.")
        i += 1
    if quote or depth:
        raise ValueError("SQL expression has unbalanced quotes or parentheses.")
    if semicolons and (len(semicolons) != 1 or value[semicolons[0] + 1:].strip()):
        raise ValueError("SQL expressions must contain a single expression, not multiple statements.")
    if semicolons and not allow_select:
        value = value[:semicolons[0]].rstrip()
    if value.upper().startswith(("UPDATE ", "INSERT ", "DELETE ", "DROP ", "ALTER ", "CREATE ", "TRUNCATE ", "MERGE ")):
        raise ValueError("Provide a value expression or SELECT subquery, not a standalone SQL command.")
    if allow_select:
        parse_select(value, dialect)
    else:
        parse_expression(value, dialect)
    return value


def _top_level_select_count(sql, dialect=None):
    return parse_select(sql, dialect)
