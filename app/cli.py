"""Headless SQL generation and validation. It never executes generated SQL."""

import argparse
import json
import sys
from pathlib import Path

from app.dialects import get_dialect
from app.excel_service import ExcelService
from app.query.generation_service import GenerationInput, GenerationService
from app.query.options import GenerationOptions, ValidationPolicy
from app.query.query_models import QueryTarget
from app.schema import SchemaImporter
from app.services.export_service import ExportService


def _target_name(value):
    if "." in value:
        schema, table = value.split(".", 1)
        if not schema or not table:
            raise ValueError("Table must be schema.table or a simple table name.")
        return schema, table
    if not value.strip():
        raise ValueError("Table name is required.")
    return "", value.strip()


def _normalize(value):
    return "".join(char.casefold() for char in str(value) if char.isalnum())


def _mapping(columns, headers, explicit):
    mapped = {}
    if not explicit:
        by_name = {}
        for header in headers:
            by_name.setdefault(_normalize(header), []).append(header)
        for column in columns:
            name = column["column_name"]
            matches = by_name.get(_normalize(name), [])
            if len(matches) == 1:
                mapped[name] = matches[0]
    for value in explicit:
        if "=" not in value:
            raise ValueError(f"Invalid mapping '{value}'; use database_column=ExcelHeader.")
        column, header = value.split("=", 1)
        if not column.strip() or not header.strip():
            raise ValueError(f"Invalid mapping '{value}'; use database_column=ExcelHeader.")
        mapped[column.strip()] = header.strip()
    return mapped


def build_parser():
    parser = argparse.ArgumentParser(description="DB Bulk SQL Studio — generate or validate SQL without executing it.")
    parser.add_argument("--engine", help="Dialect ID, e.g. postgresql, mysql, sqlserver, sqlite")
    parser.add_argument("--schema", required=True, help="Schema metadata CSV, XLSX, or JSON")
    parser.add_argument("--input", help="Input XLSX, CSV, or TSV (optional for INSERT INTO SELECT with explicit columns)")
    parser.add_argument("--template", help="Portable template JSON exported by the desktop app (single-target templates)")
    parser.add_argument("--encoding", default="utf-8-sig", help="CSV/TSV encoding (default: utf-8-sig)")
    parser.add_argument("--delimiter", choices=("auto", "comma", "tab", "semicolon", "pipe"), default="auto", help="CSV delimiter; TSV defaults to tab")
    parser.add_argument("--table", help="Target table: schema.table or table")
    parser.add_argument("--worksheet", help="Worksheet name (defaults to the template worksheet or first sheet)")
    parser.add_argument("--operation", choices=("SELECT", "INSERT", "UPDATE", "DELETE", "UPSERT"))
    parser.add_argument("--insert-mode", choices=("VALUES", "SELECT"), help="INSERT mode (default: VALUES)")
    parser.add_argument("--insert-select-sql", "--select-sql", help="Source SELECT for INSERT INTO SELECT")
    parser.add_argument("--key", action="append", default=[], help="Key column; repeat for composite keys")
    parser.add_argument("--map", action="append", default=[], help="database_column=ExcelHeader; repeat for multiple columns")
    parser.add_argument("--column", action="append", default=[], help="Target column for INSERT INTO SELECT without an input file; repeat")
    parser.add_argument("--transform", action="append", default=[], help="database_column=trim|upper|lower|date|number|blank_to_null; repeat")
    parser.add_argument("--variant", choices=("bulk", "individual", "both"), help="Both comments out the individual alternative; only bulk is executable")
    parser.add_argument("--batch-size", type=int, help="Rows per generated statement batch; 0 means all rows")
    parser.add_argument("--environment", choices=("DEV", "STAGING", "PROD"))
    parser.add_argument("--expected-rows", type=int, help="Expected affected rows")
    parser.add_argument("--strict", action="store_true", default=None, help="Block type and expected-row mismatches; automatically enabled in PROD")
    parser.add_argument("--require-verified", action="store_true", default=None, help="Block file/manual schema metadata")
    parser.add_argument("--transaction", action="store_true", default=None, help="Wrap write SQL in a transaction")
    parser.add_argument("--no-syntax-check", action="store_true", default=None, help="Disable optional static parsing of generated SQL")
    parser.add_argument("--verification-output", help="Separate file for verification SELECTs; removes previews from main SQL")
    parser.add_argument("--rollback-output", help="Separate commented rollback guidance file; never an executable rollback script")
    parser.add_argument("--dry-run", action="store_true", help="Validate only; do not write SQL")
    parser.add_argument("--output", default="-", help="SQL output path, or - for stdout (default)")
    parser.add_argument("--report", help="Optional JSON diagnostics path (spreadsheet values are omitted)")
    return parser


