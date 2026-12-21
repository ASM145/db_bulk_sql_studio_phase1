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

- **Live Metadata (PostgreSQL)**: Connect via **Database Explorer** (read-only metadata queries only; passwords are never saved).
- **Offline Schema Files (All 9 Engines)**: Select the target database engine in **Database Explorer** and click **Import Schema (CSV / XLSX / JSON)**. Imported metadata is associated with the selected engine and marked as unverified file metadata.
- **Manual Tables & Columns**: Use **+ Manual Table** and **+ Manual Column** in **Query Builder**.

## Production Safety

- **Generate-only**: The application never executes generated SQL.
- **Restrictive WHERE**: `UPDATE` and `DELETE` require mapped key columns; `NULL`/blank or duplicate keys are blocked.
- **Verification Preview**: `UPDATE` and `DELETE` bulk outputs include a `SELECT` verification preview using the same `WHERE` condition.
- **Risk Indicator**: `LOW` / `MEDIUM` / `HIGH` risk indicator warns on validation issues, unverified metadata, row-count mismatches, and `PROD` environment targets. It is a warning mechanism, not a guarantee of SQL correctness.

## Requirements & Running

- Python 3.10+
- Dependencies in `requirements.txt`: `PySide6>=6.7,<7`, `psycopg[binary]>=3.2,<4`, `openpyxl>=3.1,<4`

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Run the automated test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Known Limitations

- Live metadata discovery over a network connection is currently implemented for PostgreSQL; the other 8 engines use CSV/XLSX/JSON schema import or manual table/column definitions.
- Amazon Redshift single-statement `UPSERT` is intentionally blocked as unsupported (Redshift requires staging-table `MERGE` or `DELETE` + `INSERT`).
- `RETURNING` / `OUTPUT` clauses are reported via capability flags; `MySQL`, `Oracle`, `Db2`, `Snowflake`, and `Redshift` rely on the generated `SELECT` verification preview.
