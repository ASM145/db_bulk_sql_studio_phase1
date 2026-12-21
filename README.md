# DB Bulk SQL Studio V2.0 — Multi-Database Edition

DB Bulk SQL Studio is a Python and PySide6 desktop application for preparing, validating, and generating database-specific bulk SQL (`SELECT`, `INSERT`, `UPDATE`, `DELETE`, `UPSERT`) and Codex/AI prompts from spreadsheet or clipboard data—without ever executing SQL against a database.

## Supported Database Engines

| Engine | ID | Identifier Quoting | Bulk UPDATE | Multi-Row INSERT | UPSERT | Pagination |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| PostgreSQL (12+) | `postgresql` | `"col"` | `UPDATE ... FROM (VALUES ...)` | `VALUES (...), (...)` | `ON CONFLICT DO UPDATE` | `LIMIT / OFFSET` |
| MySQL (5.7 / 8.0+) | `mysql` | `` `col` `` | `UPDATE ... JOIN (SELECT ... UNION ALL ...)` | `VALUES (...), (...)` | `ON DUPLICATE KEY UPDATE` | `LIMIT / OFFSET` |
| Microsoft SQL Server (2016+) | `sqlserver` | `[col]` | `UPDATE target SET ... FROM ... INNER JOIN (VALUES ...)` | `VALUES (...), (...)` | `MERGE INTO ... USING (VALUES ...)` | `OFFSET ... FETCH NEXT` |
| Oracle Database (12c–23c) | `oracle` | `"COL"` | `MERGE INTO ... USING (SELECT ... FROM DUAL)` | `INSERT ALL INTO ... SELECT 1 FROM DUAL` | `MERGE INTO ... USING (SELECT ... FROM DUAL)` | `OFFSET ... FETCH NEXT` |
| SQLite (3.35+) | `sqlite` | `"col"` | `UPDATE ... FROM (VALUES ...)` | `VALUES (...), (...)` | `ON CONFLICT DO UPDATE` | `LIMIT / OFFSET` |
| MariaDB (10.5+) | `mariadb` | `` `col` `` | `UPDATE ... JOIN (SELECT ... UNION ALL ...)` | `VALUES (...), (...)` | `ON DUPLICATE KEY UPDATE` | `LIMIT / OFFSET` |
| IBM Db2 (LUW 11.1+) | `db2` | `"COL"` | `MERGE INTO ... USING (VALUES ...)` | `VALUES (...), (...)` | `MERGE INTO ... USING (VALUES ...)` | `OFFSET ... FETCH NEXT` |
| Snowflake | `snowflake` | `"COL"` | `UPDATE ... FROM (SELECT ... UNION ALL ...)` | `VALUES (...), (...)` | `MERGE INTO ... USING (SELECT ... UNION ALL ...)` | `LIMIT / OFFSET` |
| Amazon Redshift | `redshift` | `"col"` | `UPDATE ... FROM (SELECT ... UNION ALL ...)` | `VALUES (...), (...)` | Unsupported (explicit error) | `LIMIT / OFFSET` |

## Architecture Overview

- `app/dialects/`: Central `DatabaseDialect` ABC, `DialectCapabilities`, `DialectRegistry`, and 9 dialect implementations.
- `app/schema/`: Normalized `TableMetadata`, `ColumnMetadata`, engine-isolated `SchemaCatalog`, and `SchemaImporter` (`.csv`, `.xlsx`, `.json`).
- `app/query/`: Dialect-aware `SqlGenerator`, `QueryValidator`, and `PromptBuilder`.
- `app/excel_service.py`: `.xlsx`, `.tsv`, `.csv`, and WPS/Excel clipboard TSV capture.
- `app/main_window.py` & `app/query_builder_tab.py`: PySide6 desktop UI with engine selector, schema import, manual table/column addition, column search, Codex prompt preview, and `.sql` export.

## Adding a New Database Dialect

1. Create a new module in `app/dialects/` subclassing `DatabaseDialect` and defining `DialectCapabilities`.
2. Implement `quote_identifier` and any dialect-specific overrides (`serialize_*`, `generate_update_bulk`, `generate_insert_bulk`, `generate_upsert`).
3. Register the dialect instance in `app/dialects/__init__.py` (`create_default_registry`).
4. Add unit tests in `tests/`.

## Importing Schema Metadata

- **Live Metadata**: PostgreSQL, MySQL, MariaDB, Microsoft SQL Server, and SQLite. Select the live engine in **Database Explorer**. SQLite requires an existing file path and opens it read-only. Only fixed metadata queries are exposed; generated SQL is never executed, and passwords are never saved.
- **Offline Schema Files (All 9 Engines)**: Select the target database engine in **Database Explorer** and click **Import Schema (CSV / XLSX / JSON)**. Imported metadata is associated with the selected engine and marked as unverified file metadata. JSON can include `unique_constraints` and `constraint_metadata_known`; CSV/XLSX support `is_unique`, `unique_constraint`, and `unique_key_position`.
- **Manual Tables & Columns**: Use **+ Manual Table** and **+ Manual Column** in **Query Builder**.

## Production Safety

