from __future__ import annotations

import csv
import json
from pathlib import Path
from openpyxl import load_workbook

from app.dialects import get_dialect
from app.schema.schema_models import ColumnMetadata, TableMetadata


def _parse_bool(value, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in ("true", "yes", "1", "y", "pk", "pri"):
        return True
    if text in ("false", "no", "0", "n", ""):
        return False
    return default


def _parse_int(value) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return int(float(str(value).strip()))
    except ValueError:
        return None


_HEADER_ALIASES = {
    "engine": "engine_id",
    "engine_id": "engine_id",
    "database_engine": "engine_id",
    "catalog": "catalog",
    "table_catalog": "catalog",
    "database": "database_name",
    "database_name": "database_name",
    "db": "database_name",
    "schema": "schema_name",
    "schema_name": "schema_name",
    "table_schema": "schema_name",
    "owner": "schema_name",
    "table": "table_name",
    "table_name": "table_name",
    "table_type": "table_type",
    "column": "column_name",
    "column_name": "column_name",
    "data_type": "native_data_type",
    "native_data_type": "native_data_type",
    "type": "native_data_type",
    "udt_name": "udt_name",
    "nullable": "is_nullable",
    "is_nullable": "is_nullable",
    "primary_key": "is_primary_key",
    "is_primary_key": "is_primary_key",
    "primary_key_position": "primary_key_position",
    "pk": "is_primary_key",
    "column_key": "is_primary_key",
    "unique": "is_unique",
    "is_unique": "is_unique",
    "unique_key": "unique_constraint",
    "unique_constraint": "unique_constraint",
    "unique_key_position": "unique_key_position",
    "unique_constraints": "unique_constraints",
    "constraint_metadata_known": "constraint_metadata_known",
    "foreign_key": "foreign_key_info",
    "foreign_key_info": "foreign_key_info",
    "default": "column_default",
    "column_default": "column_default",
    "identity": "is_identity",
    "is_identity": "is_identity",
    "auto_increment": "is_identity",
    "generated": "is_generated",
    "is_generated": "is_generated",
    "ordinal_position": "ordinal_position",
    "position": "ordinal_position",
    "character_maximum_length": "character_maximum_length",
    "max_length": "character_maximum_length",
    "numeric_precision": "numeric_precision",
    "precision": "numeric_precision",
    "numeric_scale": "numeric_scale",
    "scale": "numeric_scale",
}


class SchemaImporter:
    """Import normalized schema metadata from CSV, XLSX, or JSON files."""

    SUPPORTED_EXTENSIONS = (".csv", ".xlsx", ".json")

    @classmethod
    def import_file(cls, file_path: str | Path, engine_id: str) -> list[TableMetadata]:
        if not engine_id or not engine_id.strip():
            raise ValueError("Select a database engine before importing schema metadata.")
        dialect = get_dialect(engine_id)
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Schema file not found: {path}")
        suffix = path.suffix.lower()
        if suffix not in cls.SUPPORTED_EXTENSIONS:
            raise ValueError(f"Unsupported schema file format '{suffix}'. Use CSV, XLSX, or JSON.")

        if suffix == ".csv":
            raw_rows = cls._read_csv(path)
        elif suffix == ".xlsx":
            raw_rows = cls._read_xlsx(path)
        else:
            raw_rows = cls._read_json(path)

        return cls._build_tables(raw_rows, dialect)

    @classmethod
    def _normalize_row(cls, row: dict) -> dict:
        normalized = {}
        for k, v in row.items():
            if k is None:
                continue
            canonical = _HEADER_ALIASES.get(str(k).strip().lower())
            if canonical:
                normalized[canonical] = v
        return normalized

    @classmethod
    def _read_csv(cls, path: Path) -> list[dict]:
        try:
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                if not reader.fieldnames:
                    raise ValueError("CSV schema file has no header row.")
                return [cls._normalize_row(row) for row in reader]
        except UnicodeDecodeError as exc:
            raise ValueError(f"Could not decode CSV file as UTF-8: {exc}") from exc

    @classmethod
    def _read_xlsx(cls, path: Path) -> list[dict]:
        wb = load_workbook(filename=path, read_only=True, data_only=True)
        try:
            if not wb.sheetnames:
                raise ValueError("XLSX schema file has no worksheets.")
            ws = wb[wb.sheetnames[0]]
            iterator = ws.iter_rows(values_only=True)
            header = next(iterator, None)
            if not header:
                raise ValueError("XLSX schema file has no header row.")
            keys = [str(h).strip() if h is not None else "" for h in header]
            rows = []
            for row in iterator:
                if not row or all(v is None for v in row):
                    continue
                raw = {keys[i]: row[i] if i < len(row) else None for i in range(len(keys))}
                rows.append(cls._normalize_row(raw))
            return rows
        finally:
            wb.close()

    @classmethod
    def _read_json(cls, path: Path) -> list[dict]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"Malformed JSON schema file: {exc}") from exc

        if isinstance(payload, dict) and "tables" in payload:
            file_engine = str(payload.get("engine_id") or payload.get("database_engine") or "").strip().lower()
            rows = []
            for tbl in payload.get("tables", []):
                schema = tbl.get("schema_name") or tbl.get("schema") or ""
                table = tbl.get("table_name") or tbl.get("table") or ""
                table_type = tbl.get("table_type") or "BASE TABLE"
                for idx, col in enumerate(tbl.get("columns", []), start=1):
                    merged = dict(col)
                    merged.setdefault("schema_name", schema)
                    merged.setdefault("table_name", table)
                    merged.setdefault("table_type", table_type)
                    merged.setdefault("ordinal_position", idx)
                    if tbl.get("unique_constraints"):
                        merged.setdefault("unique_constraints", tbl["unique_constraints"])
                    if "constraint_metadata_known" in tbl:
                        merged.setdefault("constraint_metadata_known", tbl["constraint_metadata_known"])
                    if file_engine:
                        merged.setdefault("engine_id", file_engine)
                    rows.append(cls._normalize_row(merged))
            return rows
        if isinstance(payload, list):
            return [cls._normalize_row(item) for item in payload if isinstance(item, dict)]
        raise ValueError("JSON schema file must be a list of column objects or an object with a 'tables' array.")

    @classmethod
    def _build_tables(cls, rows: list[dict], dialect) -> list[TableMetadata]:
        if not rows:
            raise ValueError("Schema file contains no column rows.")
        tables_map: dict[str, TableMetadata] = {}
        for idx, row in enumerate(rows, start=1):
            row_engine = str(row.get("engine_id") or "").strip().lower()
            if row_engine and row_engine != dialect.engine_id:
                raise ValueError(
                    f"Schema file row {idx} specifies engine '{row_engine}', "
                    f"which does not match selected engine '{dialect.engine_id}'."
                )
            table_name = str(row.get("table_name") or "").strip()
            column_name = str(row.get("column_name") or "").strip()
            if not table_name or not column_name:
                raise ValueError(f"Schema row {idx} is missing required table_name or column_name.")
            schema_name = str(row.get("schema_name") or "").strip() or dialect.default_schema or "default"
            key = f"{schema_name}.{table_name}"
            if key not in tables_map:
                tables_map[key] = TableMetadata(
                    engine_id=dialect.engine_id,
                    catalog=str(row.get("catalog") or "").strip(),
                    database_name=str(row.get("database_name") or "").strip(),
                    schema_name=schema_name,
                    table_name=table_name,
                    table_type=str(row.get("table_type") or "BASE TABLE").strip() or "BASE TABLE",
                    metadata_source="imported_file",
                    is_verified=False,
                )
            table_meta = tables_map[key]
            if row.get("unique_constraints"):
                raw_constraints = row["unique_constraints"]
                if isinstance(raw_constraints, str):
                    try:
                        raw_constraints = json.loads(raw_constraints)
                    except ValueError:
                        raw_constraints = [part.strip() for part in raw_constraints.split(";") if part.strip()]
                for group in raw_constraints if isinstance(raw_constraints, list) else []:
                    if isinstance(group, dict):
                        group = group.get("columns", [])
                    if isinstance(group, str):
                        group = [part.strip() for part in group.split(",") if part.strip()]
                    if isinstance(group, list) and group and group not in table_meta.unique_constraints:
                        table_meta.unique_constraints.append(group)
            if "constraint_metadata_known" in row:
                table_meta.constraint_metadata_known = _parse_bool(row["constraint_metadata_known"], False)
            if str(row.get("unique_constraint") or "").strip().lower() in ("true", "yes", "1", "uni"):
                row["is_unique"] = True
                row["unique_constraint"] = ""
            if str(row.get("is_primary_key") or "").strip().upper() == "UNI":
                row["is_unique"] = True
            native_type = str(row.get("native_data_type") or "unknown").strip() or "unknown"
            norm_type = dialect.normalize_data_type(native_type)
            is_null_raw = str(row.get("is_nullable") or "").strip().upper()
            if is_null_raw in ("NO", "FALSE", "0", "NOT NULL", "N"):
                is_nullable = "NO"
            elif is_null_raw in ("YES", "TRUE", "1", "NULL", "Y"):
                is_nullable = "YES"
            else:
                is_nullable = "UNKNOWN"

            col = ColumnMetadata(
                column_name=column_name,
                native_data_type=native_type,
                normalized_data_type=norm_type,
                udt_name=str(row.get("udt_name") or native_type),
                is_nullable=is_nullable,
                is_primary_key=_parse_bool(row.get("is_primary_key"), False),
                primary_key_position=_parse_int(row.get("primary_key_position")),
                is_unique=_parse_bool(row.get("is_unique"), False),
                unique_constraint=str(row.get("unique_constraint") or "").strip(),
                unique_key_position=_parse_int(row.get("unique_key_position")),
                foreign_key_info=str(row.get("foreign_key_info")).strip() if row.get("foreign_key_info") else None,
                column_default=str(row.get("column_default")) if row.get("column_default") is not None else None,
                is_identity="YES" if _parse_bool(row.get("is_identity"), False) else "NO",
                is_generated=str(row.get("is_generated") or "NEVER").strip().upper() or "NEVER",
                ordinal_position=_parse_int(row.get("ordinal_position")) or (len(table_meta.columns) + 1),
                character_maximum_length=_parse_int(row.get("character_maximum_length")),
                numeric_precision=_parse_int(row.get("numeric_precision")),
                numeric_scale=_parse_int(row.get("numeric_scale")),
                metadata_source="imported_file",
                is_verified=False,
            )
            table_meta.columns.append(col)
        for table in tables_map.values():
            groups = {}
            for column in table.columns:
                if column.unique_constraint:
                    groups.setdefault(column.unique_constraint, []).append(column)
            for columns in groups.values():
                ordered = [c.column_name for c in sorted(columns, key=lambda c: c.unique_key_position or c.ordinal_position)]
                if ordered not in table.unique_constraints:
                    table.unique_constraints.append(ordered)
        return list(tables_map.values())