def _apply_template(args):
    if not args.template:
        if not args.engine or not args.table:
            raise ValueError("--engine and --table are required unless a template is supplied.")
        return {}
    payload = json.loads(Path(args.template).read_text(encoding="utf-8"))
    if not isinstance(payload, dict) or payload.get("format") != "db-bulk-sql-studio-template" or payload.get("schema_version") != 1:
        raise ValueError("Not a supported DB Bulk SQL Studio template file.")
    template = payload.get("template") or {}
    targets = template.get("targets", [])
    if not targets:
        raise ValueError("Template has no targets.")
    if len(targets) != 1 and not args.table:
        raise ValueError("This CLI command supports one target at a time; select --table for a multi-target template.")
    selected = targets[0]
    if args.table:
        selected = next((item for item in targets if f"{item.get('schema', '')}.{item.get('table', '')}".lstrip(".") == args.table or item.get("table") == args.table), None)
        if not selected:
            raise ValueError(f"Table '{args.table}' was not found in template.")
    args.engine = args.engine or template.get("engine_id")
    args.table = args.table or f"{selected.get('schema', '')}.{selected.get('table', '')}".lstrip(".")
    args.operation = args.operation or template.get("operation")
    args.worksheet = args.worksheet or selected.get("worksheet")
    settings = template.get("settings", {})
    args.variant = args.variant or settings.get("variant")
    if not args.insert_mode and settings.get("insert_mode"):
        args.insert_mode = "SELECT" if "SELECT" in str(settings["insert_mode"]).upper() else "VALUES"
    args.insert_select_sql = args.insert_select_sql or settings.get("insert_select_sql")
    args.batch_size = args.batch_size if args.batch_size is not None else settings.get("batch_size")
    args.environment = args.environment or settings.get("environment")
    args.expected_rows = args.expected_rows if args.expected_rows is not None else settings.get("expected_rows")
    args.strict = args.strict if args.strict is not None else settings.get("strict")
    args.require_verified = args.require_verified if args.require_verified is not None else settings.get("require_verified")
    args.transaction = args.transaction if args.transaction is not None else settings.get("transaction")
    if args.no_syntax_check is None and "check_syntax" in settings:
        args.no_syntax_check = not bool(settings["check_syntax"])
    if not args.key:
        args.key = list(selected.get("key_columns", []))
    if not args.map:
        mapping = selected.get("insert_column_map") if args.operation == "INSERT" and selected.get("insert_column_map") else selected.get("column_map", {})
        args.map = [f"{key}={value}" for key, value in mapping.items()]
    if not args.transform:
        args.transform = [f"{key}={value}" for key, value in selected.get("transformations", {}).items()]
    if not args.engine or not args.table:
        raise ValueError("Template must include an engine and target table.")
    return selected