- **Generate-only**: The application never executes generated SQL. Live adapters only expose fixed metadata queries.
- **Restrictive WHERE**: `UPDATE` and `DELETE` require mapped key columns; `NULL`/blank or duplicate keys are blocked.
- **Safe export**: Bulk SQL is active by default. Individual SQL is available separately; the optional `Both` variant comments out the individual alternative so running the file cannot apply it twice. Export is blocked if the mapping, input, or safety settings changed after generation.
- **Verification Preview**: `UPDATE` and `DELETE` include a `SELECT` verification preview using the same `WHERE` condition. It can be exported separately when desired. Write operations can also export a separate, commented rollback guide; it never invents rollback SQL from unknown prior values.
- **Validation policies**: Strict mode blocks type and expected-row mismatches; it is enabled automatically for `PROD`. `Require verified schema` can additionally block file/manual metadata. UPSERT conflict keys are checked against available primary/unique metadata; UPDATE/DELETE warns about known nonunique WHERE keys and blocks them in strict mode. INSERT INTO SELECT ignores worksheet rows and reports that expected affected rows cannot be verified locally.
- **Static SQL checks**: User expressions and generated SQL are parsed locally with SQLGlot. Parser warnings do not block standard mode; strict mode blocks them. Unsupported dialect features can be reviewed manually by disabling the optional generated-SQL check. Db2 uses generic parsing; MariaDB uses MySQL parsing.
- **Privacy**: The desktop stores activity and mapping metadata, but SQL text (which may contain spreadsheet values) is opt-in under Query History. Existing SQL can be redacted, history can be cleared, and retention is configurable (1–1,000 entries).
- **Risk Indicator**: `LOW` / `MEDIUM` / `HIGH` is a warning mechanism, not a guarantee of SQL correctness or a replacement for database-side review.

## Requirements & Running

- Python 3.10+
- Dependencies in `requirements.txt`: PySide6, psycopg, openpyxl, SQLGlot, PyMySQL, and pymssql. SQL Server connections require a compatible FreeTDS runtime; the `pymssql` wheel bundles it on supported platforms. SQL Server encryption is configured through the server/driver; the PostgreSQL SSL selector is not applied to SQL Server.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Run the automated test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Advanced Workflow

- **Batching and transactions**: Choose rows per generated batch and optionally wrap write SQL in a dialect-appropriate transaction. Batches are labelled with source row ranges. Validation checks duplicate keys across the entire input before batching.
- **Background work**: Spreadsheet loading, preview calculation, validation, and SQL generation run off the Qt main thread. Generation shows progress and can be cancelled.
- **Mapping and diagnostics**: Auto-map unambiguous INSERT headers or suggest matching key headers for other operations. Optional transformations include trim, uppercase/lowercase, ISO dates, numbers, and blank-to-NULL. Filter cell issues and export a CSV report; values are omitted unless explicitly shown.
- **Templates and history**: Templates retain the ten previous versions, can restore an older version as a new version, and can be exported/imported as portable JSON. History can compare mapping snapshots and, when SQL storage is opted in, compare generated SQL between two runs. Templates may contain user-authored SQL expressions; do not share them if those expressions contain secrets.
- **Packaging**: `pip install .` installs `db-bulk-sql-studio` (desktop) and `db-bulk-sql` (CLI). CI runs tests on Windows and Linux with coverage.

## Headless CLI

```bash
python -m app.cli --engine postgresql --schema schema.csv --input data.csv --table public.items --operation UPDATE --key id --output changes.sql
python -m app.cli --engine postgresql --schema schema.csv --input data.csv --table public.items --operation UPDATE --dry-run --strict
python -m app.cli --schema schema.csv --input data.csv --template task.json --output changes.sql
```

Useful options: `--map id=ID`, `--transform name=trim`, `--variant bulk|individual|both`, `--batch-size 500`, `--transaction`, `--verification-output verify.sql`, `--rollback-output rollback.sql`, `--report diagnostics.json`, `--encoding cp1252`, and `--delimiter semicolon`. For `INSERT INTO SELECT` without an input file, provide `--insert-select-sql 'SELECT ... FROM ...'` and repeat `--column name` for each target column; order SELECT expressions to match the target schema column order. The CLI never connects to a database or executes SQL; exit code `2` indicates validation/input errors. JSON diagnostics omit spreadsheet values. Portable templates currently support one target per CLI invocation; select `--table` when a template contains several targets.

## Known Limitations

- Live metadata is implemented for PostgreSQL, MySQL, MariaDB, SQL Server, and SQLite. Other engines use CSV/XLSX/JSON schema import or manual table/column definitions. MySQL/MariaDB `prefer` does not force TLS; select `require` or a verification mode when needed.
- Amazon Redshift single-statement `UPSERT` is intentionally blocked as unsupported (Redshift requires staging-table `MERGE` or `DELETE` + `INSERT`).
- `RETURNING` / `OUTPUT` clauses are reported via capability flags; `MySQL`, `Oracle`, `Db2`, `Snowflake`, and `Redshift` rely on the generated `SELECT` verification preview.
- SQLGlot is a static parser, not a database execution engine. It does not replace database-side validation, permissions checks, or rollback planning.