def run(args):
    _apply_template(args)
    args.operation = args.operation or ("INSERT" if args.insert_select_sql or args.insert_mode == "SELECT" else "UPDATE")
    args.insert_mode = args.insert_mode or ("SELECT" if args.insert_select_sql else "VALUES")
    if args.insert_mode == "SELECT" and args.operation != "INSERT":
        raise ValueError("INSERT INTO SELECT mode requires --operation INSERT.")
    if not args.input and args.insert_mode != "SELECT":
        raise ValueError("--input is required unless INSERT INTO SELECT is used with explicit target columns.")
    args.variant = args.variant or "bulk"
    args.batch_size = args.batch_size if args.batch_size is not None else 0
    args.environment = args.environment or "DEV"
    args.strict = bool(args.strict)
    args.require_verified = bool(args.require_verified)
    args.transaction = bool(args.transaction)
    args.no_syntax_check = bool(args.no_syntax_check)
    dialect = get_dialect(args.engine)
    tables = SchemaImporter.import_file(args.schema, args.engine)
    schema, table_name = _target_name(args.table)
    matches = [table for table in tables if table.table_name == table_name and (not schema or table.schema_name == schema)]
    if not matches:
        raise ValueError(f"Table '{args.table}' was not found in schema metadata.")
    if len(matches) > 1:
        raise ValueError(f"Table '{args.table}' is ambiguous; use schema.table.")
    table = matches[0]
    service = ExcelService()
    try:
        if args.input:
            delimiters = {"comma": ",", "tab": "\t", "semicolon": ";", "pipe": "|"}
            sheets = service.open_file(args.input, encoding=args.encoding, delimiter=delimiters.get(args.delimiter))
            worksheet = args.worksheet or (sheets[0] if sheets else "")
            if not worksheet or worksheet not in sheets:
                raise ValueError(f"Worksheet '{worksheet}' was not found.")
            data = service.get_sheet_data(worksheet)
        else:
            worksheet = args.worksheet or "INSERT INTO SELECT"
            data = {"headers": [], "rows": [], "formula_warnings": []}
        columns = [column.to_dict() for column in table.columns]
        keys = list(dict.fromkeys(part.strip() for item in args.key for part in item.split(",") if part.strip()))
        if not keys and args.operation in ("SELECT", "UPDATE", "DELETE", "UPSERT"):
            keys = [column["column_name"] for column in columns if column.get("is_primary_key")]
        transformations = {}
        if args.column:
            if args.insert_mode != "SELECT":
                raise ValueError("--column is only used with INSERT INTO SELECT.")
            args.map.extend(f"{name}={name}" for name in args.column)
        if not args.input and not args.map:
            raise ValueError("INSERT INTO SELECT without an input file requires --column or --map for target columns.")
        for value in args.transform:
            if "=" not in value:
                raise ValueError(f"Invalid transformation '{value}'; use database_column=transformation.")
            column, transformation = value.split("=", 1)
            transformations[column.strip()] = transformation.strip()
        mapping_headers = [] if args.insert_mode == "SELECT" and args.map else data["headers"]
        target = QueryTarget(table.schema_name, table.table_name, columns=columns, worksheet=worksheet,
                             column_map=_mapping(columns, mapping_headers, args.map), key_columns=keys,
                             unique_constraints=table.unique_constraints, constraint_metadata_known=table.constraint_metadata_known,
                             transformations=transformations, insert_mode=args.insert_mode, insert_select_sql=args.insert_select_sql or "")
        options = GenerationOptions(args.variant, args.batch_size, args.transaction, bool(args.verification_output), not args.no_syntax_check)
        policy = ValidationPolicy(strict=args.strict, require_verified=args.require_verified)
        report = GenerationService(dialect).generate(args.operation, [GenerationInput(target, data["rows"], data["headers"], data["formula_warnings"])],
                                                       environment=args.environment, expected_rows=args.expected_rows, policy=policy, options=options)
    finally:
        service.close()
    if args.report:
        Path(args.report).write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    if not report.valid:
        print(report.diagnostics(), file=sys.stderr)
        return 2
    if args.rollback_output and args.operation not in ("INSERT", "UPDATE", "DELETE", "UPSERT"):
        raise ValueError("Rollback guidance is only applicable to write operations.")
    if args.dry_run:
        print(f"Valid: {report.row_count} row(s); risk {report.risk}; no SQL written.")
        return 0
    if args.verification_output and report.verification_sql:
        Path(args.verification_output).write_text(report.verification_sql, encoding="utf-8")
    if args.rollback_output:
        Path(args.rollback_output).write_text(ExportService.rollback_plan(args.operation, [target.target_key], args.engine, row_count=report.row_count), encoding="utf-8")
    sql = ExportService.build_sql(args.operation, [target.target_key], report.individual_sql, report.bulk_sql, dialect.display_name,
                                  engine_id=args.engine, variant=args.variant, transaction=args.transaction)
    if args.output == "-":
        sys.stdout.write(sql)
    else:
        Path(args.output).write_text(sql, encoding="utf-8")
    if report.warnings:
        print("\n".join(report.warnings), file=sys.stderr)
    return 0


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run(args)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
